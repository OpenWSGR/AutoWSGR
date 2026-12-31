"""标签页模板完整性与单阈值命中规则测试。

5 个参考模板统一为 729x40 (对应左侧 76.5% 条带)，覆盖第 5 个标签，
同时避开 rel 0.769 起的资源计数器方框；单条带排序后最高覆盖度须 > 0.6 才命中，
全部 <=0.6 一律视为识别失败。
"""

import numpy as np
import pytest

from autowsgr.ui import tabbed_page as tp
from autowsgr.ui.tabbed_page import (
    _CROP_X_MAP,
    _MATCH_THRESHOLD,
    _REF_H,
    _STRIP_W,
    TabbedPageType,
    _get_templates,
    check_tabbed_page,
)


def test_unified_crop_width_covers_fifth_tab_without_counter_box():
    """统一条带裁剪比例必须覆盖第 5 个标签文字，同时避开 0.769 处的资源方框。"""
    assert 0.7622 < _CROP_X_MAP < 0.769


def test_all_templates_share_unified_strip_size():
    """5 个加载后的参考模板必须全部是 729x40 布尔数组。"""
    templates = _get_templates()
    assert set(templates) == set(TabbedPageType)
    for page_type, tmpl in templates.items():
        assert tmpl.shape == (_REF_H, _STRIP_W), page_type
        assert tmpl.dtype == bool, page_type


def test_five_tab_templates_have_content_beyond_old_600_width():
    """地图与任务模板超出旧 600 宽的部分 (第 5 个 tab 区域) 必须有白色像素。"""
    templates = _get_templates()
    for page_type in (TabbedPageType.MAP, TabbedPageType.MISSION):
        assert templates[page_type][:, 600:].any(), page_type


@pytest.mark.parametrize('page_type', list(TabbedPageType))
def test_blank_screen_cannot_match_any_tabbed_page(page_type: TabbedPageType) -> None:
    match = check_tabbed_page(np.zeros((540, 960, 3), dtype=np.uint8), page_type)
    assert not match.matched
    assert match.score == 0


@pytest.mark.parametrize('top_score', [0.0, 0.3, _MATCH_THRESHOLD])
def test_all_scores_at_or_below_threshold_fail(
    monkeypatch: pytest.MonkeyPatch, top_score: float
) -> None:
    """全部候选 <=0.6 (含恰好等于 0.6) 时一律返回 None。"""
    scores = dict.fromkeys(tp.TabbedPageType, top_score)
    monkeypatch.setattr(tp, 'score_all_pages', lambda _screen: scores)
    assert tp._match_page_type(np.zeros((720, 1280, 3), dtype=np.uint8)) is None


def test_top_score_above_threshold_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """存在 >0.6 的候选时返回覆盖度最高者及其统一条带覆盖度。"""
    scores = dict.fromkeys(tp.TabbedPageType, 0.2)
    scores[tp.TabbedPageType.INTENSIFY] = 0.61
    monkeypatch.setattr(tp, 'score_all_pages', lambda _screen: scores)
    assert tp._match_page_type(np.zeros((720, 1280, 3), dtype=np.uint8)) == (
        tp.TabbedPageType.INTENSIFY,
        0.61,
    )
