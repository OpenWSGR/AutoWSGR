"""模拟器进程管理与状态检测（windows）。"""

from __future__ import annotations

import re
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from autowsgr.emulator import WindowsEmulatorManager
from autowsgr.infra import EmulatorConfig, EmulatorError, EmulatorNotFoundError
from autowsgr.types import EmulatorType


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
                'autowsgr.emulator.os_control.windows.subprocess.Popen',
            ) as mock_popen,
        ):
            mock_popen.return_value.communicate.return_value = (b'ok', b'')
            manager._ldconsole('launch')
            mock_popen.assert_called_once()
            cmd = mock_popen.call_args[0][0]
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
                'autowsgr.emulator.os_control.windows.subprocess.Popen',
            ) as mock_popen,
        ):
            mock_popen.return_value.communicate.return_value = (b'ok', b'')
            manager._mumuconsole('launch')
            mock_popen.assert_called_once()
            cmd = mock_popen.call_args[0][0]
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
            'autowsgr.emulator.os_control.windows.subprocess.Popen',
        ) as mock_popen:
            mock_proc = MagicMock()
            mock_proc.communicate.return_value = (b'stdout content', b'stderr content')
            mock_popen.return_value = mock_proc

            result = WindowsEmulatorManager._run_cmd(['echo', 'hello'])
            assert result == 'stdout content'
            mock_popen.assert_called_once_with(
                ['echo', 'hello'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            mock_popen.reset_mock()
            mock_proc.communicate.return_value = (b'', b'stderr only')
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
            'autowsgr.emulator.os_control.windows.subprocess.Popen',
        ) as mock_popen,
    ):
        mock_popen.return_value.communicate.return_value = (b'running\n', b'')
        assert manager.is_running() is True

        mock_popen.return_value.communicate.return_value = (b'stopped\n', b'')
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
            'autowsgr.emulator.os_control.windows.subprocess.Popen',
        ) as mock_popen,
    ):
        mock_popen.return_value.communicate.return_value = (
            b'{"is_android_started": true}',
            b'',
        )
        assert manager.is_running() is True

        mock_popen.return_value.communicate.return_value = (b'bad json', b'')
        assert manager.is_running() is False
