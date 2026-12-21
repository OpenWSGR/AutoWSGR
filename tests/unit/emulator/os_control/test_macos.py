"""模拟器进程管理与状态检测（macos）。"""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import call, patch

import pytest

from autowsgr.emulator import MacEmulatorManager
from autowsgr.emulator.os_control.base import RunningInstance
from autowsgr.infra import EmulatorConfig, EmulatorError, EmulatorNotFoundError
from autowsgr.types import EmulatorType


if TYPE_CHECKING:
    from pathlib import Path


class TestMacEmulatorManager:
    """macOS 模拟器管理器测试。"""

    def test_is_running_no_process_name(self):
        config = EmulatorConfig(type=EmulatorType.mumu, process_name=None)
        mgr = MacEmulatorManager(config)
        assert mgr.is_running() is False

    def test_is_running_process_not_found(self):
        config = EmulatorConfig(type=EmulatorType.bluestacks, process_name='bluestacks')
        mgr = MacEmulatorManager(config)
        from subprocess import CalledProcessError

        with patch('subprocess.check_output', side_effect=CalledProcessError(1, 'pgrep')):
            assert mgr.is_running() is False

    def test_is_running_non_mumu(self):
        config = EmulatorConfig(type=EmulatorType.bluestacks, process_name='bluestacks')
        mgr = MacEmulatorManager(config)
        with patch('subprocess.check_output', return_value=b'12345'):
            assert mgr.is_running() is True

    def test_start_no_path_raises(self):
        config = EmulatorConfig(type=EmulatorType.bluestacks, path=None)
        mgr = MacEmulatorManager(config)
        with pytest.raises(EmulatorNotFoundError, match='路径'):
            mgr.start()

    def test_stop_no_process_name_raises(self):
        config = EmulatorConfig(type=EmulatorType.bluestacks, process_name=None)
        mgr = MacEmulatorManager(config)
        with pytest.raises(EmulatorError, match='进程名'):
            mgr.stop()

    def test_stop_mumu_noop(self):
        config = EmulatorConfig(type=EmulatorType.mumu, process_name='mumu')
        mgr = MacEmulatorManager(config)
        with patch('autowsgr.emulator.os_control.macos.subprocess.Popen') as popen:
            mgr.stop()
        popen.assert_not_called()


def test_is_running_mumu_matching_port() -> None:
    """is_running returns True for mumu when adb_port matches."""
    config = EmulatorConfig(
        type=EmulatorType.mumu,
        process_name='test',
        serial='127.0.0.1:5555',
    )
    manager = MacEmulatorManager(config)
    with (
        patch(
            'autowsgr.emulator.os_control.macos.subprocess.check_output',
            return_value=b'1234',
        ),
        patch.object(
            manager,
            '_get_mumu_info',
            return_value={'return': {'results': [{'adb_port': '5555'}]}},
        ),
    ):
        assert manager.is_running() is True


def test_is_running_mumu_no_matching_port() -> None:
    """is_running returns False for mumu when adb_port does not match."""
    config = EmulatorConfig(
        type=EmulatorType.mumu,
        process_name='test',
        serial='127.0.0.1:5555',
    )
    manager = MacEmulatorManager(config)
    with (
        patch(
            'autowsgr.emulator.os_control.macos.subprocess.check_output',
            return_value=b'1234',
        ),
        patch.object(
            manager,
            '_get_mumu_info',
            return_value={'return': {'results': [{'adb_port': '5556'}]}},
        ),
    ):
        assert manager.is_running() is False


def test_start_non_mumu_success() -> None:
    """start opens non-mumu emulator with 'open -a' and waits until online."""
    config = EmulatorConfig(type=EmulatorType.leidian, path='/App')
    manager = MacEmulatorManager(config)
    with (
        patch(
            'autowsgr.emulator.os_control.macos.subprocess.Popen',
        ) as mock_popen,
        patch.object(manager, 'wait_until_online'),
    ):
        manager.start()
        mock_popen.assert_called_once_with(['open', '-a', '/App'])


def test_start_mumu_success() -> None:
    """start opens mumu emulator and calls _mumu_restart_instance."""
    config = EmulatorConfig(type=EmulatorType.mumu, path='/App')
    manager = MacEmulatorManager(config)
    with (
        patch(
            'autowsgr.emulator.os_control.macos.subprocess.Popen',
        ) as mock_popen,
        patch.object(manager, 'wait_until_online'),
        patch.object(manager, '_mumu_restart_instance') as mock_restart,
    ):
        manager.start()
        mock_popen.assert_called_once_with(['open', '-a', '/App'])
        mock_restart.assert_called_once()


def test_stop_non_mumu_success() -> None:
    """stop kills non-mumu process with pkill."""
    config = EmulatorConfig(type=EmulatorType.leidian, process_name='test')
    manager = MacEmulatorManager(config)
    with patch(
        'autowsgr.emulator.os_control.macos.subprocess.Popen',
    ) as mock_popen:
        manager.stop()
        mock_popen.assert_called_once_with(
            ['pkill', '-9', '-f', 'test'],
        )


@pytest.fixture
def manager(tmp_path: Path) -> MacEmulatorManager:
    tool = tmp_path / 'MuMu.app' / 'Contents' / 'MacOS' / 'mumutool'
    tool.parent.mkdir(parents=True)
    tool.touch()
    return MacEmulatorManager(
        EmulatorConfig(
            type=EmulatorType.mumu, path=str(tmp_path / 'MuMu.app'), serial='127.0.0.1:5555'
        )
    )


def _response(*rows: dict) -> subprocess.CompletedProcess:
    result = {'errcode': 0, 'return': {'results': rows}}
    return subprocess.CompletedProcess([], 0, json.dumps(result).encode())


@pytest.mark.parametrize('port', ['5555', 5555])
def test_mumu_restart_uses_device_index_not_position(
    manager: MacEmulatorManager, port: str | int
) -> None:
    info = _response(
        {'index': 4, 'adb_port': 6666},
        {'index': 9, 'state': 'running', 'adb_port': port, 'pid': '812'},
    )
    with patch('subprocess.run', side_effect=[info, info, _response()]) as run:
        instance = manager.running_instance()
        assert instance == RunningInstance(9, 812)
        manager.request_restart(instance, lambda: False)
    tool = manager._mumu_tool
    assert run.call_args_list == [
        call([tool, 'info', 'all'], capture_output=True, timeout=15, check=True),
        call([tool, 'info', 'all'], capture_output=True, timeout=15, check=True),
        call([tool, 'restart', '9'], capture_output=True, timeout=15, check=True),
    ]


@pytest.mark.parametrize(
    'output',
    [
        b'not json',
        b'[]',
        b'{"return":null}',
        b'{"errcode":5}',
        subprocess.TimeoutExpired('mumutool', 15),
        subprocess.CalledProcessError(1, 'mumutool'),
    ],
)
def test_mumu_invalid_or_missing_info_never_restarts(
    manager: MacEmulatorManager, output: bytes | Exception
) -> None:
    result = subprocess.CompletedProcess([], 0, output) if isinstance(output, bytes) else output
    with patch('subprocess.run', side_effect=[result]) as run, pytest.raises(EmulatorError):
        manager.running_instance()
    run.assert_called_once()


def test_get_mumu_info_missing_tool(manager: MacEmulatorManager) -> None:
    with patch('os.path.isfile', return_value=False), patch('subprocess.run') as run:
        assert manager._get_mumu_info() == {}
    run.assert_not_called()


@pytest.mark.parametrize(
    'change',
    [
        {'pid': 813},
        {'pid': 0},
        {'index': None},
        {'index': 11},
        {'state': 'stopped'},
        {'adb_port': 5556},
        {'adb_host_ip': '10.0.0.2'},
        {'duplicate': True},
        {'cancelled': True},
    ],
)
def test_mac_unconfirmed_or_changed_instance_is_not_restarted(
    manager: MacEmulatorManager, change: dict
) -> None:
    row = {'index': 9, 'state': 'running', 'adb_port': 5555, 'pid': 812}
    rows = [row, row] if 'duplicate' in change else [{**row, **change}]
    with (
        patch('subprocess.run', side_effect=[_response(*rows)]) as run,
        pytest.raises(EmulatorError),
    ):
        manager.request_restart(RunningInstance(9, 812), lambda: 'cancelled' in change)
    run.assert_called_once()


def test_mumu_manual_start_uses_sparse_index(manager: MacEmulatorManager) -> None:
    with patch(
        'subprocess.run', side_effect=[_response({'adb_port': '5555', 'index': 9}), _response()]
    ) as run:
        manager._mumu_restart_instance()
    assert run.call_args.args[0] == [manager._mumu_tool, 'restart', '9']


@pytest.mark.parametrize('row', [{'adb_port': 5556, 'index': 1}, {'adb_port': '5555'}])
def test_mumu_manual_start_never_guesses_index(manager: MacEmulatorManager, row: dict) -> None:
    with patch('subprocess.run', side_effect=[_response(row)]) as run:
        manager._mumu_restart_instance()
    run.assert_called_once()
