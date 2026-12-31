"""多屏活动解析与 scrcpy 视频、触控连接的离线回归测试。"""

from __future__ import annotations

import socket
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import numpy as np
import pytest
from pydantic import ValidationError

from autowsgr.emulator.controller import scrcpy
from autowsgr.emulator.controller.display import find_package_display
from autowsgr.emulator.controller.scrcpy import ScrcpyController
from autowsgr.infra import EmulatorConfig, EmulatorConnectionError, EmulatorDisconnectedError


if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


PACKAGE = 'com.huanmeng.zhanjian2'
DUMP = 'dumpsys activity activities'


def activity_dump(display_id: int, package: str = PACKAGE) -> str:
    return (
        'ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)\n'
        f'Display #{display_id} (activities from top to bottom):\n'
        f'    mResumedActivity: ActivityRecord{{abc u0 {package}/.Game t3}}\n'
    )


@pytest.mark.parametrize('display_id', [0, 5, 6])
def test_find_resumed_display_including_zero(display_id: int) -> None:
    assert find_package_display(activity_dump(display_id), PACKAGE) == display_id


def test_resumed_activity_beats_stale_task_on_another_display() -> None:
    output = (
        '  Display #2 (activities from top to bottom):\n'
        f'    * Hist #0: ActivityRecord{{old u0 {PACKAGE}/.Game t1}}\n' + activity_dump(6)
    )
    assert find_package_display(output, PACKAGE) == 6


def test_falls_back_to_package_activity_before_it_is_resumed() -> None:
    output = (
        '  Display #5 (activities from top to bottom):\n'
        f'    * Hist #0: ActivityRecord{{new u0 {PACKAGE}/.Game t1}}\n'
    )
    assert find_package_display(output, PACKAGE) == 5


def test_stopped_game_last_paused_metadata_does_not_select_old_display() -> None:
    output = (
        'Display #6 (activities from top to bottom):\n'
        f'    mLastPausedActivity: ActivityRecord{{old u0 {PACKAGE}/.Login t-1 f}} isExiting}}\n'
        + activity_dump(0, 'app.lawnchair')
    )
    assert find_package_display(output, PACKAGE) is None


def test_live_mumu_history_record_can_select_game_before_resume() -> None:
    output = (
        'Display #6 (activities from top to bottom):\n'
        f'    * Hist  #0: ActivityRecord{{98425128 u0 {PACKAGE}/.Game t84}}\n'
    )
    assert find_package_display(output, PACKAGE) == 6


@pytest.mark.parametrize('other_package', [PACKAGE + '.other', 'other.' + PACKAGE])
def test_package_component_must_match_exactly(other_package: str) -> None:
    assert find_package_display(activity_dump(5, other_package), PACKAGE) is None


def test_empty_package_cannot_match_an_arbitrary_component() -> None:
    assert find_package_display(activity_dump(5), '') is None


@pytest.mark.parametrize('header_indent', ['', '  '])
def test_global_resumed_summary_does_not_belong_to_last_display(header_indent: str) -> None:
    output = (
        activity_dump(0, 'app.lawnchair')
        + f'{header_indent}Display #6 (activities from top to bottom):\n'
        + '    mResumedActivity: null\n'
        + '\n'
        + f'  ResumedActivity: ActivityRecord{{global u0 {PACKAGE}/.Game t3}}\n'
    )
    assert find_package_display(output, PACKAGE) is None


def test_global_summary_cannot_override_display_activity_fallback() -> None:
    output = (
        'Display #5 (activities from top to bottom):\n'
        f'    * Hist #0: ActivityRecord{{a u0 {PACKAGE}/.Game t3}}\n'
        'Display #6 (activities from top to bottom):\n'
        '    mResumedActivity: null\n'
        f'  ResumedActivity: ActivityRecord{{global u0 {PACKAGE}/.Game t3}}\n'
    )
    assert find_package_display(output, PACKAGE) == 5


def test_mumu_display_task_area_resumed_list_excludes_global_summary() -> None:
    output = (
        'Display #6 (activities from top to bottom):\n'
        '  mResumedActivity: null\n'
        'Display #0 (activities from top to bottom):\n'
        '  Resumed activities in task display areas (from top to bottom):\n'
        '    Resumed: ActivityRecord{abc u0 app.lawnchair/.LawnchairLauncher t1}\n'
        '\n'
        f'  ResumedActivity: ActivityRecord{{global u0 {PACKAGE}/.Game t3}}\n'
        '\n'
        'ActivityTaskSupervisor state:\n'
    )
    assert find_package_display(output, PACKAGE) is None
    assert find_package_display(output, 'app.lawnchair') == 0


def test_manual_display_config_allows_zero_and_rejects_invalid_ids() -> None:
    assert EmulatorConfig().display_id is None
    assert EmulatorConfig(display_id=0).display_id == 0
    for invalid in (-1, 2**31):
        with pytest.raises(ValidationError):
            EmulatorConfig(display_id=invalid)


@pytest.mark.parametrize(
    'dump',
    [
        '',
        'Permission Denial: cannot dump activity',
        'DUMP TIMEOUT',
        'Display #0 (activities from top to bottom):\n  incomplete output',
        'Display #0 (activities from top to bottom):\n  mResumedActivity: invalid',
        activity_dump(0, 'com.launcher') + 'DUMP TIMEOUT\n',
    ],
)
def test_invalid_activity_dump_is_not_an_empty_display_list(dump: str) -> None:
    with pytest.raises(ValueError, match='逐屏活动记录'):
        find_package_display(dump, PACKAGE)


def test_android_14_top_resumed_activity_on_secondary_display() -> None:
    dump = (
        'Display #0 (activities from top to bottom):\n'
        '    topResumedActivity=ActivityRecord{abc u0 com.example.launcher/.Home t3}\n'
        'Display #2 (activities from top to bottom):\n'
        f'    topResumedActivity=ActivityRecord{{abc u0 {PACKAGE}/.Home t8}}\n'
    )
    assert find_package_display(dump, PACKAGE) == 2


class DisplaySession:
    """设备返回逐屏活动和握手字节，解码器用屏幕编号填充每个新连接的首帧。"""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        fixed: int | None = None,
        *,
        package: str | None = PACKAGE,
    ) -> None:
        self.ctrl = ScrcpyController(
            serial='test',
            config=EmulatorConfig(display_id=fixed),
            max_fps=30,
            package_name=package,
            screenshot_timeout=0.1,
        )
        self.device = MagicMock()
        self.device.window_size.return_value = (960, 540)
        self.device.shell.side_effect = self.shell
        self.device.create_connection.side_effect = self.connect_socket
        self.pids = '123'
        self.dump: str | Exception = activity_dump(5)
        self.queries: list[str | list[str]] = []
        self.servers: list[list[str]] = []
        self.streams: list[MagicMock] = []
        self.sockets: list[MagicMock] = []
        self.now = 1.0
        monkeypatch.setattr(self.ctrl, '_connect_adb_device', self.connect_device)
        monkeypatch.setattr(self.ctrl, '_start_decode_thread', self.produce_frame)
        clock = MagicMock()
        clock.monotonic.side_effect = lambda: self.now
        monkeypatch.setattr('autowsgr.emulator.controller.scrcpy.time', clock)
        self.ctrl.connect()

    def connect_device(self, _serial: str) -> None:
        self.ctrl._device = self.device

    def shell(
        self, command: str | list[str], *, stream: bool = False, timeout: float | None = None
    ) -> str | MagicMock:
        if stream:
            assert isinstance(command, list)
            self.servers.append(command)
            self.streams.append(MagicMock())
            return self.streams[-1]
        assert timeout == 2.0
        self.queries.append(command)
        if command == ['pidof', PACKAGE]:
            return self.pids
        assert command == DUMP
        if isinstance(self.dump, Exception):
            raise self.dump
        return self.dump

    def connect_socket(self, _network: object, _name: str) -> MagicMock:
        sock = MagicMock()
        sock.recv.return_value = b'\0'
        self.sockets.append(sock)
        return sock

    def produce_frame(self) -> None:
        self.ctrl._alive = True
        self.ctrl._publish_frame(
            np.full((3, 4, 3), self.ctrl.display_id, dtype=np.uint8), self.ctrl._stream_id
        )


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[DisplaySession]:
    device = DisplaySession(monkeypatch)
    try:
        yield device
    finally:
        device.ctrl.disconnect()


def test_running_game_migration_rebuilds_video_and_control_together(
    session: DisplaySession,
) -> None:
    ctrl = session.ctrl
    first = ctrl.capture_frame()
    assert np.all(first.image == 5)
    previous_video, previous_control = session.sockets
    session.dump = activity_dump(6)
    session.now += 2
    fresh = ctrl.capture_frame()
    assert ctrl.display_id == 6
    assert np.all(fresh.image == 6)
    assert fresh.sequence is not None
    assert first.sequence is not None
    assert fresh.sequence > first.sequence
    assert fresh.captured_at > first.captured_at
    previous_video.shutdown.assert_called_once_with(socket.SHUT_RDWR)
    previous_video.close.assert_called_once()
    previous_control.close.assert_called_once()
    assert 'display_id=6' in session.servers[-1]
    for command in session.servers:
        assert [arg for arg in command if arg.startswith('max_fps=')] == ['max_fps=30']
        assert 'video_bit_rate=8000000' in command
        assert 'max_size=0' in command
    names = [call.args[1] for call in session.device.create_connection.call_args_list]
    assert names[0] == names[1] != names[2] == names[3]
    assert f'scid={names[-1].removeprefix("scrcpy_")}' in session.servers[-1]
    assert session.queries == [['pidof', PACKAGE], DUMP] * 2
    ctrl.click(0.5, 0.5, delay=False)
    assert session.sockets[-1].sendall.call_count == 2
    previous_control.sendall.assert_not_called()


def test_wait_rechecks_display_even_when_old_screen_keeps_publishing(
    session: DisplaySession,
) -> None:
    ctrl = session.ctrl
    first = ctrl.capture_frame()
    ctrl._publish_frame(first.image, ctrl._stream_id)
    session.dump = activity_dump(6)
    session.now += 2
    frame = ctrl.wait_for_new_frame(first, timeout=1)
    assert frame is not None
    assert frame.stream_id != first.stream_id
    assert np.all(frame.image == 6)


def test_screenshot_display_queries_are_rate_limited(session: DisplaySession) -> None:
    session.queries.clear()
    for _ in range(10):
        session.now += 0.15
        session.ctrl.screenshot()
    assert not session.queries
    session.now += 0.6
    session.ctrl.screenshot()
    assert session.queries == [['pidof', PACKAGE], DUMP]
    assert len(session.servers) == 1


def test_gesture_does_not_switch_displays_between_touch_events(session: DisplaySession) -> None:
    session.queries.clear()
    session.dump = activity_dump(6)
    session.now += 1.99

    def advance(_data: bytes) -> None:
        session.now += 0.05

    control = session.sockets[1]
    control.sendall.side_effect = advance
    session.ctrl.swipe(0.2, 0.2, 0.7, 0.7, duration=0.05, delay=False)
    assert control.sendall.call_count > 2
    assert not session.queries
    assert len(session.servers) == 1
    assert np.all(session.ctrl.screenshot() == 6)


def test_start_app_can_begin_tracking_without_an_initial_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = DisplaySession(monkeypatch, package=None)
    try:
        assert session.ctrl.display_id == 0
        assert not session.queries
        session.ctrl.start_app(PACKAGE, delay=False)
        assert session.ctrl.display_id == 5
        assert session.queries == [['pidof', PACKAGE], DUMP]
    finally:
        session.ctrl.disconnect()


@pytest.mark.parametrize('fixed', [0, 7])
def test_fixed_display_overrides_detection_even_after_restart(
    monkeypatch: pytest.MonkeyPatch, fixed: int
) -> None:
    session = DisplaySession(monkeypatch, fixed)
    session.now += 10
    session.ctrl.start_app(PACKAGE, delay=False)
    assert np.all(session.ctrl.screenshot() == fixed)
    assert all(f'display_id={fixed}' in cmd for cmd in session.servers)
    assert not session.queries
    session.ctrl.disconnect()


def test_restart_removes_old_mirror_before_app_launch_and_rechecks_display(
    session: DisplaySession,
) -> None:
    ctrl = session.ctrl

    def launch(package: str) -> None:
        assert package == PACKAGE
        assert len(session.sockets) == 2
        for channel in [*session.sockets, *session.streams]:
            channel.close.assert_called_once_with()
        assert not ctrl._alive
        session.dump = activity_dump(6)

    session.device.app_start.side_effect = launch
    ctrl.stop_app(PACKAGE, delay=False)
    ctrl.start_app(PACKAGE, delay=False)
    assert 'display_id=5' in session.servers[-2]
    assert 'display_id=6' in session.servers[-1]
    assert np.all(ctrl.screenshot() == 6)


def test_app_launch_failure_leaves_old_mirror_closed(session: DisplaySession) -> None:
    session.device.app_start.side_effect = RuntimeError('cannot launch')
    with pytest.raises(RuntimeError, match='cannot launch'):
        session.ctrl.start_app(PACKAGE, delay=False)
    for channel in [*session.sockets, *session.streams]:
        channel.close.assert_called_once_with()
    assert not session.ctrl._alive


def test_broken_stream_rechecks_display_even_within_poll_interval(session: DisplaySession) -> None:
    session.dump = activity_dump(6)
    session.ctrl._alive = False
    assert np.all(session.ctrl.screenshot() == 6)
    assert 'display_id=6' in session.servers[-1]


def test_stream_ending_during_display_poll_discards_cached_frame(session: DisplaySession) -> None:
    ctrl = session.ctrl
    first = ctrl.capture_frame()
    session.now += 2

    def poll(command: str | list[str], **kwargs) -> str | MagicMock:
        # 在 ADB 查询期间收到 EOF，游戏仍在同一屏，不能靠换屏触发重连。
        if command == DUMP:
            session.device.shell.side_effect = session.shell
            video = session.sockets[0]
            video.gettimeout.return_value = None
            video.recv.return_value = b''
            ctrl._stream_loop(ctrl._stream_id)
        return session.shell(command, **kwargs)

    session.device.shell.side_effect = poll
    fresh = ctrl.capture_frame()
    assert fresh.is_newer_than(first, allow_static=False)
    assert ctrl.screenshot() is fresh.image
    assert len(session.servers) == 2


@pytest.mark.parametrize('wait_for_frame', [False, True])
def test_capture_stops_if_reconnected_stream_also_ends(
    session: DisplaySession, monkeypatch: pytest.MonkeyPatch, wait_for_frame: bool
) -> None:
    ctrl = session.ctrl
    first = ctrl.capture_frame()
    ctrl._alive = False
    reopen = ctrl._reopen_stream

    def reopen_then_drop() -> None:
        reopen()
        assert len(session.servers) == 2
        ctrl._alive = False

    monkeypatch.setattr(ctrl, '_reopen_stream', reopen_then_drop)
    with pytest.raises(EmulatorDisconnectedError, match='再次中断'):
        if wait_for_frame:
            ctrl.wait_for_new_frame(first, timeout=1)
        else:
            ctrl.screenshot()


def test_missing_server_is_not_a_disconnect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ctrl = ScrcpyController()
    with pytest.raises(EmulatorDisconnectedError, match='设备未连接'):
        ctrl.screenshot()
    monkeypatch.setattr(scrcpy, '_SCRCPY_SERVER_JAR', tmp_path / 'missing.jar')
    with pytest.raises(EmulatorConnectionError, match='找不到') as exc:
        ctrl.screenshot()
    assert not isinstance(exc.value, EmulatorDisconnectedError)


@pytest.mark.parametrize('failure', ['video', 'write'])
def test_reconnect_never_replays_a_game_click_on_the_desktop(
    session: DisplaySession, failure: str
) -> None:
    session.pids = ''
    if failure == 'video':
        session.ctrl._alive = False
    else:
        session.sockets[-1].sendall.side_effect = BrokenPipeError

    with pytest.raises(EmulatorConnectionError, match='显示屏已切换') as exc:
        session.ctrl.click(0.5, 0.5, delay=False)
    assert not isinstance(exc.value, EmulatorDisconnectedError)

    assert np.all(session.ctrl.screenshot() == 0)
    session.sockets[-1].sendall.assert_not_called()


@pytest.mark.parametrize('gesture', ['click', 'swipe', 'long_tap', 'key_event'])
def test_new_display_does_not_receive_remainder_of_a_gesture(
    session: DisplaySession, monkeypatch: pytest.MonkeyPatch, gesture: str
) -> None:
    ctrl = session.ctrl
    previous = session.sockets[-1]

    def capture_between_messages(_delay: float) -> None:
        # 模拟其他调用方在 DOWN 后截图，并发现游戏移到了另一个屏幕。
        monkeypatch.setattr(scrcpy.time, 'sleep', MagicMock())
        session.now += 2
        session.dump = activity_dump(6)
        assert np.all(ctrl.screenshot() == 6)

    monkeypatch.setattr(scrcpy.time, 'sleep', capture_between_messages)
    with pytest.raises(EmulatorConnectionError, match='显示屏已切换'):
        if gesture == 'click':
            ctrl.click(0.5, 0.5, delay=False)
        elif gesture == 'swipe':
            ctrl.swipe(0.2, 0.2, 0.7, 0.7, delay=False)
        elif gesture == 'long_tap':
            ctrl.long_tap(0.5, 0.5)
        else:
            ctrl.key_event(4, delay=False)

    previous.sendall.assert_called_once()
    session.sockets[-1].sendall.assert_not_called()
    ctrl.click(0.5, 0.5, delay=False)
    assert session.sockets[-1].sendall.call_count == 2


@pytest.mark.parametrize(
    ('pids', 'dump'),
    [
        ('123', ''),
        ('123', 'Permission Denial: cannot dump activity'),
        ('123', OSError('device busy')),
        ('123', 'unexpected response'),
        ('/system/bin/sh: pidof: not found', ''),
        ('device offline', ''),
    ],
)
def test_failed_probe_keeps_both_channels_and_retries_on_next_interval(
    session: DisplaySession, pids: str, dump: str | Exception
) -> None:
    session.pids = pids
    session.dump = dump
    session.now += 2
    assert np.all(session.ctrl.screenshot() == 5)
    session.ctrl.click(0.5, 0.5, delay=False)
    assert session.ctrl.display_id == 5
    assert len(session.servers) == 1
    assert session.sockets[1].sendall.call_count == 2
    session.pids = '123 456'
    session.dump = activity_dump(6)
    session.now += 2
    assert np.all(session.ctrl.screenshot() == 6)


@pytest.mark.parametrize('pids', ['', '123'])
def test_stopped_process_or_missing_activity_returns_to_default_display(
    session: DisplaySession,
    pids: str,
) -> None:
    session.pids = pids
    if pids:
        session.dump = activity_dump(0, 'app.lawnchair')
    session.queries.clear()
    session.now += 2
    assert np.all(session.ctrl.screenshot() == 0)
    assert (DUMP in session.queries) == bool(pids)
    assert 'display_id=0' in session.servers[-1]


@pytest.mark.parametrize('failure', ['control', 'first_frame'])
def test_failed_rebuild_closes_partial_resources(
    session: DisplaySession,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    ctrl = session.ctrl
    if failure == 'control':
        monkeypatch.setattr(
            ctrl,
            '_connect_control_socket',
            MagicMock(side_effect=EmulatorConnectionError('control failure')),
        )
    else:
        monkeypatch.setattr(ctrl, '_start_decode_thread', MagicMock())
    session.dump = activity_dump(7)
    session.now += 2
    with pytest.raises(EmulatorConnectionError):
        ctrl.screenshot()
    for channel in [*session.sockets, *session.streams]:
        channel.close.assert_called_once_with()
    assert not ctrl._alive
    assert not ctrl._frame_ready.is_set()
