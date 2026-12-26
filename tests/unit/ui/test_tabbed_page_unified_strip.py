"""统一 729x40 条带匹配与气泡抹除回归测试。

5 个模板统一为 729x40，截图统一裁到 ``_CROP_X_MAP`` (0.765)、抹除实际图气泡后
只二值化一次，所有候选分母一致。特殊场景 (带战利品胶囊、蓝色完成气泡、红色 !
角标等) 使用 ``tests/fixtures/tabbed/`` 下的压缩顶部条带样本，均为真实截图裁片。
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from autowsgr.types import PageName
from autowsgr.ui import get_current_page
from autowsgr.ui import tabbed_page as tp

from tests.images import FIXTURES, read_rgb


_BG = (22, 37, 62)
_WHITE = (255, 255, 255)
_RED = (200, 40, 40)

# (fixture 文件名, 预期页面类型)；只收录带气泡的特殊场景，无气泡普通场景不单独存图
_BUBBLE_FIXTURES = [
    ('map-loot-pill.png', tp.TabbedPageType.MAP),  # 出征右侧带「战利品」红底白字胶囊
    ('build-complete-bubble.png', tp.TabbedPageType.BUILD),  # 带蓝色「完成」气泡 (模板本身无气泡)
    ('mission-exclamation-bubble.png', tp.TabbedPageType.MISSION),  # 带红色 ! 角标及气泡
    ('friend-bubble.png', tp.TabbedPageType.FRIEND),  # 好友页带气泡
]
_TABBED_FIXTURES = FIXTURES / 'tabbed'


def _load_fixture_canvas(filename: str) -> np.ndarray:
    """把 1280x54 顶部条带 fixture 贴回 1280x720 深色画布，恢复顶部 7.5% 的相对坐标。"""
    from PIL import Image

    with Image.open(_TABBED_FIXTURES / filename) as im:
        strip = np.array(im.convert('RGB'))
    canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
    canvas[: strip.shape[0], : strip.shape[1]] = strip
    return canvas


def test_match_binarizes_exactly_one_unified_strip(monkeypatch: pytest.MonkeyPatch) -> None:
    """一次识别只生成一条统一条带 (只抹气泡并二值化一次)，不做二次宽度复核。"""
    shapes: list[tuple[int, ...]] = []
    original = tp._binarize_tabbar

    def _spy(screen: np.ndarray) -> np.ndarray:
        result = original(screen)
        shapes.append(result.shape)
        return result

    monkeypatch.setattr(tp, '_binarize_tabbar', _spy)
    matched = tp._match_page_type(_load_fixture_canvas('build-complete-bubble.png'))

    assert matched is not None
    assert matched[0] is tp.TabbedPageType.BUILD
    assert shapes == [(tp._REF_H, tp._STRIP_W)]


def test_all_candidates_share_exact_denominator() -> None:
    """5 个候选的分数都等于同一条二值条带上的覆盖度，分母完全一致。"""
    screen = _load_fixture_canvas('map-loot-pill.png')
    strip = tp._binarize_tabbar(screen)
    scores = tp.score_all_pages(screen)

    assert set(scores) == set(tp.TabbedPageType)
    for page_type, score in scores.items():
        expected = float((strip & tp._get_templates()[page_type]).sum()) / int(strip.sum())
        assert score == pytest.approx(expected, abs=1e-12), page_type


def test_erase_tab_badges_pixel_behavior() -> None:
    """抹除函数把红胶囊与蓝气泡区域填成背景色，框外不动且不修改原图。"""
    screen = np.full((720, 1280, 3), _BG, dtype=np.uint8)
    screen[10:40, 900:940] = _WHITE  # 右侧框外白色笔画 (远离蓝气泡框与红胶囊)
    # 在 x≈0.322w, y=20 处画一颗红底白心胶囊 (避开所有探测点)
    cx, cy = int(1280 * 0.322), 20
    cv2.ellipse(screen, (cx, cy), (38, 16), 0, 0, 360, _RED, -1)
    cv2.ellipse(screen, (cx, cy), (20, 7), 0, 0, 360, _WHITE, -1)
    dirty = screen.copy()
    snapshot = dirty.copy()

    cleaned = tp._erase_tab_badges(dirty)

    assert np.array_equal(dirty, snapshot), '不应修改调用方传入的原图'
    # 红胶囊中心 (原本白心处) 已变成背景色
    assert tuple(cleaned[cy, cx]) == tuple(_BG)
    # 蓝气泡固定框内变成背景色
    x0, x1 = int(1280 * tp._BLUE_BADGE_X[0]), int(1280 * tp._BLUE_BADGE_X[1])
    assert (cleaned[2 : int(int(720 * tp._CROP_Y) * 0.97), x0:x1] == _BG).all()
    # 框外白色笔画完全保留
    assert (cleaned[10:40, 900:940] == _WHITE).all()


@pytest.mark.parametrize(('filename', 'expected'), _BUBBLE_FIXTURES)
def test_real_bubble_fixtures_identify_expected_page(
    filename: str, expected: tp.TabbedPageType
) -> None:
    """带气泡的真实条带截图 (含压缩后) 标签探测、类型识别与注册查询均正确。"""
    canvas = _load_fixture_canvas(filename)

    assert tp.is_tabbed_page(canvas)
    assert tp.identify_page_type(canvas) is expected
    match = tp.check_tabbed_page(canvas, expected)
    assert match.matched
    assert match.score > tp._MATCH_THRESHOLD


@pytest.mark.parametrize(('filename', 'expected'), _BUBBLE_FIXTURES)
def test_real_bubble_fixtures_with_extra_loot_pill(
    filename: str, expected: tp.TabbedPageType
) -> None:
    """原图已有气泡的基础上再压一颗随机位置战利品胶囊，仍能识别本页。"""
    canvas = _load_fixture_canvas(filename)
    dirty = canvas.copy()
    cx, cy = int(1280 * 0.322), 20
    cv2.ellipse(dirty, (cx, cy), (38, 16), 0, 0, 360, _RED, -1)
    cv2.ellipse(dirty, (cx, cy), (20, 7), 0, 0, 360, _WHITE, -1)

    assert tp.identify_page_type(dirty) is expected


def test_real_mission_screenshot_identifies_as_mission() -> None:
    """仓库既有任务页裁片 (含「限时」标签与活动通知角标) 应识别为任务页。"""
    screen = read_rgb(FIXTURES / 'mission' / 'tab-strip.png')
    canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
    canvas[: screen.shape[0]] = screen

    assert tp.is_tabbed_page(canvas)
    assert tp.get_active_tab_index(canvas) == 0
    assert tp.identify_page_type(canvas) is tp.TabbedPageType.MISSION
    match = tp.check_tabbed_page(canvas, tp.TabbedPageType.MISSION)
    assert match.matched
    assert 0.6 < match.score <= 1.0
    assert get_current_page(canvas) == PageName.MISSION
