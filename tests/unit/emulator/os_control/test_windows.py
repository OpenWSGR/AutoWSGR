"""模拟器进程管理与状态检测（windows）。"""

from __future__ import annotations

import json
import re
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.emulator import WindowsEmulatorManager
from autowsgr.emulator.os_control.base import RunningInstance
from autowsgr.infra import EmulatorConfig, EmulatorError, EmulatorNotFoundError
from autowsgr.types import EmulatorType


if TYPE_CHECKING:
    from pathlib import Path


def _mumu_info(index: int, port: int) -> dict[str, object]:
    return {
        'index': str(index),
        'adb_host_ip': '127.0.0.1',
        'adb_port': port,
        'headless_pid': 700 + index,
        'is_process_started': True,
        'error_code': 0,
    }


class TestWindowsEmulatorManager:
    """Windows 模拟器管理器测试。"""

    def test_yunshouji_always_running(self):
        config = EmulatorConfig(type=EmulatorType.yunshouji)
        mgr = WindowsEmulatorManager(config)
        assert mgr.is_running() is True

    def test_yunshouji_start_noop(self):
        config = EmulatorConfig(type=EmulatorType.yunshouji)
        mgr = WindowsEmulatorManager(config)
        with patch('autowsgr.emulator.os_control.windows.subprocess') as processes:
            mgr.start()
        assert not processes.method_calls

    def test_yunshouji_stop_noop(self):
        config = EmulatorConfig(type=EmulatorType.yunshouji)
        mgr = WindowsEmulatorManager(config)
        with patch('autowsgr.emulator.os_control.windows.subprocess') as processes:
            mgr.stop()
        assert not processes.method_calls

    def test_leidian_is_running_true(self):
        config = EmulatorConfig(
            type=EmulatorType.leidian,
            path=r'C:\LDPlayer\dnplayer.exe',
            serial='emulator-5554',
        )
        mgr = WindowsEmulatorManager(config)
        with patch.object(mgr, '_ldconsole', return_value='running'):
            assert mgr.is_running() is True

    def test_leidian_is_running_false(self):
        config = EmulatorConfig(
            type=EmulatorType.leidian,
            path=r'C:\LDPlayer\dnplayer.exe',
            serial='emulator-5554',
        )
        mgr = WindowsEmulatorManager(config)
        with patch.object(mgr, '_ldconsole', return_value='stopped'):
            assert mgr.is_running() is False

    def test_mumu_is_running_true(self):
        config = EmulatorConfig(
            type=EmulatorType.mumu,
            path=r'C:\MuMu\MuMuPlayer.exe',
            serial='127.0.0.1:16384',
        )
        mgr = WindowsEmulatorManager(config)
        json_resp = '{"is_android_started": true}'
        with patch.object(mgr, '_mumuconsole', return_value=json_resp):
            assert mgr.is_running() is True

    def test_mumu_is_running_false(self):
        config = EmulatorConfig(
            type=EmulatorType.mumu,
            path=r'C:\MuMu\MuMuPlayer.exe',
            serial='127.0.0.1:16384',
        )
        mgr = WindowsEmulatorManager(config)
        json_resp = '{"is_android_started": false}'
        with patch.object(mgr, '_mumuconsole', return_value=json_resp):
            assert mgr.is_running() is False

    def test_mumu_is_running_bad_json(self):
        config = EmulatorConfig(type=EmulatorType.mumu, path=r'C:\MuMu\x.exe')
        mgr = WindowsEmulatorManager(config)
        with patch.object(mgr, '_mumuconsole', return_value='not json'):
            assert mgr.is_running() is False

    def test_others_tasklist_check_running(self):
        config = EmulatorConfig(
            type=EmulatorType.bluestacks,
            process_name='HD-Player.exe',
        )
        mgr = WindowsEmulatorManager(config)
        fake_output = '映像名称  PID  会话名  会话#  内存使用\nHD-Player.exe  1234  Console  1  100,000 K'.encode(
            'gbk'
        )
        with patch(
            'autowsgr.emulator.os_control.windows.subprocess.check_output', return_value=fake_output
        ):
            assert mgr.is_running() is True

    def test_others_tasklist_check_not_running(self):
        config = EmulatorConfig(
            type=EmulatorType.bluestacks,
            process_name='HD-Player.exe',
        )
        mgr = WindowsEmulatorManager(config)
        fake_output = '信息: 没有运行的任务匹配'.encode('gbk')
        with patch('subprocess.check_output', return_value=fake_output):
            assert mgr.is_running() is False

    def test_start_no_path_raises(self):
        config = EmulatorConfig(type=EmulatorType.leidian, path=None)
        mgr = WindowsEmulatorManager(config)
        with pytest.raises(EmulatorNotFoundError, match='路径'):
            mgr.start()

    def test_stop_no_process_name_raises(self):
        config = EmulatorConfig(type=EmulatorType.bluestacks, process_name=None)
        mgr = WindowsEmulatorManager(config)
        with pytest.raises(EmulatorError, match='进程名'):
            mgr.stop()


class TestStart:
    """start tests."""

    def test_leidian_calls_ldconsole_launch(self) -> None:
        """Leidian start calls _ldconsole('launch')."""
        config = EmulatorConfig(
            type=EmulatorType.leidian,
            path='/emu/leidian.exe',
        )
        manager = WindowsEmulatorManager(config)
        with (
            patch.object(manager, 'wait_until_online'),
            patch.object(manager, '_ldconsole') as console,
        ):
            manager.start()
        console.assert_called_once_with('launch')

    def test_mumu_calls_mumuconsole_launch(self) -> None:
        """MuMu start calls _mumuconsole('launch')."""
        config = EmulatorConfig(
            type=EmulatorType.mumu,
            path='/emu/mumu.exe',
        )
        manager = WindowsEmulatorManager(config)
        with (
            patch.object(manager, 'wait_until_online'),
            patch.object(manager, '_mumuconsole') as console,
        ):
            manager.start()
        console.assert_called_once_with('launch')

    def test_default_calls_popen_with_path(self) -> None:
        """Default start calls subprocess.Popen with the executable path."""
        config = EmulatorConfig(
            type=EmulatorType.bluestacks,
            path='/emu/bs.exe',
        )
        manager = WindowsEmulatorManager(config)
        with (
            patch.object(manager, 'wait_until_online'),
            patch('autowsgr.emulator.os_control.windows.subprocess.Popen') as mock_popen,
        ):
            manager.start()
            mock_popen.assert_called_once_with(['/emu/bs.exe'])


class TestStop:
    """stop tests."""

    def test_leidian_calls_ldconsole_quit(self) -> None:
        """Leidian stop calls _ldconsole('quit')."""
        config = EmulatorConfig(
            type=EmulatorType.leidian,
            path='/emu/leidian.exe',
        )
        manager = WindowsEmulatorManager(config)
        with patch.object(manager, '_ldconsole') as console:
            manager.stop()
        console.assert_called_once_with('quit')

    def test_mumu_calls_mumuconsole_shutdown(self) -> None:
        """MuMu stop calls _mumuconsole('shutdown')."""
        config = EmulatorConfig(
            type=EmulatorType.mumu,
            path='/emu/mumu.exe',
        )
        manager = WindowsEmulatorManager(config)
        with patch.object(manager, '_mumuconsole') as console:
            manager.stop()
        console.assert_called_once_with('shutdown')

    def test_default_calls_taskkill(self) -> None:
        """Default stop calls taskkill with the process name."""
        config = EmulatorConfig(
            type=EmulatorType.bluestacks,
            process_name='bs.exe',
        )
        manager = WindowsEmulatorManager(config)
        with patch(
            'autowsgr.emulator.os_control.windows.subprocess.run',
        ) as mock_run:
            manager.stop()
            mock_run.assert_called_once_with(
                ['taskkill', '-f', '-im', 'bs.exe'],
                check=True,
                capture_output=True,
            )


class TestLdConsole:
    """_ldconsole tests."""

    def test_command_built_with_index_from_serial(self) -> None:
        """_ldconsole builds the correct command including index from serial."""
        config = EmulatorConfig(
            type=EmulatorType.leidian,
            path='/emu/leidian.exe',
            serial='emulator-5556',
        )
        manager = WindowsEmulatorManager(config)
        with (
            patch(
                'autowsgr.emulator.os_control.windows.os.path.join',
                return_value='/emu/ldconsole.exe',
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.isfile',
                return_value=True,
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.dirname',
                return_value='/emu',
            ),
            patch(
                'autowsgr.emulator.os_control.windows.subprocess.run',
            ) as mock_run,
        ):
            mock_run.return_value.stdout = b'ok'
            manager._ldconsole('launch')
            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            assert cmd == [
                '/emu/ldconsole.exe',
                'launch',
                '--index',
                '1',
            ]

    def test_missing_console_raises(self) -> None:
        """_ldconsole raises EmulatorNotFoundError when ldconsole.exe is missing."""
        config = EmulatorConfig(
            type=EmulatorType.leidian,
            path='/emu/leidian.exe',
        )
        manager = WindowsEmulatorManager(config)
        with (
            patch(
                'autowsgr.emulator.os_control.windows.os.path.join',
                return_value='/emu/ldconsole.exe',
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.isfile',
                return_value=False,
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.dirname',
                return_value='/emu',
            ),
            pytest.raises(EmulatorNotFoundError, match=re.escape('找不到 ldconsole.exe')),
        ):
            manager._ldconsole('launch')


class TestMumuConsole:
    """_mumuconsole tests."""

    def test_command_built_with_index_from_serial(self) -> None:
        """_mumuconsole builds the correct command including index from serial."""
        config = EmulatorConfig(
            type=EmulatorType.mumu,
            path='/emu/mumu.exe',
            serial='127.0.0.1:16416',
        )
        manager = WindowsEmulatorManager(config)
        with (
            patch(
                'autowsgr.emulator.os_control.windows.os.path.join',
                return_value='/emu/MuMuManager.exe',
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.isfile',
                return_value=True,
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.dirname',
                return_value='/emu',
            ),
            patch(
                'autowsgr.emulator.os_control.windows.subprocess.run',
            ) as mock_run,
        ):
            mock_run.return_value.stdout = b'ok'
            manager._mumuconsole('launch')
            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            assert cmd == [
                '/emu/MuMuManager.exe',
                'control',
                '-v',
                '1',
                'launch',
            ]

    def test_missing_console_raises(self) -> None:
        """_mumuconsole raises EmulatorNotFoundError when MuMuManager.exe is missing."""
        config = EmulatorConfig(
            type=EmulatorType.mumu,
            path='/emu/mumu.exe',
        )
        manager = WindowsEmulatorManager(config)
        with (
            patch(
                'autowsgr.emulator.os_control.windows.os.path.join',
                return_value='/emu/MuMuManager.exe',
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.isfile',
                return_value=False,
            ),
            patch(
                'autowsgr.emulator.os_control.windows.os.path.dirname',
                return_value='/emu',
            ),
            pytest.raises(EmulatorNotFoundError, match=re.escape('找不到 MuMuManager.exe')),
        ):
            manager._mumuconsole('launch')


class TestTasklistCheck:
    """_tasklist_check tests."""

    def test_process_found(self) -> None:
        """_tasklist_check returns True when tasklist output contains PID."""
        config = EmulatorConfig(process_name='emu.exe')
        manager = WindowsEmulatorManager(config)
        with patch(
            'autowsgr.emulator.os_control.windows.subprocess.check_output',
            return_value=b'ImageName  PID  SessionName\nemu.exe  1234  Console',
        ) as mock_co:
            assert manager._tasklist_check() is True
            mock_co.assert_called_once_with(
                ['tasklist', '/fi', 'ImageName eq emu.exe'],
            )

    def test_no_process(self) -> None:
        """_tasklist_check returns False when tasklist output has no PID."""
        config = EmulatorConfig(process_name='emu.exe')
        manager = WindowsEmulatorManager(config)
        with patch(
            'autowsgr.emulator.os_control.windows.subprocess.check_output',
            return_value=b'INFO: No tasks are running',
        ) as mock_co:
            assert manager._tasklist_check() is False
            mock_co.assert_called_once_with(
                ['tasklist', '/fi', 'ImageName eq emu.exe'],
            )


class TestRunCmd:
    """_run_cmd tests."""

    def test_returns_stdout_else_stderr(self) -> None:
        """_run_cmd returns stdout; falls back to stderr when stdout is empty."""
        with patch(
            'autowsgr.emulator.os_control.windows.subprocess.run',
        ) as mock_run:
            mock_proc = MagicMock()
            mock_proc.stdout, mock_proc.stderr = b'stdout content', b'stderr content'
            mock_run.return_value = mock_proc

            result = WindowsEmulatorManager._run_cmd(['echo', 'hello'])
            assert result == 'stdout content'
            mock_run.assert_called_once_with(
                ['echo', 'hello'],
                capture_output=True,
                check=True,
                timeout=15,
            )

            mock_run.reset_mock()
            mock_proc.stdout, mock_proc.stderr = b'', b'stderr only'
            result = WindowsEmulatorManager._run_cmd(['echo', 'hello'])
            assert result == 'stderr only'


def test_leidian_running_and_not_running() -> None:
    """Leidian is_running returns True when ldconsole says running, else False."""
    config = EmulatorConfig(
        type=EmulatorType.leidian,
        path='/emu/leidian.exe',
        serial='emulator-5554',
    )
    manager = WindowsEmulatorManager(config)
    with (
        patch(
            'autowsgr.emulator.os_control.windows.os.path.join',
            return_value='/emu/ldconsole.exe',
        ),
        patch(
            'autowsgr.emulator.os_control.windows.os.path.isfile',
            return_value=True,
        ),
        patch(
            'autowsgr.emulator.os_control.windows.os.path.dirname',
            return_value='/emu',
        ),
        patch(
            'autowsgr.emulator.os_control.windows.subprocess.run',
        ) as mock_run,
    ):
        mock_run.return_value.stdout = b'running\n'
        assert manager.is_running() is True

        mock_run.return_value.stdout = b'stopped\n'
        assert manager.is_running() is False


def test_mumu_started_and_parse_fail() -> None:
    """MuMu is_running returns True when JSON says started; False on parse failure."""
    config = EmulatorConfig(
        type=EmulatorType.mumu,
        path='/emu/mumu.exe',
        serial='127.0.0.1:16384',
    )
    manager = WindowsEmulatorManager(config)
    with (
        patch(
            'autowsgr.emulator.os_control.windows.os.path.join',
            return_value='/emu/MuMuManager.exe',
        ),
        patch(
            'autowsgr.emulator.os_control.windows.os.path.isfile',
            return_value=True,
        ),
        patch(
            'autowsgr.emulator.os_control.windows.os.path.dirname',
            return_value='/emu',
        ),
        patch(
            'autowsgr.emulator.os_control.windows.subprocess.run',
        ) as mock_run,
    ):
        mock_run.return_value.stdout = b'{"is_android_started": true}'
        assert manager.is_running() is True

        mock_run.return_value.stdout = b'bad json'
        assert manager.is_running() is False


class TestInstanceRestart:
    """对照厂商 CLI 输出，确认只重启已绑定的实例。"""

    @pytest.mark.parametrize(
        'path', [r'\\example.invalid\install\player.exe', '//example.invalid/install/player.exe']
    )
    def test_remote_tools_are_rejected_before_lookup(self, path: str) -> None:
        manager = WindowsEmulatorManager(
            EmulatorConfig(
                type=EmulatorType.leidian, path=path, serial='emulator-5554', auto_restart=True
            )
        )
        with (
            patch('os.path.isfile') as is_file,
            patch.object(manager, '_run_cmd') as run,
            pytest.raises(EmulatorError),
        ):
            manager.running_instance()
        is_file.assert_not_called()
        run.assert_not_called()

    def test_redirected_tool_is_not_executed(self, tmp_path: Path) -> None:
        tool = tmp_path / 'other.exe'
        tool.touch()
        try:
            (tmp_path / 'ldconsole.exe').symlink_to(tool)
        except OSError:
            pytest.skip('当前用户不能创建符号链接')
        manager = WindowsEmulatorManager(
            EmulatorConfig(
                type=EmulatorType.leidian,
                path=str(tmp_path / 'dnplayer.exe'),
                serial='emulator-5554',
                auto_restart=True,
            )
        )
        with (
            patch.object(manager, '_run_cmd') as run,
            pytest.raises(EmulatorError, match='其他位置'),
        ):
            manager.running_instance()
        run.assert_not_called()

    @pytest.mark.parametrize('serial', ['emulator-5556', '127.0.0.1:5557'])
    @pytest.mark.parametrize('extra', ['', ',1280,720,240'])
    def test_ldplayer_instance(self, tmp_path: Path, serial: str, extra: str) -> None:
        console = tmp_path / 'ldconsole.exe'
        console.touch()
        manager = WindowsEmulatorManager(
            EmulatorConfig(
                type=EmulatorType.leidian, path=str(tmp_path / 'dnplayer.exe'), serial=serial
            )
        )
        rows = f'0,雷电,1,2,1,300,301{extra}\n1,雷电1,3,4,1,400,401{extra}'
        with (
            patch.object(manager, '_run_cmd', return_value=rows) as run,
            patch('psutil.Process') as process,
        ):
            proc = process.return_value
            proc.create_time.return_value = 100.0
            conn = MagicMock(status='LISTEN')
            conn.laddr.ip = '127.0.0.1'
            conn.laddr.port = 5557
            proc.net_connections.return_value = [conn]
            instance = manager.running_instance()
            assert instance == RunningInstance(1, 401, 100.0)
            process.assert_called_once_with(401)
            manager.request_restart(instance, lambda: False)
        query = call([str(console), 'list2'])
        assert run.call_args_list == [query, query, call([str(console), 'reboot', '--index', '1'])]

    @pytest.mark.parametrize(
        'serial', [None, 'emulator-5555', '127.0.0.1:5554', '192.168.1.1:5555', 'usb']
    )
    def test_invalid_ldplayer_serial(self, tmp_path: Path, serial: str | None) -> None:
        manager = WindowsEmulatorManager(
            EmulatorConfig(
                type=EmulatorType.leidian, path=str(tmp_path / 'dnplayer.exe'), serial=serial
            )
        )
        with patch.object(manager, '_run_cmd') as run, pytest.raises(EmulatorError):
            manager.running_instance()
        run.assert_not_called()

    @pytest.mark.parametrize('tool', ['MuMuManager.exe', 'mumu-cli.exe'])
    def test_mumu_matches_actual_port(self, tmp_path: Path, tool: str) -> None:
        console = tmp_path / tool
        console.touch()
        manager = WindowsEmulatorManager(
            EmulatorConfig(
                type=EmulatorType.mumu,
                path=str(tmp_path / 'MuMuPlayer.exe'),
                serial='127.0.0.1:16416',
            )
        )
        rows = json.dumps({'1': _mumu_info(1, 16384), '7': _mumu_info(7, 16416)})
        with patch.object(manager, '_run_cmd', return_value=rows) as run:
            instance = manager.running_instance()
            assert instance == RunningInstance(7, 707)
            manager.request_restart(instance, lambda: False)
        query = call([str(console), 'info', '-v', 'all'])
        assert run.call_args_list == [
            query,
            query,
            call([str(console), 'control', '-v', '7', 'restart']),
        ]

    @pytest.mark.parametrize(
        'rows',
        [
            'invalid',
            '[]',
            json.dumps(_mumu_info(1, 16416)),
            json.dumps({**_mumu_info(1, 16384), 'is_process_started': False}),
            json.dumps({**_mumu_info(1, 16384), 'error_code': 1}),
            json.dumps({**_mumu_info(1, 16384), 'adb_host_ip': '192.168.1.1'}),
            json.dumps({'1': _mumu_info(1, 16384), '2': _mumu_info(2, 16384)}),
        ],
    )
    def test_mumu_unknown_or_ambiguous_target(self, tmp_path: Path, rows: str) -> None:
        console = tmp_path / 'MuMuManager.exe'
        console.touch()
        manager = WindowsEmulatorManager(
            EmulatorConfig(type=EmulatorType.mumu, path=str(console), serial='127.0.0.1:16384')
        )
        with (
            patch.object(manager, '_run_cmd', return_value=rows) as run,
            pytest.raises(EmulatorError),
        ):
            manager.request_restart(RunningInstance(1, 701), lambda: False)
        run.assert_called_once_with([str(console), 'info', '-v', 'all'])

    @pytest.mark.parametrize(
        ('rows', 'cancelled'),
        [
            ('0,LD,1,2,1,3,42', False),
            ('1,LD,1,2,1,3,43', False),
            ('1,LD,1,2,0,3,42', False),
            ('1,LD,1,2,1,3,42\n1,LD,1,2,1,3,42', False),
            ('1,LD,1,2,1,3,42', True),
            ('1,LD,1,2,1,3,42', False),
        ],
    )
    def test_ldplayer_rechecks_identity_and_cancel(
        self, tmp_path: Path, rows: str, cancelled: bool
    ) -> None:
        console = tmp_path / 'ldconsole.exe'
        console.touch()
        manager = WindowsEmulatorManager(
            EmulatorConfig(type=EmulatorType.leidian, path=str(console), serial='emulator-5556')
        )
        with (
            patch.object(manager, '_run_cmd', return_value=rows) as run,
            patch('psutil.Process') as process,
            pytest.raises(EmulatorError),
        ):
            proc = process.return_value
            proc.create_time.return_value = 100.0
            conn = MagicMock(status='LISTEN')
            conn.laddr.ip = '127.0.0.1'
            conn.laddr.port = 5555 if rows == '1,LD,1,2,1,3,42' and not cancelled else 5557
            proc.net_connections.return_value = [conn]
            manager.request_restart(RunningInstance(1, 42, 100.0), lambda: cancelled)
        run.assert_called_once_with([str(console), 'list2'])

    @pytest.mark.parametrize(
        'error', [subprocess.TimeoutExpired('tool', 15), subprocess.CalledProcessError(1, 'tool')]
    )
    def test_vendor_command_errors(self, error: Exception) -> None:
        with (
            patch('subprocess.run', side_effect=error),
            pytest.raises(EmulatorError, match='管理命令失败'),
        ):
            WindowsEmulatorManager._run_cmd(['tool'])
