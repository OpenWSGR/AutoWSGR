"""页面到达、离开与操作确认的超时及重试约定。"""

from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.emulator import AndroidController
from autowsgr.ui import page
from autowsgr.ui.utils import navigation
from autowsgr.ui.utils.navigation import (
    DEFAULT_NAV_CONFIG,
    NavConfig,
    NavigationError,
    click_and_wait_leave_page,
    confirm_operation,
    wait_for_page,
    wait_leave_page,
)


@pytest.fixture
def ctrl(monkeypatch: pytest.MonkeyPatch, fake_clock: MagicMock) -> MagicMock:
    monkeypatch.setattr(navigation, 'time', fake_clock)
    monkeypatch.setattr(page, 'get_current_page', lambda *_, **_kw: 'other')
    device = MagicMock(spec=AndroidController)
    device.screenshot.return_value = np.zeros((12, 16, 3), dtype=np.uint8)
    return device


def test_nav_config_is_frozen() -> None:
    assert NavConfig(max_retries=2, retry_delay=1, timeout=5, interval=0.5) == DEFAULT_NAV_CONFIG
    with pytest.raises(AttributeError):
        DEFAULT_NAV_CONFIG.max_retries = 10  # ty: ignore[invalid-assignment]  # 验证共享默认配置不可变


class TestWaitForPage:
    def test_immediate_success(self, ctrl: MagicMock, fake_clock: MagicMock) -> None:
        assert wait_for_page(ctrl, lambda _: True) is ctrl.screenshot.return_value
        ctrl.screenshot.assert_called_once()
        fake_clock.sleep.assert_not_called()

    def test_success_after_retries(self, ctrl: MagicMock, fake_clock: MagicMock) -> None:
        blank = ctrl.screenshot.return_value
        target = np.full_like(blank, 255)
        ctrl.screenshot.side_effect = [blank, blank, target]
        assert wait_for_page(ctrl, lambda s: s.mean() > 100, interval=0.25) is target
        assert fake_clock.sleep.call_args_list == [call(0.25), call(0.25)]

    def test_timeout_raises(self, ctrl: MagicMock) -> None:
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(NavigationError, match='A -> B'),
        ):
            wait_for_page(ctrl, lambda _: False, timeout=1, interval=0.5, source='A', target='B')
        assert ctrl.screenshot.call_count == 3
        save.assert_called_once_with(ctrl.screenshot.return_value, tag='NavError')


class TestProbeMode:
    """战役次数用尽等预期分支只探测页面，超时时不应写入错误截图。"""

    def test_probe_timeout_returns_none_without_raising(self, ctrl: MagicMock) -> None:
        with patch('autowsgr.infra.logger.save_image') as save:
            assert wait_leave_page(ctrl, lambda _: True, timeout=0, probe=True) is None
        save.assert_not_called()

    def test_probe_left_returns_frame(self, ctrl: MagicMock) -> None:
        assert wait_leave_page(ctrl, lambda _: False, probe=True) is ctrl.screenshot.return_value

    def test_default_mode_still_raises(self, ctrl: MagicMock) -> None:
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(NavigationError, match='离开超时'),
        ):
            wait_leave_page(ctrl, lambda _: True, timeout=0)
        save.assert_called_once_with(ctrl.screenshot.return_value, tag='NavError')


def test_leave_retries_only_after_timeout(ctrl: MagicMock, fake_clock: MagicMock) -> None:
    config = NavConfig(timeout=0, max_retries=3, retry_delay=0.75)
    checker = MagicMock(side_effect=[True, False])
    with patch('autowsgr.infra.logger.save_image'):
        frame = click_and_wait_leave_page(ctrl, (0.1, 0.2), checker, config=config)
    assert frame is ctrl.screenshot.return_value
    assert ctrl.click.call_args_list == [call(0.1, 0.2)] * 2
    fake_clock.sleep.assert_called_once_with(0.75)


def test_confirm_uses_latest_button_location(ctrl: MagicMock) -> None:
    initial = MagicMock(center=(0.5, 0.6))
    final = MagicMock(center=(0.4, 0.5))
    with patch.object(navigation.ImageChecker, 'find_any', side_effect=[None, initial, final]):
        assert confirm_operation(ctrl, timeout=1)
    ctrl.click.assert_called_once_with(*final.center)


def test_missing_confirmation_only_raises_when_required(ctrl: MagicMock) -> None:
    with (
        patch.object(navigation.ImageChecker, 'find_any', return_value=None),
        patch('autowsgr.infra.logger.save_image'),
    ):
        assert not confirm_operation(ctrl)
        with pytest.raises(NavigationError, match='确认操作超时'):
            confirm_operation(ctrl, must_confirm=True)
    ctrl.click.assert_not_called()
