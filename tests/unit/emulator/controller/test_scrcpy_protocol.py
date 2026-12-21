"""scrcpy 5.1 线协议回归。仅使用本地 socket 和合成画面，不连接设备。"""

from __future__ import annotations

import errno
import hashlib
import socket
import struct
import threading
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import av
import pytest

from autowsgr.emulator.controller import scrcpy
from autowsgr.emulator.controller.scrcpy import ScrcpyController
from autowsgr.infra import EmulatorConnectionError


def test_server_and_startup_options_match_protocol() -> None:
    # Genymobile/scrcpy v5.1 发布的 SHA256SUMS.txt。
    assert hashlib.sha256(scrcpy._SCRCPY_SERVER_JAR.read_bytes()).hexdigest() == (
        '7adb82c9634e015df3b34d7eef44a2a0fde4cd2a5d302a886e438e47f15c1739'
    )
    ctrl = ScrcpyController(serial='test')
    device = MagicMock()
    ctrl._device = device
    with patch.object(scrcpy.time, 'sleep'):
        ctrl._start_server()
    cmd = device.shell.call_args.args[0]
    assert cmd[3:5] == ['com.genymobile.scrcpy.Server', '5.1']
    assert [arg for arg in cmd if arg.startswith('max_fps=')] == ['max_fps=0']
    assert {
        'tunnel_forward=true',
        'video_codec=h264',
        'audio=false',
        'control=true',
        'send_dummy_byte=true',
        'send_device_meta=false',
        'send_stream_meta=false',
        'send_frame_meta=true',
    } <= set(cmd)
    assert not any(arg.startswith(('send_codec_meta=', 'raw_stream=')) for arg in cmd)


@pytest.mark.parametrize(
    ('horizontal', 'vertical', 'expected'),
    [
        (0.5, -0.25, (1024, -512)),
        (-1, 1, (-2048, 2048)),
        (2, -2, (2048, -2048)),
        (-0.1, 0.1, (-204, 204)),
        (0, 0, (0, 0)),
    ],
)
def test_scroll_preserves_android_delta(
    horizontal: float, vertical: float, expected: tuple[int, int]
) -> None:
    ctrl = ScrcpyController(serial='test')
    ctrl._resolution = (1280, 720)
    ctrl._alive = True
    control = MagicMock()
    ctrl._control_socket = control
    ctrl.scroll(0.5, 0.5, horizontal=horizontal, vertical=vertical, delay=False)
    control.sendall.assert_called_once_with(
        struct.pack('>BIIHHhhI', 3, 640, 360, 1280, 720, *expected, 0)
    )


@pytest.mark.parametrize('write_fails', [False, True])
@pytest.mark.parametrize('event', ['touch', 'scroll'])
def test_position_uses_new_resolution_after_reconnect(event: str, write_fails: bool) -> None:
    ctrl = ScrcpyController(serial='test')
    ctrl._resolution = (1280, 720)
    old, new = MagicMock(), MagicMock()
    ctrl._control_socket = old
    ctrl._alive = write_fails
    old.sendall.side_effect = BrokenPipeError

    def reconnect() -> None:
        ctrl._resolution = (960, 540)
        ctrl._control_socket = new
        ctrl._alive = True

    with patch.object(ctrl, '_reopen_stream', side_effect=reconnect) as reopen:
        if event == 'touch':
            ctrl._inject_touch(0, 0.75, 0.6)
            expected = struct.pack('>BBqIIHHHII', 2, 0, -2, 720, 324, 960, 540, 65535, 0, 0)
        else:
            ctrl.scroll(0.75, 0.6, vertical=-0.25, delay=False)
            expected = struct.pack('>BIIHHhhI', 3, 720, 324, 960, 540, 0, -512, 0)
    reopen.assert_called_once_with()
    assert old.sendall.call_count == int(write_fails)
    new.sendall.assert_called_once_with(expected)


def _packet(flags_and_pts: int, payload: bytes) -> bytes:
    return struct.pack('>QI', flags_and_pts, len(payload)) + payload


def test_temporary_unavailability_keeps_partial_packet() -> None:
    video = MagicMock()
    video.recv.side_effect = [b'ab', BlockingIOError(), b'cd']
    with patch.object(scrcpy.time, 'sleep'):
        assert scrcpy._recv_exact(video.recv, 4) == b'abcd'


@pytest.mark.parametrize('prefix', [b'part', _packet(0, b'frame')[:-2]], ids=['header', 'payload'])
def test_disconnect_stops_partial_read_even_if_shutdown_does_not_wake_reader(prefix: bytes) -> None:
    ctrl = ScrcpyController(serial='test')
    rx, tx = socket.socketpair()
    waiting = threading.Event()
    with rx, tx:
        rx.settimeout(600)
        video = MagicMock(wraps=rx)
        video.shutdown.side_effect = OSError('shutdown did not wake recv')
        remaining = len(prefix)

        def recv(size: int) -> bytes:
            nonlocal remaining
            if not remaining:
                waiting.set()
            chunk = rx.recv(size)
            remaining -= len(chunk)
            return chunk

        video.recv.side_effect = recv
        ctrl._video_socket = video
        tx.sendall(prefix)
        ctrl._start_decode_thread()
        reader = ctrl._decode_thread
        assert reader is not None
        try:
            assert waiting.wait(timeout=3)
            assert reader.is_alive()
        finally:
            ctrl.disconnect()
        assert not reader.is_alive()
        video.close.assert_called_once()


@pytest.mark.parametrize(
    ('idle_timeout', 'error'),
    [(600.0, TimeoutError()), (None, TimeoutError(errno.ETIMEDOUT, 'connection timed out'))],
)
def test_idle_and_transport_timeouts_still_retire_stream(
    idle_timeout: float | None, error: TimeoutError
) -> None:
    ctrl = ScrcpyController(serial='test')
    ctrl._alive = True
    video = MagicMock()
    video.gettimeout.return_value = idle_timeout
    video.recv.side_effect = [error, b'']
    ctrl._video_socket = video
    with patch.object(scrcpy, 'time') as clock:
        clock.monotonic.side_effect = [0.0, 600.0]
        ctrl._stream_loop(ctrl._stream_id)
    video.recv.assert_called_once_with(12)
    assert not ctrl._alive
    assert ctrl._frame_ready.is_set()


def test_first_frame_and_resize_decode_without_next_packet_or_eof() -> None:
    # libx264 baseline 编码的两张黑帧，分别保留 SPS/PPS 和 IDR。
    samples = [
        (
            16,
            '000000016742c00ada7a10000003001000000303c8f1226a0000000168ce0fc8',
            '000000016588843a2628000902e0',
        ),
        (
            32,
            '000000016742c00ada2e84000003000400000300f23c489a800000000168ce0fc8',
            '000000016588843a2628000902c9e0',
        ),
    ]
    ctrl = ScrcpyController(serial='test')
    rx, tx = socket.socketpair()
    with rx, tx:
        # adbutils.open_transport 默认创建带超时的 socket。
        rx.settimeout(600)
        ctrl._video_socket = rx
        ctrl._start_decode_thread()
        reader = ctrl._decode_thread
        assert reader is not None
        try:
            for width, config, frame in samples:
                ctrl._frame_ready.clear()
                tx.sendall(_packet(1 << 62, bytes.fromhex(config)))
                tx.sendall(_packet((1 << 61) | 123, bytes.fromhex(frame)))
                assert ctrl._frame_ready.wait(timeout=3)
                assert ctrl._alive
                image = ctrl.screenshot()
                assert image.shape == (16, width, 3)
                assert ctrl.resolution == (width, 16)
                assert not image.any()
        finally:
            ctrl.disconnect()
        assert not reader.is_alive()


def test_fragmented_packets_refresh_config_and_prepend_it_only_to_key_frames() -> None:
    data = BytesIO(
        _packet(1 << 62, b'old')
        + _packet(1 << 61, b'key1')
        + _packet(111, b'delta')
        + _packet((1 << 61) | 222, b'key2')
        + _packet(1 << 62, b'new')
        + _packet((1 << 61) | 333, b'key3')
    )
    ctrl = ScrcpyController(serial='test')
    ctrl._alive = True
    video = MagicMock()
    video.gettimeout.return_value = 600
    pauses = {2, 14}  # 分别在帧头和配置包中间触发一次短超时。

    def recv(size: int) -> bytes:
        if data.tell() in pauses:
            pauses.remove(data.tell())
            raise TimeoutError
        return data.read(min(2, size))

    video.recv.side_effect = recv
    ctrl._video_socket = video
    codec = MagicMock()
    codec.decode.return_value = []
    with patch.object(av, 'CodecContext', SimpleNamespace(create=lambda *_: codec)):
        ctrl._stream_loop(ctrl._stream_id)
    assert not pauses
    assert [bytes(c.args[0]) for c in codec.decode.call_args_list] == [
        b'oldkey1',
        b'delta',
        b'oldkey2',
        b'newkey3',
    ]
    assert not ctrl._alive


@pytest.mark.parametrize(
    'header',
    [
        struct.pack('>QI', 0, 0),
        struct.pack('>QI', 0, 64 * 1024 * 1024 + 1),
        struct.pack('>III', 1 << 31, 1280, 720),
    ],
)
def test_reject_invalid_header_before_reading_payload(header: bytes) -> None:
    ctrl = ScrcpyController(serial='test')
    ctrl._alive = True
    video = MagicMock()
    video.gettimeout.return_value = None
    video.recv.side_effect = [header, b'']
    ctrl._video_socket = video
    ctrl._stream_loop(ctrl._stream_id)
    video.recv.assert_called_once_with(12)
    assert not ctrl._alive


@pytest.mark.parametrize('raw', [b'short', _packet(0, b'body')[:-1], _packet(0, b'invalid h264')])
def test_truncation_or_decode_failure_retires_stream(raw: bytes) -> None:
    ctrl = ScrcpyController(serial='test')
    ctrl._alive = True
    video = MagicMock()
    video.gettimeout.return_value = None
    video.recv.side_effect = BytesIO(raw).read
    ctrl._video_socket = video
    ctrl._stream_loop(ctrl._stream_id)
    assert not ctrl._alive
    assert ctrl._last_frame is None


@pytest.mark.parametrize('response', [b'', b'h', TimeoutError()])
def test_incomplete_or_wrong_handshake_stops_before_control_connection(
    response: bytes | TimeoutError,
) -> None:
    ctrl = ScrcpyController(serial='test', screenshot_timeout=1.5)
    device, video = MagicMock(), MagicMock()
    ctrl._device = device
    device.create_connection.return_value = video
    video.recv.side_effect = [response]
    with (
        patch.object(scrcpy.time, 'sleep'),
        pytest.raises(EmulatorConnectionError, match='握手'),
    ):
        ctrl._open_video_channel()
    device.create_connection.assert_called_once()
    video.settimeout.assert_any_call(1.5)
    video.close.assert_called_once()


def test_failure_before_first_frame_wakes_waiter_and_closes_both_channels() -> None:
    ctrl = ScrcpyController(serial='test')
    device = MagicMock()
    video, control = MagicMock(), MagicMock()
    ctrl._device = device
    device.create_connection.side_effect = [video, control]
    video.gettimeout.return_value = None
    video.recv.side_effect = [b'\0', b'partial', b'']
    with (
        patch.object(scrcpy.time, 'sleep'),
        pytest.raises(EmulatorConnectionError, match='等待首帧时中断'),
    ):
        ctrl._open_video_channel()
    video.settimeout.assert_any_call(None)
    video.settimeout.assert_called_with(scrcpy._VIDEO_READ_INTERVAL)
    control.recv.assert_not_called()
    video.close.assert_called_once()
    control.close.assert_called_once()
    device.shell.return_value.close.assert_called_once()
    assert not ctrl._alive
    assert not ctrl._frame_ready.is_set()


def test_retired_reader_cannot_mark_new_stream_as_dead_or_ready() -> None:
    ctrl = ScrcpyController(serial='test')
    ctrl._alive = True
    video = MagicMock()
    video.gettimeout.return_value = None
    ctrl._video_socket = video

    def disconnect_old_socket(_size: int) -> bytes:
        ctrl._stream_id += 1
        return b''

    video.recv.side_effect = disconnect_old_socket
    ctrl._stream_loop(ctrl._stream_id)
    assert ctrl._alive
    assert not ctrl._frame_ready.is_set()
