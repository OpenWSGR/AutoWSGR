"""用仓库的主页面和侧边栏模板模拟点击被吞及页面迟到。"""

from unittest.mock import MagicMock, call, patch

import cv2
import numpy as np
import pytest

from autowsgr.emulator.frame import CapturedFrame
from autowsgr.image_resources import Templates
from autowsgr.ui import MainPage, NavigationError, SidebarPage
from autowsgr.ui.main_page.constants import NavCoord
from autowsgr.ui.main_page.overlays import OverlayKind
from autowsgr.ui.sidebar_page import CLICK_CLOSE
from autowsgr.ui.utils import navigation

from tests.unit.vision._helpers import embed_template_in_screen


@pytest.mark.parametrize('case', ['open', 'close', 'late', 'unexpected_drawer', 'user_info'])
def test_main_navigation_rechecks_drawer_and_overlays(case: str, fake_clock: MagicMock) -> None:
    blank = np.zeros((540, 960, 3), dtype=np.uint8)
    main = embed_template_in_screen(blank, Templates.MainPage.MAIN, 845, 470)
    drawer = embed_template_in_screen(main, Templates.Page.SIDEBAR, 0, 0)
    assert MainPage.is_current_page(drawer)
    assert SidebarPage.is_current_page(drawer)

    ctx = MagicMock()
    ctx.stop_event.is_set.return_value = False
    ctx.stop_event.wait.side_effect = fake_clock.sleep
    ctrl = ctx.ctrl
    source, target = (drawer, main) if case == 'close' else (main, drawer)
    ctrl.screenshot.side_effect = lambda: target if ctrl.click.call_count == 2 else source
    recheck = drawer if case in {'late', 'unexpected_drawer'} else source
    if case == 'user_info':
        recheck = main.copy()
        info = cv2.resize(
            Templates.MainPage.USER_INFO.image,
            (0, 0),
            fx=0.75,
            fy=0.75,
            interpolation=cv2.INTER_AREA,
        )
        h, w = info.shape[:2]
        recheck[397 : 397 + h, 677 : 677 + w] = info
        assert MainPage.is_base_page(recheck)
        assert MainPage.detect_overlay(recheck) is OverlayKind.USER_INFO
    ctrl.capture_frame.side_effect = [CapturedFrame(source, 1, 0), CapturedFrame(recheck, 2, 6)]

    with (
        patch.object(navigation, 'time', fake_clock),
        patch('autowsgr.ui.page.get_current_page', return_value=None),
        patch('autowsgr.infra.logger.save_image') as save,
    ):
        if case == 'close':
            SidebarPage(ctx).close()
            assert ctrl.click.call_args_list == [call(*CLICK_CLOSE)] * 2
        elif case in {'unexpected_drawer', 'user_info'}:
            with pytest.raises(NavigationError):
                MainPage(ctx).go_to_task()
            ctrl.click.assert_called_once_with(*NavCoord.TASK.xy)
            save.assert_called_once_with(recheck, tag='NavError')
            return
        else:
            MainPage(ctx).open_sidebar()
            clicks = 1 if case == 'late' else 2
            assert ctrl.click.call_args_list == [call(*NavCoord.SIDEBAR.xy)] * clicks
    save.assert_not_called()
