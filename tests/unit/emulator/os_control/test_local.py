"""本机 AVD 和蓝叠的进程、端口与命令边界，全程只使用测试进程替身。"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import psutil
import pytest

from autowsgr.emulator.os_control.base import RunningInstance
from autowsgr.emulator.os_control.local import AvdManager, BlueStacksManager
from autowsgr.infra import EmulatorConfig, EmulatorError
from autowsgr.types import EmulatorType


if TYPE_CHECKING:
    from pathlib import Path


def _player(exe: Path, pid: int, port: int, name: str = 'Pie64_2') -> MagicMock:
    proc = MagicMock(pid=pid, info={'name': exe.name})
    proc.exe.return_value = str(exe)
    proc.create_time.return_value = 100.0 + pid
    proc.cmdline.return_value = [str(exe), '--instance', name, '--cmd', 'launchApp']
    proc.net_connections.return_value = [
        SimpleNamespace(status=psutil.CONN_LISTEN, laddr=SimpleNamespace(ip='127.0.0.1', port=port))
    ]
    return proc


@pytest.fixture
def players(monkeypatch: pytest.MonkeyPatch) -> dict[int, MagicMock]:
    procs: dict[int, MagicMock] = {}
    monkeypatch.setattr(psutil, 'process_iter', lambda _: list(procs.values()))
    monkeypatch.setattr(psutil, 'Process', lambda pid: procs[pid])
    return procs


@pytest.fixture
def popen(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    start = MagicMock()
    monkeypatch.setattr(subprocess, 'Popen', start)
    return start


@pytest.mark.parametrize('platform', ['darwin', 'win32'])
def test_bluestacks_restarts_only_original_player_without_app_arguments(
    players: dict[int, MagicMock], tmp_path: Path, popen: MagicMock, platform: str
) -> None:
    path = tmp_path / ('BlueStacks.app' if platform == 'darwin' else 'HD-Player.exe')
    exe = path / 'Contents' / 'MacOS' / 'BlueStacks' if platform == 'darwin' else path
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.touch()
    config = EmulatorConfig(type=EmulatorType.bluestacks, path=str(path), serial='127.0.0.1:5565')
    manager = BlueStacksManager(config, platform)
    players[11] = other = _player(exe, 11, 5555, 'Pie64')
    players[12] = player = _player(exe, 12, 5565)
    player.wait.side_effect = lambda **_: players.pop(12)
    target = manager.running_instance()
    assert target == RunningInstance('Pie64_2', 12, 112.0)
    manager.request_restart(target, lambda: False)
    other.terminate.assert_not_called()
    player.terminate.assert_called_once_with()
    player.wait.assert_called_once_with(timeout=15)
    popen.assert_called_once_with([str(exe), '--instance', 'Pie64_2'])


@pytest.mark.parametrize(
    'reason',
    [
        'missing',
        'duplicate',
        'option',
        'port',
        'connection',
        'remote',
        'permission',
        'other_executable',
        'ambiguous',
        'same_name',
        'reused_pid',
        'cancelled',
    ],
)
def test_bluestacks_unconfirmed_target_is_never_terminated(
    players: dict[int, MagicMock], tmp_path: Path, popen: MagicMock, reason: str
) -> None:
    exe = tmp_path / 'HD-Player.exe'
    exe.touch()
    config = EmulatorConfig(type=EmulatorType.bluestacks, path=str(exe), serial='127.0.0.1:5555')
    manager = BlueStacksManager(config, 'win32')
    players[12] = proc = _player(exe, 12, 5555)
    instance = manager.running_instance()
    conn = proc.net_connections.return_value[0]
    if reason == 'missing':
        proc.cmdline.return_value = [str(exe)]
    elif reason == 'duplicate':
        proc.cmdline.return_value.extend(['--instance', 'Pie64'])
    elif reason == 'option':
        proc.cmdline.return_value[2] = '--all'
    elif reason == 'port':
        conn.laddr.port = 5565
    elif reason == 'connection':
        conn.status = psutil.CONN_ESTABLISHED
    elif reason == 'remote':
        conn.laddr.ip = '10.0.0.2'
    elif reason == 'permission':
        proc.net_connections.side_effect = psutil.AccessDenied(12)
    elif reason == 'other_executable':
        proc.exe.return_value = str(tmp_path / 'other' / 'HD-Player.exe')
    elif reason == 'ambiguous':
        players[13] = _player(exe, 13, 5555, 'Pie64')
    elif reason == 'same_name':
        players[13] = _player(exe, 13, 5565)
    elif reason == 'reused_pid':
        proc.create_time.return_value += 1
    with pytest.raises(EmulatorError):
        manager.request_restart(instance, lambda: reason == 'cancelled')
    for process in players.values():
        process.terminate.assert_not_called()
    popen.assert_not_called()


@pytest.mark.parametrize('reason', ['timeout', 'reoccupied', 'cancelled'])
def test_bluestacks_no_duplicate_launch(
    players: dict[int, MagicMock], tmp_path: Path, popen: MagicMock, reason: str
) -> None:
    exe = tmp_path / 'HD-Player.exe'
    exe.touch()
    config = EmulatorConfig(type=EmulatorType.bluestacks, path=str(exe), serial='127.0.0.1:5555')
    manager = BlueStacksManager(config, 'win32')
    players[12] = proc = _player(exe, 12, 5555)
    if reason == 'timeout':
        proc.wait.side_effect = psutil.TimeoutExpired(15)
    elif reason == 'cancelled':
        proc.wait.side_effect = lambda **_: players.pop(12)
    with pytest.raises(EmulatorError):
        manager.request_restart(manager.running_instance(), lambda: proc.wait.called)
    proc.terminate.assert_called_once_with()
    proc.kill.assert_not_called()
    popen.assert_not_called()


@pytest.mark.parametrize('exe', ['qemu-system-aarch64-headless', 'qemu-system-x86_64.exe'])
def test_avd_uses_only_the_verified_console(
    players: dict[int, MagicMock], tmp_path: Path, exe: str
) -> None:
    config = EmulatorConfig(type=EmulatorType.others, serial='emulator-5578', auto_restart=True)
    run = MagicMock(side_effect=['Pixel_9_WS\r\nOK', 'Pixel_9_WS\nOK', 'OK'])
    manager = AvdManager(config, run)
    players[7] = _player(tmp_path / exe, 7, 5554)
    players[8] = _player(tmp_path / exe, 8, 5578)
    instance = manager.running_instance()
    assert instance == RunningInstance('Pixel_9_WS', 8, 108.0)
    manager.request_restart(instance, lambda: False)
    check = call('-s', 'emulator-5578', 'emu', 'avd', 'name')
    assert run.call_args_list == [check, check, call('-s', 'emulator-5578', 'emu', 'restart')]
    players[8].terminate.assert_not_called()


@pytest.mark.parametrize(
    'reason',
    ['owner', 'no_listener', 'changed', 'malformed', 'unavailable', 'cancelled', 'rejected'],
)
def test_avd_does_not_fall_back_to_any_other_device(
    players: dict[int, MagicMock], tmp_path: Path, reason: str
) -> None:
    config = EmulatorConfig(type=EmulatorType.others, serial='emulator-5554', auto_restart=True)
    run = MagicMock(return_value='Pixel\nOK')
    manager = AvdManager(config, run)
    players[7] = proc = _player(tmp_path / 'qemu-system-aarch64', 7, 5554)
    instance = manager.running_instance()
    run.reset_mock()
    if reason == 'owner':
        proc.info['name'] = 'dnplayer.exe'
    elif reason == 'no_listener':
        proc.net_connections.return_value = []
    elif reason == 'changed':
        proc.create_time.return_value += 1
    elif reason == 'malformed':
        run.return_value = 'KO: authentication required'
    elif reason == 'unavailable':
        run.return_value = 'Other\nOK'
    elif reason == 'rejected':
        run.side_effect = ['Pixel\nOK', 'KO: unknown command']
    with pytest.raises(EmulatorError):
        manager.request_restart(instance, lambda: reason == 'cancelled')
    assert run.call_count == (
        0 if reason in ('owner', 'no_listener') else 2 if reason == 'rejected' else 1
    )
    if reason != 'rejected':
        assert all(args.args[-1] == 'name' for args in run.call_args_list)
    proc.terminate.assert_not_called()
