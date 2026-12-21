"""在本地模拟厂商 CLI、ADB 和 scrcpy，禁止实际启动、停止设备。"""

from __future__ import annotations

import asyncio
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest
from pydantic import ValidationError

from autowsgr.emulator import ScrcpyController
from autowsgr.emulator import restart as recovery
from autowsgr.emulator.os_control.base import RunningInstance
from autowsgr.infra import (
    EmulatorConfig,
    EmulatorConnectionError,
    EmulatorRestartedError,
    UserConfig,
)
from autowsgr.scheduler.launcher import Launcher
from autowsgr.types import EmulatorType


_BEFORE = '11111111-1111-4111-8111-111111111111\n1'
_AFTER = '22222222-2222-4222-8222-222222222222\n1'
_OFFLINE = subprocess.CalledProcessError(1, ['adb'], stderr=b'error: device offline')


@pytest.mark.parametrize(
    'fields',
    [
        {'type': '雷电'},
        {'serial': 'emulator-5554'},
        {'type': '其他', 'serial': 'emulator-5555'},
        {'type': '其他', 'serial': 'emulator-5684'},
        {'type': '其他', 'serial': '127.0.0.1:5555'},
        {'type': '其他', 'serial': 'physical-device'},
        {'type': '云手机', 'serial': '127.0.0.1:5555'},
        {'type': '蓝叠', 'serial': 'emulator-5554'},
        {'type': '蓝叠', 'serial': '127.0.0.1:0'},
        {'type': 'MuMu', 'serial': '127.0.0.1:65536'},
        {'type': 'MuMu', 'serial': '192.168.1.3:16384'},
    ],
)
def test_restart_requires_explicit_target(fields: dict[str, str]) -> None:
    assert not EmulatorConfig.model_validate(fields).auto_restart
    with pytest.raises(ValidationError, match='自动重启'):
        EmulatorConfig.model_validate({**fields, 'auto_restart': True})


class _Session:
    """保留真正的控制器与重启策略，只替换设备和时间边界。"""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import adbutils

        self.adb = MagicMock(host='127.0.0.1', port=5037)
        self.adb.device.return_value.window_size.return_value = (4, 3)
        monkeypatch.setattr(adbutils, 'adb', self.adb)
        monkeypatch.setattr(adbutils, 'adb_path', lambda: 'adb')
        monkeypatch.setattr(recovery, 'sys', SimpleNamespace(platform='win32'))
        self.time = MagicMock()
        self.time.monotonic.return_value = time.monotonic() - 20
        monkeypatch.setattr(recovery, 'time', self.time)
        self.manager = MagicMock()
        self.manager.running_instance.return_value = RunningInstance(1, 42)
        monkeypatch.setattr(recovery, 'WindowsEmulatorManager', lambda _: self.manager)
        self.adb_cmd = MagicMock(return_value=_BEFORE)
        monkeypatch.setattr(recovery.EmulatorRestart, '_run_adb', self.adb_cmd)
        self.config = EmulatorConfig(
            type=EmulatorType.leidian, serial='emulator-5556', auto_restart=True, max_fps=15
        )
        self.ctrl = ScrcpyController(config=self.config, max_fps=self.config.max_fps)
        self.sockets: list[MagicMock] = []
        self.channels = MagicMock(side_effect=self._publish)
        monkeypatch.setattr(self.ctrl, '_open_video_channel', self.channels)

    def _publish(self, display_id: int | None = None) -> None:
        self.ctrl._display_id = (
            self.ctrl._resolve_display_id() if display_id is None else display_id
        )
        socket = MagicMock()
        self.sockets.append(socket)
        self.ctrl._control_socket = socket
        self.ctrl._alive = True
        frame = np.full((3, 4, 3), len(self.sockets), dtype=np.uint8)
        self.ctrl._publish_frame(frame, self.ctrl._stream_id)

    def connect(self) -> None:
        self.ctrl.connect()
        self.adb_cmd.reset_mock()

    def lose_device(self, *boot_states: str | Exception) -> None:
        self.ctrl._alive = False
        self.adb_cmd.side_effect = [
            _OFFLINE,
            _OFFLINE,
            _OFFLINE,
            'List of devices attached',
            *boot_states,
        ]


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> _Session:
    return _Session(monkeypatch)


def test_disabled_and_startup_failures_never_restart(session: _Session) -> None:
    ctrl = session.ctrl
    ctrl._config = EmulatorConfig(type=EmulatorType.leidian, serial='emulator-5556')
    session.connect()
    ctrl._alive = False
    ctrl.screenshot()
    assert session.channels.call_count == 2
    session.adb_cmd.assert_not_called()
    ctrl.disconnect()
    ctrl._config = session.config
    session.channels.side_effect = EmulatorConnectionError('无首帧')
    with pytest.raises(EmulatorConnectionError, match='无首帧'):
        ctrl.connect()
    session.manager.request_restart.assert_not_called()


@pytest.mark.parametrize('case', ['remote', 'platform', 'serial', 'permission', 'booting'])
def test_cannot_arm_unverified_target(session: _Session, case: str) -> None:
    if case == 'remote':
        session.adb.host = 'remote'
    elif case == 'platform':
        recovery.sys.platform = 'linux'
    elif case == 'serial':
        session.ctrl._serial = 'emulator-5558'
    elif case == 'permission':
        session.adb_cmd.return_value = 'permission denied'
    else:
        session.adb_cmd.return_value = _BEFORE[:-1] + '0'
    with pytest.raises(EmulatorConnectionError, match='目标核验失败'):
        session.ctrl.connect()
    session.manager.request_restart.assert_not_called()
    assert session.ctrl._device is None
    assert session.ctrl._last_frame is None


@pytest.mark.parametrize('delays', [0, 2])
def test_scrcpy_only_failure_reconnects_without_reboot(session: _Session, delays: int) -> None:
    session.connect()
    first = session.ctrl.capture_frame()
    session.ctrl._alive = False
    session.adb_cmd.side_effect = [_OFFLINE] * delays + [_BEFORE]
    fresh = session.ctrl.capture_frame()
    assert fresh.is_newer_than(first, allow_static=False)
    session.manager.request_restart.assert_not_called()
    assert session.channels.call_count == 2


def test_static_screen_with_healthy_adb_throttles_probes(session: _Session) -> None:
    session.connect()
    first = session.ctrl.capture_frame()
    with patch('autowsgr.emulator.controller.scrcpy.time') as clock:
        clock.monotonic.return_value = first.captured_at + 12.0
        session.time.monotonic.return_value = clock.monotonic.return_value
        for _ in range(5):
            assert session.ctrl.capture_frame().sequence == first.sequence
    session.adb_cmd.assert_called_once()
    session.manager.request_restart.assert_not_called()
    session.channels.assert_called_once()


@pytest.mark.parametrize('fault', ['eof', 'stale', 'write', 'wait'])
def test_reboot_aborts_original_call_and_restores_device_only(
    session: _Session, fault: str
) -> None:
    ctrl = session.ctrl
    session.connect()
    original = ctrl.capture_frame()
    session.lose_device(_BEFORE, _AFTER[:-1] + '0', _AFTER)
    if fault == 'write':
        ctrl._alive = True
        session.sockets[0].sendall.side_effect = BrokenPipeError
    elif fault == 'stale':
        ctrl._alive = True
        assert ctrl._last_frame_captured_at is not None
        ctrl._last_frame_captured_at -= 20
    with pytest.raises(EmulatorRestartedError, match='中断'):
        if fault == 'write':
            ctrl.click(0.5, 0.5)
        elif fault == 'wait':
            ctrl.wait_for_new_frame(original, timeout=1)
        else:
            ctrl.screenshot()
    session.manager.request_restart.assert_called_once()
    assert session.channels.call_count == 2
    assert session.adb_cmd.call_count == 7
    assert session.adb.device.call_count == 2
    session.adb.device.assert_called_with(serial='emulator-5556')
    session.adb.device.return_value.app_start.assert_not_called()
    session.adb.device.return_value.app_stop.assert_not_called()
    session.sockets[1].sendall.assert_not_called()
    fresh = ctrl.capture_frame()
    assert fresh.is_newer_than(original, allow_static=False)
    assert np.all(fresh.image == 2)
    with patch('autowsgr.emulator.controller.scrcpy.time.sleep'):
        ctrl._start_server()
    command = session.adb.device.return_value.shell.call_args.args[0]
    assert [arg for arg in command if arg.startswith('max_fps=')] == ['max_fps=15']
    session.lose_device()
    with pytest.raises(EmulatorConnectionError, match='已尝试'):
        ctrl.screenshot()
    session.manager.request_restart.assert_called_once()


@pytest.mark.parametrize('reason', ['host', 'unauthorized', 'changed', 'stop', 'host_timeout'])
def test_inconclusive_or_cancelled_probe_never_restarts(session: _Session, reason: str) -> None:
    session.connect()
    session.ctrl._alive = False
    if reason == 'host':
        session.adb_cmd.side_effect = [_OFFLINE] * 3 + ['adb error']
    elif reason == 'unauthorized':
        session.adb_cmd.side_effect = subprocess.CalledProcessError(
            1, ['adb'], stderr=b'unauthorized'
        )
    elif reason == 'changed':
        session.adb_cmd.return_value = _AFTER
    elif reason == 'stop':
        session.ctrl.stop_requested = lambda: True
    else:
        session.adb_cmd.side_effect = subprocess.TimeoutExpired(['adb'], 3)
    with pytest.raises(EmulatorConnectionError):
        session.ctrl.screenshot()
    session.manager.request_restart.assert_not_called()
    session.channels.assert_called_once()


@pytest.mark.parametrize(
    'listing',
    [
        'emulator-5556\tunauthorized',
        'emulator-5556 recovery',
        'emulator-5556\tno permissions',
        'emulator-5556\toffline\nemulator-5556\tdevice',
        'emulator-5556',
    ],
)
def test_abnormal_adb_device_list_blocks_reboot(session: _Session, listing: str) -> None:
    session.connect()
    session.ctrl._alive = False
    session.adb_cmd.side_effect = [_OFFLINE] * 3 + [f'List of devices attached\n{listing}']
    with pytest.raises(EmulatorConnectionError, match='ADB'):
        session.ctrl.screenshot()
    session.manager.request_restart.assert_not_called()


def test_boot_deadline_leaves_no_old_stream_and_does_not_loop(session: _Session) -> None:
    session.connect()
    session.lose_device(_BEFORE)
    session.time.monotonic.side_effect = [100, 101, 221]
    with pytest.raises(EmulatorConnectionError, match='重启超时'):
        session.ctrl.screenshot()
    assert session.ctrl._last_frame is None
    assert session.ctrl._device is None
    assert session.ctrl.resolution == (0, 0)
    with pytest.raises(EmulatorConnectionError, match='重新连接'):
        session.ctrl.screenshot()
    session.manager.request_restart.assert_called_once()
    session.channels.assert_called_once()


def test_recovers_only_after_new_first_frame(session: _Session) -> None:
    session.connect()
    session.lose_device(_AFTER)
    session.channels.side_effect = EmulatorConnectionError('首帧失败')
    with pytest.raises(EmulatorConnectionError, match='首帧失败') as error:
        session.ctrl.screenshot()
    assert not isinstance(error.value, EmulatorRestartedError)
    assert session.ctrl._last_frame is None
    assert session.ctrl._device is None
    session.manager.request_restart.assert_called_once()


def test_tcp_probe_only_reconnects_target(session: _Session) -> None:
    serial = '127.0.0.1:16416'
    session.ctrl._config = EmulatorConfig(type=EmulatorType.mumu, serial=serial, auto_restart=True)
    session.connect()
    session.ctrl._alive = False
    session.adb_cmd.side_effect = [_OFFLINE, 'connected', _BEFORE]
    session.ctrl.screenshot()
    probe = call('-s', serial, 'shell', recovery._BOOT_STATE)
    assert session.adb_cmd.call_args_list == [probe, call('connect', serial), probe]
    session.manager.request_restart.assert_not_called()


@pytest.mark.parametrize(
    ('platform', 'kind', 'serial', 'manager'),
    [
        ('darwin', EmulatorType.mumu, '127.0.0.1:16416', 'restart.MacEmulatorManager'),
        ('darwin', EmulatorType.others, 'emulator-5578', 'os_control.local.AvdManager'),
        ('win32', EmulatorType.others, 'emulator-5554', 'os_control.local.AvdManager'),
        ('darwin', EmulatorType.bluestacks, '127.0.0.1:5555', 'os_control.local.BlueStacksManager'),
        ('win32', EmulatorType.bluestacks, '127.0.0.1:5565', 'os_control.local.BlueStacksManager'),
    ],
)
def test_platform_restart_returns_new_frame_without_replaying_input(
    session: _Session,
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    kind: EmulatorType,
    serial: str,
    manager: str,
) -> None:
    monkeypatch.setattr(recovery.sys, 'platform', platform)
    ctrl = session.ctrl
    ctrl._config = EmulatorConfig(type=kind, serial=serial, auto_restart=True)
    with patch(f'autowsgr.emulator.{manager}', return_value=session.manager) as factory:
        session.connect()
        factory.assert_called_once()
        assert factory.call_args.args[0] is ctrl._config

    ctrl._alive = False
    states = iter([_OFFLINE, _OFFLINE, _OFFLINE, _AFTER])

    def run(*args: str) -> str:
        if args == ('devices',):
            return f'List of devices attached\n{serial}\toffline'
        if args == ('connect', serial) and ':' in serial:
            return 'connected'
        assert args == ('-s', serial, 'shell', recovery._BOOT_STATE)
        result = next(states)
        if isinstance(result, Exception):
            raise result
        return result

    session.adb_cmd.side_effect = run
    with pytest.raises(EmulatorRestartedError):
        ctrl.click(0.5, 0.5)
    session.manager.request_restart.assert_called_once()
    session.adb.device.assert_called_with(serial=serial)
    session.sockets[1].sendall.assert_not_called()
    assert np.all(ctrl.screenshot() == 2)


def test_late_frame_cancels_reboot(session: _Session) -> None:
    session.connect()
    session.lose_device()
    ctrl = session.ctrl
    ctrl._alive = True
    assert ctrl._last_frame_captured_at is not None
    ctrl._last_frame_captured_at -= 20
    frame = np.zeros((3, 4, 3), dtype=np.uint8)
    session.time.sleep.side_effect = lambda _: ctrl._publish_frame(frame, ctrl._stream_id)
    assert ctrl.screenshot() is frame
    session.manager.request_restart.assert_not_called()


def test_stop_signal_follows_active_task_and_cancels_boot_wait(session: _Session) -> None:
    session.connect()
    launcher = Launcher()
    launcher.set_config(UserConfig(emulator=session.config.model_copy(update={'path': 'test'})))
    launcher._ctrl = session.ctrl
    launcher._ocr = MagicMock()
    ctx = launcher.build_context()
    ctx.stop_event = threading.Event()
    session.lose_device()
    session.manager.request_restart.side_effect = lambda *_: ctx.stop_event.set()
    with pytest.raises(EmulatorConnectionError, match='已停止等待'):
        session.ctrl.screenshot()
    session.manager.request_restart.assert_called_once()
    session.channels.assert_called_once()
    assert session.adb_cmd.call_count == 4


def test_stopped_api_task_does_not_cancel_standalone_reconnect(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from autowsgr.server.device_lease import DeviceOperationLease
    from autowsgr.server.routes import task
    from autowsgr.server.schemas import ExerciseRequest
    from autowsgr.server.task_manager import TaskManager

    session.connect()
    ctrl = session.ctrl
    ctrl.stop_requested = lambda: False
    ctx = SimpleNamespace(ctrl=ctrl)
    manager = TaskManager(DeviceOperationLease())
    monkeypatch.setattr(task, 'task_manager', manager)
    monkeypatch.setattr(task, 'get_context', lambda: ctx)
    release = threading.Event()

    def run() -> list:
        assert release.wait(5)
        return []

    with patch('autowsgr.ops.ExerciseRunner') as runner:
        runner.return_value.run.side_effect = run
        try:
            asyncio.run(task.task_start(ExerciseRequest()))
            assert manager.request_stop() is not None
            assert ctrl._restart_cancelled()
        finally:
            release.set()
            assert manager.wait_for_completion(5)

    assert manager.stop_event.is_set()
    ctrl._alive = False
    assert np.all(ctrl.screenshot() == 2)
    session.manager.request_restart.assert_not_called()


def test_other_instance_after_reboot_is_not_used(session: _Session) -> None:
    session.connect()
    session.lose_device(_AFTER)
    session.manager.running_instance.return_value = RunningInstance(2, 104)
    with pytest.raises(EmulatorConnectionError, match='实例编号'):
        session.ctrl.screenshot()
    session.channels.assert_called_once()


@pytest.mark.parametrize('fixed_display', [None, 3])
def test_reboot_reselects_display(session: _Session, fixed_display: int | None) -> None:
    session.ctrl._fixed_display = fixed_display
    session.connect()
    session.ctrl._display_id = 6
    session.lose_device(_AFTER)
    with pytest.raises(EmulatorRestartedError):
        session.ctrl.click(0.1, 0.2)
    assert session.ctrl.display_id == (fixed_display or 0)
    session.sockets[1].sendall.assert_not_called()


def test_concurrent_screenshot_and_queued_input_are_interrupted(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.connect()
    session.lose_device(_AFTER)
    ctrl = session.ctrl
    opening = threading.Event()
    release = threading.Event()

    def open_channel() -> None:
        opening.set()
        assert release.wait(timeout=5)
        session._publish()

    # 截图和控制均等待同一把可重入的切屏锁。确认两者都已进入排队后才发布新帧。
    queued_at_lock = threading.Barrier(3)
    lock = ctrl._reconnect_lock

    def acquire() -> None:
        if opening.is_set() and not release.is_set():
            queued_at_lock.wait(timeout=5)
        lock.acquire()

    wrapper = MagicMock()
    wrapper.__enter__.side_effect = acquire
    wrapper.__exit__.side_effect = lambda *_: lock.release()
    monkeypatch.setattr(ctrl, '_reconnect_lock', wrapper)
    session.channels.side_effect = open_channel
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(ctrl.click, 0.5, 0.5)
        try:
            assert opening.wait(timeout=5)
            queued = pool.submit(ctrl.click, 0.2, 0.3)
            screenshot = pool.submit(ctrl.screenshot)
            queued_at_lock.wait(timeout=5)
        finally:
            release.set()
        for request in (first, queued, screenshot):
            with pytest.raises(EmulatorRestartedError):
                request.result(timeout=5)
    session.manager.request_restart.assert_called_once()
    session.sockets[1].sendall.assert_not_called()
    assert np.all(ctrl.screenshot() == 2)


def test_disconnect_during_probe_does_not_reopen_or_restart(session: _Session) -> None:
    session.connect()
    ctrl = session.ctrl
    ctrl._alive = False
    probing = threading.Event()

    def probe(*_args: str) -> str:
        probing.set()
        assert ctrl._disconnecting.wait(timeout=5)
        return _BEFORE

    session.adb_cmd.side_effect = probe
    with ThreadPoolExecutor(max_workers=1) as pool:
        capture = pool.submit(ctrl.screenshot)
        assert probing.wait(timeout=5)
        ctrl.disconnect()
        with pytest.raises(EmulatorConnectionError, match='已停止检查'):
            capture.result(timeout=5)
    assert ctrl._device is None
    session.channels.assert_called_once()
    session.manager.request_restart.assert_not_called()


@pytest.mark.parametrize('gesture', ['click', 'swipe', 'long_tap', 'key_event'])
@pytest.mark.parametrize('when', ['pause', 'send'])
def test_reboot_during_gesture_suppresses_remaining_input(
    session: _Session, gesture: str, when: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.connect()
    ctrl = session.ctrl

    def restart_during_pause(_: float) -> None:
        session.lose_device(_AFTER)
        with pytest.raises(EmulatorRestartedError):
            ctrl.screenshot()

    send_control = ctrl._send_control

    def restart_before_second_send(*args, **kwargs) -> None:
        if session.sockets[0].sendall.called:
            restart_during_pause(0)
        send_control(*args, **kwargs)

    if when == 'send':
        monkeypatch.setattr(ctrl, '_send_control', restart_before_second_send)
    else:
        monkeypatch.setattr('autowsgr.emulator.controller.scrcpy.time.sleep', restart_during_pause)
    with pytest.raises(EmulatorRestartedError, match='等待期间'):
        if gesture == 'swipe':
            ctrl.swipe(0, 0, 1, 1)
        elif gesture == 'long_tap':
            ctrl.long_tap(0.5, 0.5)
        elif gesture == 'click':
            ctrl.click(0.5, 0.5)
        else:
            ctrl.key_event(4)
    session.sockets[0].sendall.assert_called_once()
    session.sockets[1].sendall.assert_not_called()
