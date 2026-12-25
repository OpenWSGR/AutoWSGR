"""回归覆盖：5 个候选 (含任务页) 共用同一条标签栏条带排序。

背景: 覆盖度 ``|test ∩ template| / |test|`` 的分母是「条带里的白像素总数」。
若地图/任务页裁到 76.5% (729 px) 而其余页面裁到 63% (600 px)，同一块屏幕
区域在不同候选里占分母的比例不同——分母小的候选遇到叠加物 (活动徽章、
资源计数器) 时涨得更快，分数失去可比性，地图页会被判成建造页。

修复后 :func:`score_all_pages` 只生成一条条带 (统一裁到 ``_CROP_X_MAP``)，
所有模板用 ``_pad_template`` 对齐到同宽后比较，无页面例外。
同时 ``_match_page_type`` 在候选原生宽度上复核 0.6 阈值，避免补空模板被
63%~76.5% 区间内的非模板白字压过阈值线。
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
_RESOLUTIONS = [(960, 540), (1280, 720), (1600, 896)]


def _render_frame(page_type: tp.TabbedPageType, width: int, height: int) -> np.ndarray:
    """按参考模板的原生白色像素布局渲染一帧标签栏 (仅用于匹配，不画蓝色底)。"""
    tmpl = tp._get_templates()[page_type]
    x_end = tp._STRIP_CROP_X[page_type]
    screen = np.full((height, width, 3), _BG, dtype=np.uint8)
    crop_h, crop_w = int(height * tp._CROP_Y), int(width * x_end)
    layout = (
        cv2.resize(tmpl.astype(np.uint8), (crop_w, crop_h), interpolation=cv2.INTER_NEAREST) > 0
    )
    screen[:crop_h, :crop_w][layout] = _WHITE
    return screen


def _add_right_side_noise(screen: np.ndarray) -> np.ndarray:
    """在 0.63~0.765 区间 (本例 x≈0.645) 叠加一组数字白字干扰。"""
    height, width = screen.shape[:2]
    scale = height / 720
    frame = screen.copy()
    cv2.putText(
        frame,
        '88888',
        (round(825 * width / 1280), round(37 * scale)),
        cv2.FONT_HERSHEY_SIMPLEX,
        720 / 555 * scale,
        _WHITE,
        max(1, round(2 * scale)),
        cv2.LINE_AA,
    )
    return frame


@pytest.mark.parametrize(('width', 'height'), _RESOLUTIONS)
def test_score_all_pages_binarizes_exactly_one_strip(
    monkeypatch: pytest.MonkeyPatch, width: int, height: int
) -> None:
    """所有 5 个候选只生成一条共用条带 (只二值化一次)，没有页面例外。"""
    calls: list[float] = []
    original = tp._binarize_tabbar

    def _spy(screen: np.ndarray, x_end: float = tp._CROP_X) -> np.ndarray:
        calls.append(x_end)
        return original(screen, x_end)

    monkeypatch.setattr(tp, '_binarize_tabbar', _spy)
    scores = tp.score_all_pages(_render_frame(tp.TabbedPageType.MAP, width, height))

    assert calls == [tp._CROP_X_MAP]
    assert set(scores) == set(tp.TabbedPageType)


def test_winning_wide_template_matches_with_single_binarization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """任务页与地图页原生宽度即统一条带宽度，命中时无需第二次二值化。"""
    calls: list[float] = []
    original = tp._binarize_tabbar

    def _spy(screen: np.ndarray, x_end: float = tp._CROP_X) -> np.ndarray:
        calls.append(x_end)
        return original(screen, x_end)

    monkeypatch.setattr(tp, '_binarize_tabbar', _spy)
    matched = tp._match_page_type(_render_frame(tp.TabbedPageType.MISSION, 1280, 720))

    assert matched is not None
    assert matched[0] is tp.TabbedPageType.MISSION
    assert calls == [tp._CROP_X_MAP]


@pytest.mark.parametrize(('width', 'height'), _RESOLUTIONS)
def test_shared_scores_share_the_same_denominator(width: int, height: int) -> None:
    """全部候选 (含任务页) 的分数都等于同一条带上的覆盖度，分母完全一致。"""
    screen = _render_frame(tp.TabbedPageType.MAP, width, height)
    strip = tp._binarize_tabbar(screen, tp._CROP_X_MAP)
    scores = tp.score_all_pages(screen)

    assert set(scores) == set(tp.TabbedPageType)
    for page_type, score in scores.items():
        padded = tp._pad_template(tp._get_templates()[page_type], strip.shape[1])
        expected = float((strip & padded).sum()) / int(strip.sum())
        assert score == pytest.approx(expected, abs=1e-12), page_type


@pytest.mark.parametrize(('width', 'height'), _RESOLUTIONS)
def test_mission_uses_same_strip_as_other_pages(width: int, height: int) -> None:
    """任务页没有独立条带，其在共用条带上的分数与原生条带覆盖度相等。"""
    screen = _render_frame(tp.TabbedPageType.MISSION, width, height)
    shared_strip = tp._binarize_tabbar(screen, tp._CROP_X_MAP)
    shared_score = tp._coverage(
        shared_strip,
        tp._pad_template(tp._get_templates()[tp.TabbedPageType.MISSION], shared_strip.shape[1]),
    )
    own_strip = tp._binarize_tabbar(screen, tp._STRIP_CROP_X[tp.TabbedPageType.MISSION])

    assert tp.score_all_pages(screen)[tp.TabbedPageType.MISSION] == pytest.approx(
        shared_score, abs=1e-12
    )
    assert np.array_equal(shared_strip, own_strip)


def test_pad_template_preserves_hits() -> None:
    """补空不改变命中数，只补右侧空白列。"""
    tmpl = tp._get_templates()[tp.TabbedPageType.BUILD]
    test = tmpl.copy()
    strip_width = tp._ref_width(tp._CROP_X_MAP)
    pad = strip_width - tmpl.shape[1]

    padded = tp._pad_template(tmpl, strip_width)

    assert padded.shape == (tp._REF_H, strip_width)
    assert pad > 0
    assert not padded[:, tmpl.shape[1] :].any()
    overlap = int((test & padded[:, : test.shape[1]]).sum())
    assert overlap == int((test & tmpl).sum())


def test_pad_template_crops_when_wider() -> None:
    """目标宽度小于模板时按左侧截断。"""
    tmpl = tp._get_templates()[tp.TabbedPageType.MAP]
    narrower = tp._pad_template(tmpl, tp._REF_W)

    assert narrower.shape == (tp._REF_H, tp._REF_W)
    assert np.array_equal(narrower, tmpl[:, : tp._REF_W])


@pytest.mark.parametrize(('width', 'height'), _RESOLUTIONS)
def test_map_frame_beats_build_by_clear_margin(width: int, height: int) -> None:
    """地图帧上建造模板必须明显落后 (统一分母后不再靠窄分母占便宜)。"""
    scores = tp.score_all_pages(_render_frame(tp.TabbedPageType.MAP, width, height))

    assert scores[tp.TabbedPageType.MAP] - scores[tp.TabbedPageType.BUILD] > 0.1


@pytest.mark.parametrize(('width', 'height'), _RESOLUTIONS)
@pytest.mark.parametrize(
    'page_type', [p for p in tp.TabbedPageType if p is not tp.TabbedPageType.MAP]
)
def test_other_pages_are_not_read_as_map(
    width: int, height: int, page_type: tp.TabbedPageType
) -> None:
    """其他页面帧的模板排序第一名不得是地图模板。"""
    scores = tp.score_all_pages(_render_frame(page_type, width, height))
    winner = max(scores, key=lambda key: scores[key])

    assert winner is not tp.TabbedPageType.MAP


@pytest.mark.parametrize(('width', 'height'), _RESOLUTIONS)
@pytest.mark.parametrize(
    ('page_type', 'expected'),
    [
        (tp.TabbedPageType.BUILD, tp.TabbedPageType.BUILD),
        (tp.TabbedPageType.MAP, tp.TabbedPageType.MAP),
        (tp.TabbedPageType.INTENSIFY, tp.TabbedPageType.INTENSIFY),
        (tp.TabbedPageType.MISSION, tp.TabbedPageType.MISSION),
    ],
)
def test_right_side_text_noise_does_not_break_identification(
    width: int,
    height: int,
    page_type: tp.TabbedPageType,
    expected: tp.TabbedPageType,
) -> None:
    """评审 P2 回归：右侧出现非模板数字时，必须识别出真实页面而非漏判或误判为地图。

    直接断言 ``_match_page_type`` 的结果而非「第一名不是 MAP」，防止全部低于阈值时也通过。
    """
    frame = _add_right_side_noise(_render_frame(page_type, width, height))

    matched = tp._match_page_type(frame)
    assert matched is not None
    assert matched[0] is expected
    assert matched[1] > 0.6


def test_real_mission_screenshot_identifies_as_mission() -> None:
    """实拍任务页标签栏 (含「限时」标签与活动通知角标) 应识别为任务页。"""
    screen = read_rgb(FIXTURES / 'mission' / 'tab-strip.png')
    # 从裁条补成标准 720p 画幅，保持顶部 7.5% 裁剪区域不变
    canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
    canvas[: screen.shape[0]] = screen

    assert tp.is_tabbed_page(canvas)
    assert tp.get_active_tab_index(canvas) == 0
    assert tp.identify_page_type(canvas) is tp.TabbedPageType.MISSION
    match = tp.check_tabbed_page(canvas, tp.TabbedPageType.MISSION)
    assert match.matched
    assert 0.6 < match.score <= 1.0
    assert get_current_page(canvas) == PageName.MISSION


def test_scores_are_bounded() -> None:
    """覆盖度必落在 [0, 1]。"""
    scores = tp.score_all_pages(_render_frame(tp.TabbedPageType.MAP, 1600, 896))

    assert all(0.0 <= score <= 1.0 for score in scores.values())
