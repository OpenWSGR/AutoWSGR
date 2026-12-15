"""Tests for autowsgr.emulator.os_control.base."""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.emulator.os_control import create_emulator_manager
from autowsgr.emulator.os_control.base import EmulatorProcessManager
from autowsgr.emulator.os_control.linux import LinuxEmulatorManager
from autowsgr.emulator.os_control.macos import MacEmulatorManager
from autowsgr.emulator.os_control.windows import WindowsEmulatorManager
from autowsgr.infra import EmulatorConfig, EmulatorError
from autowsgr.types import EmulatorType, OSType


def test_restart_stops_before_starting() -> None:
    manager = MagicMock(spec=EmulatorProcessManager)
    EmulatorProcessManager.restart(manager)
    assert manager.method_calls == [call.stop(), call.start()]


@pytest.mark.parametrize('retries', [0, 2])
def test_wait_until_online_stops_polling_when_ready(retries: int) -> None:
    manager = MagicMock(spec=EmulatorProcessManager)
    manager.is_running.side_effect = [False] * retries + [True]
    with patch('autowsgr.emulator.os_control.base.time.sleep') as sleep:
        EmulatorProcessManager.wait_until_online(manager, timeout=10)
    assert sleep.call_args_list == [call(1)] * retries
    assert manager.is_running.call_count == retries + 1


def test_wait_until_online_times_out() -> None:
    manager = MagicMock(spec=EmulatorProcessManager)
    manager.is_running.return_value = False
    with (
        patch('autowsgr.emulator.os_control.base.time.monotonic', side_effect=[0, 0.5, 2]),
        patch('autowsgr.emulator.os_control.base.time.sleep') as sleep,
        pytest.raises(EmulatorError, match='模拟器启动超时'),
    ):
        EmulatorProcessManager.wait_until_online(manager, timeout=1)
    sleep.assert_called_once_with(1)


@pytest.mark.parametrize(
    ('os_type', 'expected'),
    [
        (OSType.windows, WindowsEmulatorManager),
        (OSType.macos, MacEmulatorManager),
        (OSType.linux, LinuxEmulatorManager),
    ],
)
def test_manager_for_platform(os_type: OSType, expected: type[EmulatorProcessManager]) -> None:
    config = EmulatorConfig(type=EmulatorType.leidian, path='/emu/path', serial='emulator-5554')
    manager = create_emulator_manager(config, os_type=os_type)
    assert isinstance(manager, expected)
    assert manager._serial == 'emulator-5554'
    assert manager._path == '/emu/path'


def test_create_emulator_manager_unknown_os_raises() -> None:
    """create_emulator_manager with unknown os_type raises EmulatorError."""
    config = MagicMock()
    with pytest.raises(EmulatorError, match='不支持的操作系统'):
        create_emulator_manager(config, os_type=MagicMock())


def test_create_emulator_manager_auto_detect_windows() -> None:
    """create_emulator_manager with os_type=None mocks OSType.auto to return windows."""
    config = MagicMock()
    with patch('autowsgr.emulator.os_control.OSType.auto', return_value=OSType.windows):
        manager = create_emulator_manager(config, os_type=None)
    assert isinstance(manager, WindowsEmulatorManager)
