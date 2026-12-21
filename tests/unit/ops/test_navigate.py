"""测试 autowsgr.ops.navigate。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.emulator.frame import CapturedFrame
from autowsgr.ops.navigate import _goto_page, goto_page, identify_current_page
from autowsgr.types import PageName
from autowsgr.ui.stack import UIStack
from autowsgr.ui.utils import NavConfig, NavigationError, click_and_wait_for_page
from autowsgr.ui.utils.navigation import NavigationClickTimeoutError


if TYPE_CHECKING:
    from collections.abc import Iterator


class TestIdentifyCurrentPage:
    """identify_current_page 测试。"""

    def test_first_attempt_success(self) -> None:
        ctx = MagicMock()
        with patch(
            'autowsgr.ops.navigate.get_current_page',
            return_value='main_page',
        ):
            assert identify_current_page(ctx) == 'main_page'

    def test_retry_then_success(self) -> None:
        ctx = MagicMock()
        with (
            patch(
                'autowsgr.ops.navigate.get_current_page',
                side_effect=[None, None, 'main_page'],
            ),
            patch('autowsgr.ops.navigate.time.sleep') as mock_sleep,
        ):
            assert identify_current_page(ctx) == 'main_page'
            assert mock_sleep.call_count == 2

    def test_all_attempts_fail(self) -> None:
        ctx = MagicMock()
        with (
            patch(
                'autowsgr.ops.navigate.get_current_page',
                return_value=None,
            ),
            patch('autowsgr.ops.navigate.time.sleep'),
        ):
            assert identify_current_page(ctx) is None


class TestGotoPage:
    """_goto_page 导航逻辑测试。"""

    @pytest.fixture(autouse=True)
    def _mock_save_image(self) -> Iterator[None]:
        with patch('autowsgr.infra.logger.save_image'):
            yield

    def test_already_at_target(self) -> None:
        ctx = MagicMock()
        with (
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                return_value='main_page',
            ),
            patch('autowsgr.ops.navigate.find_path') as mock_find,
        ):
            _goto_page(ctx, 'main_page')
            mock_find.assert_not_called()

    def test_normal_navigation(self) -> None:
        ctx = MagicMock()
        edge = MagicMock()
        edge.source = 'main_page'
        edge.target = 'map_page'
        edge.description = 'go_to_sortie'
        edge.action = MagicMock()

        with (
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                side_effect=['main_page', 'map_page'],
            ),
            patch(
                'autowsgr.ops.navigate.find_path',
                return_value=[edge],
            ),
        ):
            _goto_page(ctx, 'map_page')
            edge.action.assert_called_once_with(ctx)

    def test_path_not_found(self) -> None:
        ctx = MagicMock()
        with (
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                return_value='main_page',
            ),
            patch(
                'autowsgr.ops.navigate.find_path',
                return_value=None,
            ),
            pytest.raises(NavigationError, match='无法找到'),
        ):
            _goto_page(ctx, 'unknown_page')

    def test_step_limit_exceeded(self) -> None:
        ctx = MagicMock()
        edge = MagicMock()
        edge.action = MagicMock()

        # 每次 identify 都返回同一个页面，edge.action 不改变页面
        with (
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                return_value='main_page',
            ),
            patch(
                'autowsgr.ops.navigate.find_path',
                return_value=[edge],
            ),
            pytest.raises(NavigationError, match='步数超限'),
        ):
            _goto_page(ctx, 'map_page')

    def test_cannot_identify_page(self) -> None:
        ctx = MagicMock()
        with (
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                return_value=None,
            ),
            pytest.raises(NavigationError, match='无法识别'),
        ):
            _goto_page(ctx, 'map_page')


class TestGotoPageWrapper:
    """goto_page 包装器重试测试。"""

    def test_click_limit_survives_route_recovery(self) -> None:
        ctx = MagicMock(ui_stack=UIStack())
        ctx.stop_event.is_set.return_value = False
        screen = np.zeros((90, 160, 3), dtype=np.uint8)
        ctx.ctrl.screenshot.return_value = screen
        # 零等待下两帧可能处于同一时钟刻度，明确用序号区分解码帧。
        ctx.ctrl.capture_frame.side_effect = [CapturedFrame(screen, i, 1.0) for i in (1, 2)]
        edge = MagicMock(target=PageName.MAP)
        edge.action.side_effect = lambda ctx: click_and_wait_for_page(
            ctx.ctrl,
            (0.1, 0.2),
            lambda _: False,
            retry_if=lambda _: True,
            config=NavConfig(timeout=0, retry_delay=0),
        )
        with (
            patch('autowsgr.ui.utils.navigation.time') as clock,
            patch('autowsgr.ops.navigate.identify_current_page', return_value=PageName.MAIN),
            patch('autowsgr.ui.page.get_current_page', return_value=PageName.MAIN),
            patch('autowsgr.ops.navigate.find_path', return_value=[edge]),
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(NavigationClickTimeoutError),
        ):
            clock.monotonic.return_value = 1.0
            goto_page(ctx, PageName.MAP)
        assert ctx.ctrl.click.call_args_list == [call(0.1, 0.2)] * 2
        assert ctx.ui_stack.pages() == (PageName.MAIN,)
        save.assert_called_once()

    @pytest.mark.parametrize('actual', [PageName.SIDEBAR, None])
    def test_click_timeout_only_replans_from_an_identified_new_page(
        self, actual: PageName | None
    ) -> None:
        ctx = MagicMock(ui_stack=UIStack())
        ctx.stop_event.is_set.return_value = False
        ctx.ctrl.screenshot.return_value = np.zeros((90, 160, 3), dtype=np.uint8)
        first = MagicMock(target=PageName.MAIN)
        first.action.side_effect = NavigationClickTimeoutError('未返回主页面')
        second = MagicMock(target=PageName.FRIEND)
        with (
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                side_effect=[PageName.MAP, actual, PageName.FRIEND],
            ),
            patch('autowsgr.ui.page.get_current_page', return_value=actual),
            patch('autowsgr.ops.navigate.find_path', side_effect=[[first], [second]]) as find,
        ):
            if actual is None:
                with pytest.raises(NavigationClickTimeoutError):
                    goto_page(ctx, PageName.FRIEND)
                second.action.assert_not_called()
                assert ctx.ui_stack.current is None
            else:
                goto_page(ctx, PageName.FRIEND)
                find.assert_called_with(PageName.SIDEBAR, PageName.FRIEND)
                second.action.assert_called_once_with(ctx)
                assert ctx.ui_stack.current == PageName.FRIEND
        first.action.assert_called_once_with(ctx)

    def test_success_no_retry(self) -> None:
        ctx = MagicMock()
        with patch(
            'autowsgr.ops.navigate._goto_page',
        ) as mock_goto:
            goto_page(ctx, 'main_page')
            mock_goto.assert_called_once_with(ctx, 'main_page', dismiss_user_info=True)

    def test_retry_on_navigation_error(self) -> None:
        ctx = MagicMock()
        with (
            patch(
                'autowsgr.ops.navigate._goto_page',
                side_effect=[NavigationError('fail'), None],
            ) as mock_goto,
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                return_value='main_page',
            ),
        ):
            goto_page(ctx, 'map_page')
            assert mock_goto.call_count == 2

    def test_retry_raises_again(self) -> None:
        ctx = MagicMock()
        with (
            patch(
                'autowsgr.ops.navigate._goto_page',
                side_effect=NavigationError('fail'),
            ),
            patch(
                'autowsgr.ops.navigate.identify_current_page',
                return_value='main_page',
            ),
            pytest.raises(NavigationError),
        ):
            goto_page(ctx, 'map_page')
