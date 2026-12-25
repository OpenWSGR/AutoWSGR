"""标签页模板完整性回归测试。

背景: 第 5 个 tab (地图页「决战」/ 任务页「限时」) 中心 x≈0.698,
曾在模板视野 (左侧 63%) 之外，导致切到该 tab 后页面识别失败或模板缺标签。
现统一条带为左侧 76.5% (729 标准像素宽，避开 rel 0.769 起的资源计数器方框)，
地图页与任务页模板加载宽度均为 729；若有人用旧 63% 比例重新生成模板，本测试会失败。
"""

import numpy as np
import pytest

from autowsgr.ui.tabbed_page import (
    _CROP_X,
    _CROP_X_MAP,
    _REF_W,
    _STRIP_CROP_X,
    TabbedPageType,
    _get_templates,
    _ref_width,
    check_tabbed_page,
)


def test_unified_crop_width_covers_fifth_tab_without_counter_box():
    """统一条带与五标签裁剪比例必须覆盖第 5 个标签文字，同时避开 0.769 处的资源方框。"""
    assert _STRIP_CROP_X[TabbedPageType.MAP] == _CROP_X_MAP
    assert _STRIP_CROP_X[TabbedPageType.MISSION] == _CROP_X_MAP
    assert 0.7622 < _CROP_X_MAP < 0.769


def test_template_widths_match_crop_ratio():
    """每个加载后模板的宽度必须与其原生裁剪比例对应。"""
    templates = _get_templates()
    assert set(templates) == set(_STRIP_CROP_X)
    for page_type, tmpl in templates.items():
        assert tmpl.shape == (40, _ref_width(_STRIP_CROP_X[page_type])), page_type


def test_five_tab_templates_have_content_beyond_default_width():
    """地图与任务模板超出 600 宽的部分 (第 5 个 tab 区域) 必须有白色像素。"""
    templates = _get_templates()
    for page_type in (TabbedPageType.MAP, TabbedPageType.MISSION):
        tmpl = templates[page_type]
        assert tmpl.shape[1] == _ref_width(_CROP_X_MAP)
        assert tmpl[:, _REF_W:].any(), page_type

    for page_type in (TabbedPageType.BUILD, TabbedPageType.INTENSIFY, TabbedPageType.FRIEND):
        assert templates[page_type].shape[1] == _ref_width(_CROP_X), page_type


@pytest.mark.parametrize('page_type', list(TabbedPageType))
def test_blank_screen_cannot_match_any_tabbed_page(page_type: TabbedPageType) -> None:
    match = check_tabbed_page(np.zeros((540, 960, 3), dtype=np.uint8), page_type)
    assert not match.matched
    assert match.score == 0
