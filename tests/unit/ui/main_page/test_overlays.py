"""主页面每日浮层操作的无设备单元测试。"""

from __future__ import annotations

from unittest.mock import MagicMock, call

import cv2
import numpy as np
import pytest

import autowsgr.ui.utils as ui_utils
from autowsgr.context import GameContext
from autowsgr.image_resources import Templates
from autowsgr.ops.navigate import goto_page, identify_current_page
from autowsgr.ops.startup import go_main_page
from autowsgr.types import PageName
from autowsgr.ui.main_page import MainPage, overlays
from autowsgr.ui.main_page.constants import DismissCoord
from autowsgr.ui.utils import navigation
from autowsgr.vision import ImageChecker


@pytest.mark.parametrize('second_confirmed', [False, True])
def test_dismiss_sign_handles_optional_second_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    *,
    second_confirmed: bool,
) -> None:
    """签到首次确认必须处理，第二段确认存在时继续点击。"""
    ctrl = MagicMock()
    confirm = MagicMock(side_effect=[True, second_confirmed])
    sleep = MagicMock()
    monkeypatch.setattr(ui_utils, 'confirm_operation', confirm)
    monkeypatch.setattr(overlays.time, 'sleep', sleep)

    overlays.dismiss_sign(ctrl)

    ctrl.click.assert_called_once_with(*DismissCoord.SIGN_CONFIRM.xy)
    assert confirm.call_args_list == [
        call(ctrl, must_confirm=True, timeout=overlays._SIGN_CONFIRM_TIMEOUT),
        call(ctrl, must_confirm=False, timeout=overlays._SIGN_CONFIRM_TIMEOUT),
    ]
    sleep.assert_called_once_with(overlays._SIGN_CONFIRM_WAIT)


@pytest.mark.parametrize(
    ('template_name', 'expected'),
    [
        ('overlay_news', overlays.OverlayKind.NEWS),
        ('overlay_sign', overlays.OverlayKind.SIGN),
        ('overlay_booking', overlays.OverlayKind.BOOKING),
        ('overlay_user_info', overlays.OverlayKind.USER_INFO),
    ],
)
def test_detect_overlay_uses_templates(
    monkeypatch: pytest.MonkeyPatch,
    *,
    template_name: str,
    expected: overlays.OverlayKind,
) -> None:
    """浮层检测改用图像模板匹配 (含 USER_INFO 新增分支)。"""
    monkeypatch.setattr(
        ImageChecker, 'template_exists', lambda _s, t, **_k: t.name == template_name
    )
    assert overlays.detect_overlay(MagicMock()) is expected


def test_detect_overlay_none_when_no_match(monkeypatch: pytest.MonkeyPatch) -> None:
    """无浮层命中时返回 None。"""
    monkeypatch.setattr(ImageChecker, 'template_exists', lambda *_a, **_k: False)
    assert overlays.detect_overlay(MagicMock()) is None


def test_return_to_main_waits_for_user_info_to_close(
    monkeypatch: pytest.MonkeyPatch, fake_clock: MagicMock
) -> None:
    """#517 的提督信息未遮住主页模板。关闭后要等到弹窗消失、主页可见。"""
    monkeypatch.setattr(navigation, 'time', fake_clock)
    home = np.zeros((540, 960, 3), dtype=np.uint8)
    base = Templates.MainPage.MAIN.image
    h, w = base.shape[:2]
    home[100 : 100 + h, 100 : 100 + w] = base
    covered = home.copy()
    info = cv2.resize(
        Templates.MainPage.USER_INFO.image, (0, 0), fx=0.75, fy=0.75, interpolation=cv2.INTER_AREA
    )
    h, w = info.shape[:2]
    covered[397 : 397 + h, 677 : 677 + w] = info
    assert MainPage.is_current_page(covered)
    assert MainPage.detect_overlay(covered) is overlays.OverlayKind.USER_INFO
    ctrl = MagicMock()
    ctx = GameContext(ctrl=ctrl, config=MagicMock())
    after_click = iter([covered, np.zeros_like(home), home])
    ctrl.screenshot.side_effect = lambda: next(after_click) if ctrl.click.called else covered

    goto_page(ctx, PageName.MAIN)

    ctrl.click.assert_called_once_with(*DismissCoord.USER_INFO_CLOSE.xy)
    assert next(after_click, None) is None
    assert ctx.current_page == PageName.MAIN


def test_identification_and_explicit_opt_out_preserve_user_info(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """只识别画面或明确要求保留浮层时，不能点击关闭。"""
    monkeypatch.setattr(
        'autowsgr.ops.navigate.get_current_page', lambda *_, **_kw: PageName.MAIN.value
    )
    monkeypatch.setattr(
        ImageChecker, 'template_exists', lambda _s, t, **_kw: t.name == 'overlay_user_info'
    )
    ctrl = MagicMock()
    ctx = GameContext(ctrl=ctrl, config=MagicMock())
    assert identify_current_page(ctx) == PageName.MAIN
    go_main_page(ctx, dismiss_overlays=False)
    ctrl.click.assert_not_called()


def test_stuck_user_info_blocks_navigation(
    monkeypatch: pytest.MonkeyPatch, fake_clock: MagicMock
) -> None:
    """关闭无效时不穿透点击出征按钮，也不连续点击关闭。"""
    monkeypatch.setattr(navigation, 'time', fake_clock)
    monkeypatch.setattr('autowsgr.ui.page.get_current_page', lambda *_, **_kw: PageName.MAIN)
    monkeypatch.setattr('autowsgr.infra.logger.save_image', MagicMock())
    monkeypatch.setattr(
        ImageChecker,
        'template_exists',
        lambda _s, t, **_kw: t.name in {'overlay_user_info', 'page_main'},
    )
    ctrl = MagicMock()
    page = MainPage(GameContext(ctrl=ctrl, config=MagicMock()))

    with pytest.raises(ui_utils.NavigationError, match='提督信息'):
        page.go_to_sortie()

    ctrl.click.assert_called_once_with(*DismissCoord.USER_INFO_CLOSE.xy)
