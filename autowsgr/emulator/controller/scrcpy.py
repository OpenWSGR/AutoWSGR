"""scrcpy 设备控制器 — 基于 adbutils + scrcpy-server 的实现。

通过 scrcpy 协议获取 H264 视频流并解码为截图；触控（click/swipe/long_tap）、
按键和文本输入通过 scrcpy 控制流（INJECT_TOUCH_EVENT / INJECT_KEYCODE /
INJECT_TEXT）实现，延迟远低于 ``adb shell input``。仅应用启停、运行检测等
非实时操作和显示屏查询仍走 ADB。

使用方式::

    from autowsgr.emulator.controller import ScrcpyController

    ctrl = ScrcpyController(serial="emulator-5554")
    info = ctrl.connect()
    screen = ctrl.screenshot()
    ctrl.click(0.5, 0.5)
    ctrl.disconnect()
"""

from __future__ import annotations

import secrets
import socket
import struct
import subprocess
import threading
import time
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from autowsgr.emulator.controller.display import find_package_display
from autowsgr.emulator.controller.protocol import AndroidController, DeviceInfo
from autowsgr.emulator.detector import (
    _find_adb,
    detect_emulators,
    prompt_user_select,
    resolve_serial,
)
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.emulator.restart import EmulatorRestart
from autowsgr.infra import (
    EmulatorConfig,
    EmulatorConnectionError,
    EmulatorDisconnectedError,
    EmulatorError,
    EmulatorRestartedError,
)
from autowsgr.infra.config import operation_delay
from autowsgr.infra.logger import caller_info, get_logger


if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    import numpy as np
    from adbutils import AdbConnection, AdbDevice

_log = get_logger('emulator')

# scrcpy-server.jar 打包在 autowsgr/data/bin/ 下
_SCRCPY_SERVER_JAR = Path(__file__).resolve().parents[2] / 'data' / 'bin' / 'scrcpy-server.jar'
_SCRCPY_SERVER_VERSION = '5.1'
_DEVICE_JAR_PATH = '/data/local/tmp/scrcpy-server.jar'

# scrcpy 5.1 app/src/demuxer.c：高三位依次为会话头、配置包、关键帧。
_VIDEO_HEADER = struct.Struct('>QI')
_SESSION_FLAG = 1 << 63
_CONFIG_FLAG = 1 << 62
_KEY_FRAME_FLAG = 1 << 61
_MAX_PACKET_SIZE = 64 * 1024 * 1024
_VIDEO_READ_INTERVAL = 0.25  # 秒，阻塞读取时检查视频流是否已停用

# 控制消息类型和布局见同版本 app/src/control_msg.h 和 control_msg.c。
_TYPE_INJECT_KEYCODE = 0
_TYPE_INJECT_TEXT = 1
_TYPE_INJECT_TOUCH_EVENT = 2
_TYPE_INJECT_SCROLL_EVENT = 3
_TYPE_SET_CLIPBOARD = 9

# SET_CLIPBOARD 文本上限（SC_CONTROL_MSG_CLIPBOARD_TEXT_MAX_LENGTH = 1<<18 - 14）
_CLIPBOARD_TEXT_MAX_LENGTH = (1 << 18) - 14

# Android MotionEvent 动作码
_ACTION_DOWN = 0
_ACTION_UP = 1
_ACTION_MOVE = 2

# Android KeyEvent 动作码
_KEY_ACTION_DOWN = 0
_KEY_ACTION_UP = 1

# Pointer id（触摸用）
# scrcpy 中 SC_POINTER_ID_GENERIC_FINGER = UINT64_C(-2)，
# 作为有符号 int64 写入 q 格式即 -2，对应无符号 0xFFFFFFFFFFFFFFFE
_POINTER_ID_FINGER = -2

# 同一手势内相邻控制消息（如 DOWN→UP、按键 DOWN→UP）之间的最小间隔。
_MIN_GESTURE_INTERVAL = 0.01  # 10 毫秒
_DISPLAY_CHECK_INTERVAL = 2.0
_DISPLAY_QUERY_TIMEOUT = 2.0

# 视频流标识不会复用，其他控制器重连后也不会与旧标识冲突。
_STREAM_IDS = count(1)
_FRAME_IDS = count(1)
_STREAM_ID_LOCK = threading.Lock()


def _next_stream_id() -> int:
    with _STREAM_ID_LOCK:
        return next(_STREAM_IDS)


def _next_frame_id() -> int:
    with _STREAM_ID_LOCK:
        return next(_FRAME_IDS)


def _recv_exact(recv: Callable[[int], bytes], size: int) -> bytes:
    """读满一段帧头或载荷，短读和暂不可读时保留已收字节。"""
    data = bytearray()
    while len(data) < size:
        try:
            chunk = recv(min(size - len(data), 0x10000))
        except BlockingIOError:
            time.sleep(0.01)
            continue
        if not chunk:
            raise EOFError(f'视频流已断开，收到 {len(data)}/{size} 字节')
        if len(chunk) == size:
            return chunk
        data.extend(chunk)
    return bytes(data)


class _InputTarget(NamedTuple):
    """同一手势的所有消息必须送往同一次启动、同一个逻辑屏。"""

    boot_id: UUID | None
    display_id: int


class ScrcpyControlDisconnectedError(ConnectionError):
    """控制流重连后发送仍断开；保留调用方按 ConnectionError/OSError 捕获的契约。"""


class ScrcpyController(AndroidController):
    """基于 scrcpy 协议的 Android 设备控制器。

    截图来自 scrcpy-server 的 H.264 视频流，实际帧率取决于画面更新和编码能力。
    触控（click/swipe/long_tap）、按键与文本输入通过 scrcpy 控制流实现，
    相比 ``adb shell input`` 显著降低延迟。应用管理和显示屏查询仍走 ADB。

    Parameters
    ----------
    serial:
        设备的 ADB serial 地址（如 ``"emulator-5554"``、``"127.0.0.1:16384"``）。
        为 None 时自动检测。
    config:
        :class:`~autowsgr.infra.config.EmulatorConfig` 实例。
    max_size:
        视频流最大尺寸（宽或高的上限，0 = 不限制）。
    bitrate:
        视频流码率（bps），默认 8Mbps。
    max_fps:
        视频流最大帧率（0 = 不限制）。
    screenshot_timeout:
        截图超时（秒），超过仍无帧时抛出异常。
    package_name:
        用于自动跟踪游戏显示屏的包名。也可由 start_app() 设置。
    """

    def __init__(
        self,
        serial: str | None = None,
        config: EmulatorConfig | None = None,
        max_size: int = 0,
        bitrate: int = 8_000_000,
        max_fps: int = 0,
        screenshot_timeout: float = 10.0,
        *,
        package_name: str | None = None,
    ) -> None:
        self._serial = serial
        self._config = config
        self._max_size = max_size
        self._bitrate = bitrate
        self._max_fps = max_fps
        self._screenshot_timeout = screenshot_timeout
        self._package_name = package_name
        self._fixed_display = config.display_id if config is not None else None
        self._display_id = 0
        self._last_display_check = float('-inf')
        self._socket_name = 'scrcpy'

        self._device: AdbDevice | None = None
        self._resolution: tuple[int, int] = (0, 0)
        self._last_frame: np.ndarray | None = None
        self._stream_id = _next_stream_id()
        self._last_frame_sequence: int | None = None
        self._last_frame_captured_at: float | None = None

        # scrcpy 连接状态
        self._alive = False
        self._server_stream: AdbConnection | None = None
        self._video_socket: socket.socket | None = None
        self._control_socket: socket.socket | None = None
        self._decode_thread: threading.Thread | None = None
        self._frame_ready = threading.Event()  # 首帧就绪或解码线程已退出
        self._frame_lock = threading.Lock()
        self._frame_changed = threading.Condition(self._frame_lock)
        # 发送控制消息时也可能重连，切屏不能在编码坐标和写入之间替换 socket。
        self._reconnect_lock = threading.RLock()
        self._restart: EmulatorRestart | None = None
        self._disconnecting = threading.Event()
        self.stop_requested: Callable[[], bool] | None = None
        self.before_input: Callable[[], None] | None = None

    # ── 连接 ──

    def connect(self) -> DeviceInfo:
        self._disconnecting.clear()
        self._restart = None
        # ── serial 解析 ──
        if self._serial:
            resolved = self._serial
        elif self._config is not None:
            resolved = resolve_serial(self._config)
        else:
            candidates = detect_emulators()
            if len(candidates) == 1:
                resolved = candidates[0].serial
                _log.info('[Emulator] 自动检测到唯一设备: {}', candidates[0].description)
            elif len(candidates) == 0:
                resolved = ''
            else:
                resolved = prompt_user_select(candidates)
        self._serial = resolved or None

        # ── 连接 adbutils 设备 ──
        self._connect_adb_device(resolved)
        assert self._device is not None

        # ── 获取初始分辨率 ──
        wsize = self._device.window_size()
        if wsize is not None:
            self._resolution = (wsize[0], wsize[1])
        else:
            self._resolution = (960, 540)  # 备用值
            _log.warning('[Emulator] 无法获取设备分辨率，使用默认值 960x540')

        # ── 部署并启动 scrcpy-server ──
        with self._reconnect_lock:
            self._close_video_channel()
            self._open_video_channel()
            if self._config is not None and self._config.auto_restart:
                try:
                    self._restart = EmulatorRestart(self._config, resolved)
                except Exception as exc:
                    self.disconnect()
                    raise EmulatorConnectionError(f'自动重启目标核验失败: {exc}') from exc

        _log.info(
            '[Emulator] 已连接设备 (scrcpy): {} ({}x{}, display_id={})',
            self._serial or 'auto',
            *self._resolution,
            self._display_id,
        )
        return DeviceInfo(
            serial=self._serial or 'auto',
            resolution=self._resolution,
        )

    def _connect_adb_device(self, serial: str | None) -> None:
        """通过 adbutils 连接设备。"""
        import adbutils

        def _try_connect() -> None:
            if serial:
                # TCP 地址（如 127.0.0.1:16384）需先 adb connect
                if ':' in serial:
                    adbutils.adb.connect(serial, timeout=5.0)
                self._device = adbutils.adb.device(serial=serial)
            else:
                devices = adbutils.adb.device_list()
                if not devices:
                    raise EmulatorConnectionError('未发现已连接的 ADB 设备')
                self._device = devices[0]
                self._serial = self._device.serial

        max_attempts = 3
        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                if attempt > 1:
                    _log.info('[Emulator] 重试连接 ({}/{})...', attempt, max_attempts)
                    self._restart_adb_server()
                    time.sleep(2.0)

                _try_connect()
            except Exception as exc:
                last_exc = exc
                _log.warning('[Emulator] 连接失败 (尝试 {}/{}): {}', attempt, max_attempts, exc)
            else:
                return

        raise EmulatorConnectionError(
            f'连接设备失败（共尝试 {max_attempts} 次）: {self._serial}'
        ) from last_exc

    def _restart_adb_server(self) -> None:
        """重启 adb server。"""
        import subprocess

        try:
            adb = _find_adb()
            subprocess.run([adb, 'kill-server'], timeout=5, capture_output=True, check=False)  # noqa: S603
            time.sleep(1)
            subprocess.run([adb, 'start-server'], timeout=8, capture_output=True, check=False)  # noqa: S603
        except Exception as exc:
            _log.debug('[Emulator] 重启 adb server 失败: {}', exc)

    def _deploy_server(self) -> None:
        """推送 scrcpy-server.jar 到设备。"""
        if not _SCRCPY_SERVER_JAR.exists():
            raise EmulatorConnectionError(
                f'找不到 scrcpy-server.jar: {_SCRCPY_SERVER_JAR}\n请确认 autowsgr 包数据完整'
            )
        _log.debug('[Emulator] 推送 scrcpy-server.jar 到设备...')
        dev = self._require_device()
        dev.push(str(_SCRCPY_SERVER_JAR), _DEVICE_JAR_PATH)

    def _start_server(self) -> None:
        """在设备上启动 scrcpy-server 进程。"""
        # 旧服务端可能尚未退出。新视频和控制通道必须连到同一个新服务端。
        scid = secrets.randbits(31)
        self._socket_name = f'scrcpy_{scid:08x}'
        cmd = [
            f'CLASSPATH={_DEVICE_JAR_PATH}',
            'app_process',
            '/',
            'com.genymobile.scrcpy.Server',
            _SCRCPY_SERVER_VERSION,
            'log_level=info',
            'tunnel_forward=true',
            'video=true',
            'audio=false',
            'control=true',
            f'display_id={self._display_id}',
            f'scid={scid:08x}',
            f'max_size={self._max_size}',
            f'video_bit_rate={self._bitrate}',
            f'max_fps={self._max_fps}',
            'video_codec=h264',
            'send_device_meta=false',
            'send_frame_meta=true',
            'send_stream_meta=false',
            'send_dummy_byte=true',
        ]
        _log.debug('[Emulator] 启动 scrcpy-server: {}', ' '.join(cmd))
        dev = self._require_device()
        self._server_stream = dev.shell(cmd, stream=True)
        # 给 server 一点启动时间
        time.sleep(0.5)

    def _connect_video_socket(self) -> None:
        """连接 scrcpy 视频 socket。"""
        import adbutils

        dev = self._require_device()
        for _attempt in range(30):
            try:
                self._video_socket = dev.create_connection(
                    adbutils.Network.LOCAL_ABSTRACT,
                    self._socket_name,
                )
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise EmulatorConnectionError('无法连接 scrcpy-server 视频通道（3s 超时）')

        # server 发送握手字节后才等待控制连接，协议不匹配时不能让双端互等。
        video_socket = self._video_socket
        previous_timeout = video_socket.gettimeout()
        try:
            video_socket.settimeout(self._screenshot_timeout)
            dummy = video_socket.recv(1)
        except OSError as exc:
            raise EmulatorConnectionError(f'scrcpy 视频握手失败：{exc}') from exc
        finally:
            video_socket.settimeout(previous_timeout)
        if dummy != b'\x00':
            raise EmulatorConnectionError('未收到有效的 scrcpy 握手字节')
        _log.debug('[Emulator] scrcpy 视频通道已连接')

    def _connect_control_socket(self) -> None:
        """连接 scrcpy 控制通道（video 之后建立的第二个 socket）。

        ``send_dummy_byte=true`` 时 dummy byte 仅由第一个 socket
        （video）发送，控制 socket 无需读取 dummy byte。
        """
        import adbutils

        dev = self._require_device()
        for _attempt in range(30):
            try:
                self._control_socket = dev.create_connection(
                    adbutils.Network.LOCAL_ABSTRACT,
                    self._socket_name,
                )
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise EmulatorConnectionError('无法连接 scrcpy-server 控制通道（3s 超时）')

        # 禁用 Nagle，降低控制指令延迟
        try:
            self._control_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        _log.debug('[Emulator] scrcpy 控制通道已连接')

    def _resolve_display_id(self) -> int:
        """应用已退出时回到主屏。查询失败时保留当前屏，避免把操作发给桌面。"""
        if self._fixed_display is not None:
            return self._fixed_display
        if not self._package_name:
            return self._display_id

        dev = self._require_device()
        try:
            # force-stop 后 dumpsys 可能短暂保留已停止应用的 Resumed 记录。
            pids = dev.shell(['pidof', self._package_name], timeout=_DISPLAY_QUERY_TIMEOUT).strip()
            if not pids:
                return 0
            if not all(pid.isdecimal() for pid in pids.split()):
                raise ValueError('无法解析 pidof 返回的进程号')
            dump = dev.shell('dumpsys activity activities', timeout=_DISPLAY_QUERY_TIMEOUT)
            display = find_package_display(dump, self._package_name)
        except Exception as exc:
            _log.debug('[Emulator] 无法检测游戏显示屏，保留 {}: {}', self._display_id, exc)
            return self._display_id
        finally:
            self._last_display_check = time.monotonic()
        return 0 if display is None else display

    def _open_video_channel(self, display_id: int | None = None) -> None:
        """初连和重连共用同一握手流程，只有成功解码首帧才返回。"""
        self._display_id = self._resolve_display_id() if display_id is None else display_id
        self._deploy_server()
        try:
            self._start_server()
            self._connect_video_socket()
            self._connect_control_socket()
            self._start_decode_thread()
            if not self._frame_ready.wait(timeout=self._screenshot_timeout):
                raise EmulatorConnectionError(f'scrcpy 视频流 {self._screenshot_timeout}s 内无首帧')
            if not self._alive:
                raise EmulatorDisconnectedError('scrcpy 视频流在等待首帧时中断')
        except Exception:
            self._close_video_channel()
            raise

    def _start_decode_thread(self) -> None:
        """启动后台 H264 解码线程。"""
        with self._frame_changed:
            self._stream_id = _next_stream_id()
            self._last_frame = None
            self._last_frame_sequence = None
            self._last_frame_captured_at = None
            self._frame_ready.clear()
            self._alive = True
            self._frame_changed.notify_all()
        self._decode_thread = threading.Thread(
            target=self._stream_loop,
            args=(self._stream_id,),
            name='scrcpy-decode',
            daemon=True,
        )
        self._decode_thread.start()

    def _stream_loop(self, stream_id: int) -> None:
        """按 scrcpy 帧头解码完整 H.264 包，避免裸流解析器等待下一帧。"""
        try:
            import av

            video_sock = self._video_socket
            if video_sock is None:
                return
            # Windows 上 shutdown 不一定能唤醒等待可读的 recv。短超时只用于
            # 检查停用信号，正常读取仍遵守 ADB 连接原有的空闲超时。
            idle_timeout = video_sock.gettimeout()
            if idle_timeout is None or idle_timeout > _VIDEO_READ_INTERVAL:
                video_sock.settimeout(_VIDEO_READ_INTERVAL)

            def recv(size: int) -> bytes:
                start = time.monotonic()
                while self._alive and stream_id == self._stream_id:
                    try:
                        return video_sock.recv(size)
                    except TimeoutError as exc:
                        if exc.errno is not None or (
                            idle_timeout is not None and time.monotonic() - start >= idle_timeout
                        ):
                            raise
                return b''

            codec = av.CodecContext.create('h264', 'r')
            config = b''
            while self._alive and stream_id == self._stream_id:
                flags, size = _VIDEO_HEADER.unpack(_recv_exact(recv, _VIDEO_HEADER.size))
                if flags & _SESSION_FLAG:
                    raise ValueError('禁用流元数据后仍收到 scrcpy 会话头')
                if not 0 < size <= _MAX_PACKET_SIZE:
                    raise ValueError(f'scrcpy 视频包长度无效：{size}')
                payload = _recv_exact(recv, size)
                if flags & _CONFIG_FLAG:
                    # 编码器重启或尺寸变化时会重新发送 SPS/PPS。
                    config = payload
                    continue
                if flags & _KEY_FRAME_FLAG:
                    payload = config + payload
                for frame in codec.decode(av.Packet(payload)):
                    self._publish_frame(frame.to_ndarray(format='rgb24'), stream_id)

        except Exception as exc:
            if self._alive and stream_id == self._stream_id:
                _log.warning('[Emulator] scrcpy 视频流异常: {}', exc)
        finally:
            # 解析或解码失败也必须触发重连，旧线程退出时不能停用新连接。
            with self._frame_changed:
                if stream_id == self._stream_id:
                    self._alive = False
                    self._frame_ready.set()
                    self._frame_changed.notify_all()

    def _publish_frame(self, image: np.ndarray, stream_id: int) -> None:
        """原子发布图像与解码元数据，丢弃已停用视频流的帧。"""
        with self._frame_changed:
            if stream_id != self._stream_id:
                return
            self._last_frame = image
            # 进程级帧序号覆盖全部视频流和连接会话。
            self._last_frame_sequence = _next_frame_id()
            self._last_frame_captured_at = time.monotonic()
            h, w = image.shape[:2]
            if self._resolution != (w, h):
                _log.info('[Emulator] scrcpy 视频分辨率: {}x{}', w, h)
                self._resolution = (w, h)
            self._frame_ready.set()
            self._frame_changed.notify_all()

    def disconnect(self) -> None:
        serial = self._serial or 'auto'
        self._disconnecting.set()
        with self._reconnect_lock:
            self._restart = None
            self._close_video_channel()
            self._device = None
            self._resolution = (0, 0)
            self._display_id = 0
            self._last_display_check = float('-inf')
        _log.info('[Emulator] 已断开设备连接: {}', serial)

    @property
    def resolution(self) -> tuple[int, int]:
        return self._resolution

    @property
    def display_id(self) -> int:
        """视频和触控连接共同指向的 Android 逻辑显示屏。"""
        return self._display_id

    def _require_device(self) -> AdbDevice:
        """返回已连接的设备实例，未连接时抛出异常。"""
        if self._device is None:
            raise EmulatorDisconnectedError('设备未连接，请先调用 connect()')
        return self._device

    def _close_video_channel(self) -> None:
        # 等待解码线程退出前先停用视频流，避免接收或解码阻塞的线程
        # 超过等待时限后继续发布旧帧。
        with self._frame_changed:
            self._alive = False
            self._stream_id = _next_stream_id()
            self._frame_ready.clear()
            self._last_frame = None
            self._last_frame_sequence = None
            self._last_frame_captured_at = None
            self._frame_changed.notify_all()

        if self._control_socket is not None:
            try:
                self._control_socket.close()
            except Exception as exc:
                _log.debug('[Scrcpy] 关闭 control socket 失败: {}', exc)
            self._control_socket = None

        # 先唤醒读线程，等它退出再关闭描述符。macOS 上过早 close 会使带
        # 超时的 recv 继续等待，即使已经 shutdown。
        if self._video_socket is not None:
            try:
                self._video_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        if self._decode_thread is not None:
            if self._decode_thread.is_alive():
                self._decode_thread.join(timeout=3.0)
            self._decode_thread = None

        if self._video_socket is not None:
            try:
                self._video_socket.close()
            except Exception as exc:
                _log.debug('[Scrcpy] 关闭 video socket 失败: {}', exc)
            self._video_socket = None

        if self._server_stream is not None:
            try:
                self._server_stream.close()
            except Exception as exc:
                _log.debug('[Scrcpy] 关闭 server stream 失败: {}', exc)
            self._server_stream = None

    def _reopen_stream(self, display_id: int | None = None) -> None:
        """在保持 ADB 设备连接的前提下重建 scrcpy 视频流与控制流。"""
        self._close_video_channel()
        self._open_video_channel(display_id)
        _log.info('[Emulator] scrcpy 视频和触控已重连 (display_id={})', self._display_id)

    def _needs_probe(self, restart: EmulatorRestart) -> bool:
        if not self._alive:
            return True
        # 静止画面可能不刷新，最近一次成功探测后也要给足等待时间。
        last_seen = max(self._last_frame_captured_at or 0, restart.last_check)
        return time.monotonic() - last_seen >= self._screenshot_timeout

    def _restart_cancelled(self) -> bool:
        return self._disconnecting.is_set() or (
            self.stop_requested is not None and self.stop_requested()
        )

    @property
    def _boot_id(self) -> UUID | None:
        restart = self._restart
        return restart.boot_id if restart is not None else None

    def _check_boot(self, boot_id: UUID | None) -> None:
        """排队的请求与同一手势的后续消息不能跨越一次系统重启。"""
        if self._disconnecting.is_set():
            raise EmulatorDisconnectedError('设备已断开')
        if self._boot_id != boot_id:
            raise EmulatorRestartedError('等待期间模拟器已重启，当前操作已中断')

    def _check_emulator(self, restart: EmulatorRestart) -> None:
        """只在重连锁内执行。重启后抛出中断，绝不在 Android 桌面重放原操作。"""
        import adbutils

        if self._device is None:
            raise EmulatorDisconnectedError('请重新连接模拟器')
        sequence = self._last_frame_sequence
        try:
            if not restart.unresponsive(self._restart_cancelled):
                return
            if self._alive and self._last_frame_sequence != sequence:
                return  # 探测期间视频已恢复
            self._close_video_channel()
            self._device = None
            self._resolution = (0, 0)
            # 上次游戏所在的副屏可能已随旧系统销毁，重新按配置选屏。
            self._display_id = 0
            self._last_display_check = float('-inf')
            new_boot_id = restart.restart(self._restart_cancelled)
            # 只重新绑定已核实的设备，不走自动选择或共享 ADB 重启路径。
            self._device = adbutils.adb.device(serial=restart.serial)
            try:
                self._open_video_channel()
            except Exception:
                self._device = None
                raise
            # 新首帧到达后才切换启动标识，等待重连的其他请求也必须中断。
            restart.boot_id = new_boot_id
        except EmulatorConnectionError:
            raise
        except (OSError, subprocess.SubprocessError, EmulatorError, adbutils.AdbError) as exc:
            raise EmulatorConnectionError(f'模拟器检查或重启失败: {exc}') from exc
        _log.info('[Emulator] 模拟器已重启，scrcpy 已收到新首帧')
        raise EmulatorRestartedError('模拟器已重启并重新连接，当前操作已中断')

    def _ensure_stream_alive(self, *, check_display: bool = False) -> None:
        """断流时立即重新选屏。正常时只在截图前轮询，避免在手势中途换屏。"""
        boot_id = self._boot_id
        with self._reconnect_lock:
            self._check_boot(boot_id)
            if self._restart is not None and self._needs_probe(self._restart):
                self._check_emulator(self._restart)
            if not self._alive:
                _log.warning('[Emulator] 检测到视频流未运行，尝试自动重连')
                self._reopen_stream()
                return
            if not check_display or self._fixed_display is not None or not self._package_name:
                return
            if time.monotonic() - self._last_display_check >= _DISPLAY_CHECK_INTERVAL:
                display_id = self._resolve_display_id()
                if display_id != self._display_id:
                    _log.info('[Emulator] 游戏显示屏变化: {} → {}', self._display_id, display_id)
                    self._reopen_stream(display_id)

    # ── 控制流消息发送 ──

    def _require_control_socket(self) -> socket.socket:
        """返回控制 socket；视频流未就绪时先尝试恢复。"""
        self._ensure_stream_alive()
        if self._control_socket is None:
            raise EmulatorDisconnectedError('scrcpy 控制通道未连接')
        return self._control_socket

    @property
    def _input_target(self) -> _InputTarget:
        if self.before_input is not None:
            self.before_input()
        return _InputTarget(self._boot_id, self._display_id)

    def _send_control(
        self, data: bytes | Callable[[], bytes], *, target: _InputTarget | None = None
    ) -> None:
        """只在原屏重试，并在重连后按最新尺寸编码坐标。"""
        destination = target or self._input_target

        def message() -> bytes:
            # 排队或重连期间游戏可能已退出，不能向桌面重放旧操作。
            self._check_boot(destination.boot_id)
            if self._display_id != destination.display_id:
                raise EmulatorConnectionError(
                    f'显示屏已切换 ({destination.display_id} → {self._display_id})，取消原屏输入'
                )
            return data if isinstance(data, bytes) else data()

        with self._reconnect_lock:
            self._check_boot(destination.boot_id)
            sock = self._require_control_socket()
            try:
                sock.sendall(message())
            except (ConnectionError, OSError) as exc:
                if self.before_input is not None:
                    raise ScrcpyControlDisconnectedError('受保护输入结果未知，不重发') from exc
                _log.warning('[Emulator] 控制流发送失败，触发重连: {}', exc)
                self._alive = False
                sock = self._require_control_socket()
                payload = message()
                try:
                    sock.sendall(payload)
                except ConnectionError as error:
                    raise ScrcpyControlDisconnectedError(*error.args) from error

    @staticmethod
    def _float_to_u16fp(value: float) -> int:
        """将 [0.0, 1.0] 压力值编码为 scrcpy u16 定点数。"""
        clamped = max(0.0, min(1.0, value))
        return round(clamped * 0xFFFF)

    @staticmethod
    def _float_to_i16fp(value: float) -> int:
        """保留控制器的 ±1 限幅，按 scrcpy 的 ±16 量程编码有符号定点数。"""
        clamped = max(-1.0, min(1.0, value))
        return int(clamped / 16 * (1 << 15))

    def _to_absolute(self, x: float, y: float) -> tuple[int, int]:
        """将相对坐标 [0.0, 1.0] 转换为设备像素坐标。"""
        return self._event_position(x, y)[:2]

    def _event_position(self, x: float, y: float) -> tuple[int, int, int, int]:
        """从同一次读取取得像素坐标和对应的视频尺寸。"""
        w, h = self._resolution
        return int(x * w), int(y * h), w, h

    def _inject_touch(
        self,
        action: int,
        x: float,
        y: float,
        pressure: float = 1.0,
        pointer_id: int = _POINTER_ID_FINGER,
        *,
        target: _InputTarget | None = None,
    ) -> None:
        """发送 INJECT_TOUCH_EVENT 控制消息（32 字节）。

        布局：type(1) | action(1) | pointer_id(8) | x(4) | y(4)
              | width(2) | height(2) | pressure(2) | action_button(4) | buttons(4)
        """

        def encode() -> bytes:
            return struct.pack(
                '>BBqIIHHHII',
                _TYPE_INJECT_TOUCH_EVENT,
                action,
                pointer_id,
                *self._event_position(x, y),
                self._float_to_u16fp(pressure),
                0,  # action_button（触摸事件为 0）
                0,  # buttons（触摸事件为 0）
            )

        self._send_control(encode, target=target)

    def _inject_keycode(
        self, key_code: int, action: int = _KEY_ACTION_UP, *, target: _InputTarget | None = None
    ) -> None:
        """发送 INJECT_KEYCODE 控制消息（14 字节）。

        布局：type(1) | action(1) | keycode(4) | repeat(4) | metastate(4)
        """
        data = struct.pack(
            '>BBIII',
            _TYPE_INJECT_KEYCODE,
            action,
            key_code,
            0,  # 重复次数
            0,  # 修饰键状态
        )
        self._send_control(data, target=target)

    def _inject_scroll(
        self,
        x: float,
        y: float,
        *,
        horizontal: float,
        vertical: float,
    ) -> None:
        """发送 INJECT_SCROLL_EVENT 控制消息（21 字节）。"""

        def encode() -> bytes:
            return struct.pack(
                '>BIIHHhhI',
                _TYPE_INJECT_SCROLL_EVENT,
                *self._event_position(x, y),
                self._float_to_i16fp(horizontal),
                self._float_to_i16fp(vertical),
                0,
            )

        self._send_control(encode)

    def _inject_text(self, content: str) -> None:
        """发送 INJECT_TEXT 控制消息。

        布局：type(1) | length(4) | utf8_bytes
        最大长度 300 字节。

        注意：INJECT_TEXT 通过 InputConnection.commitText 注入，
        仅对 ASCII/拉丁字符可靠；中文等多字节字符请使用 :meth:`_set_clipboard`。
        """
        raw = content.encode('utf-8')[:300]
        data = struct.pack('>BI', _TYPE_INJECT_TEXT, len(raw)) + raw
        self._send_control(data)

    def _set_clipboard(self, content: str, paste: bool = True) -> None:
        """发送 SET_CLIPBOARD 控制消息。

        布局：type(1) | sequence(8) | paste(1) | length(4) | utf8_bytes

        ``paste=True`` 时，server 在设置剪贴板后会自动注入
        ``KEYCODE_PASTE``（Android ≥ 7），实现立即粘贴。
        该路径通过系统剪贴板 + 粘贴键工作，可正确输入中文等
        INJECT_TEXT 无法处理的字符。

        Parameters
        ----------
        content:
            要输入的文本（UTF-8，最长 262130 字节）。
        paste:
            是否在设置剪贴板后立即粘贴。
        """
        raw = content.encode('utf-8')[:_CLIPBOARD_TEXT_MAX_LENGTH]
        # sequence=0 表示 SEQUENCE_INVALID，不请求 ack
        data = struct.pack('>BQBI', _TYPE_SET_CLIPBOARD, 0, 1 if paste else 0, len(raw)) + raw
        self._send_control(data)

    # ── 截图 ──

    def screenshot(self) -> np.ndarray:
        return self.capture_frame().image

    def _cached_frame_locked(self) -> CapturedFrame | None:
        """持有帧锁时读取同一次发布的画面与元数据。"""
        if not self._alive or self._last_frame is None or self._last_frame_captured_at is None:
            return None
        return CapturedFrame(
            self._last_frame,
            self._last_frame_sequence,
            self._last_frame_captured_at,
            self._stream_id,
        )

    def capture_frame(self) -> CapturedFrame:
        """在同一次加锁读取中返回当前解码帧及其序号、时间。"""
        boot_id = self._boot_id
        initial_stream_id = self._stream_id
        self._ensure_stream_alive(check_display=True)

        start = time.monotonic()
        while True:
            with self._reconnect_lock, self._frame_lock:
                self._check_boot(boot_id)
                # 查询显示屏期间解码线程仍可能退出，读取缓存帧时要一起核对流状态。
                alive = self._alive
                stream_id = self._stream_id
                frame = self._cached_frame_locked()

            if not alive:
                if stream_id != initial_stream_id:
                    raise EmulatorDisconnectedError('scrcpy 视频流重连后再次中断，无法截图')
                self._ensure_stream_alive()
                start = time.monotonic()
                continue

            if frame is not None:
                elapsed = time.monotonic() - start
                h, w = frame.image.shape[:2]
                _log.trace(
                    '[Emulator] 截图完成 {}x{} 耗时={:.3f}s',
                    w,
                    h,
                    elapsed,
                )
                return frame

            if time.monotonic() - start > self._screenshot_timeout:
                raise EmulatorConnectionError(
                    f'截图超时 ({self._screenshot_timeout}s)，scrcpy 视频流无数据'
                )
            time.sleep(0.01)

    def wait_for_new_frame(
        self,
        after: CapturedFrame,
        *,
        timeout: float,
        stop_event: threading.Event | None = None,
    ) -> CapturedFrame | None:
        """等待解码线程发布新帧。超时只表示没有更新，静态画面仍可用。"""
        if after.sequence is None:
            return None
        boot_id = self._boot_id
        initial_stream_id = self._stream_id
        deadline = time.monotonic() + timeout
        while stop_event is None or not stop_event.is_set():
            if timeout > 0:
                self._ensure_stream_alive(check_display=True)
            # 只在读快照时持重连锁。换屏和重启必须能在等待期间完成。
            with self._reconnect_lock, self._frame_lock:
                self._check_boot(boot_id)
                if not self._alive and initial_stream_id != self._stream_id:
                    raise EmulatorDisconnectedError('scrcpy 视频流重连后再次中断，无法等帧')
                frame = self._cached_frame_locked()
            if stop_event is not None and stop_event.is_set():
                return None
            if frame is not None and frame.is_newer_than(after, allow_static=False):
                return frame

            with self._frame_changed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                # 再检查一次，避免在读快照与进入等待之间错过通知。
                if self._alive and (frame.sequence if frame else None) == self._last_frame_sequence:
                    self._frame_changed.wait(min(remaining, 0.05))
            if time.monotonic() >= deadline:
                return None
        return None

    # ── 触控 ──
    # 引入一个开关，当参数为：click(x, y, delay=False) 时关闭延迟，该方法默认打开全局延迟，全局延迟可以在 config.py 内设置
    def click(self, x: float, y: float, *, delay: bool = True) -> None:
        target = self._input_target
        w, h = self._resolution
        px, py = self._to_absolute(x, y)
        _log.debug(
            '[Emulator] click({:.3f}, {:.3f}) → pixel({}, {})  res={}x{}  {}',
            x,
            y,
            px,
            py,
            w,
            h,
            caller_info(),
        )
        self._inject_touch(_ACTION_DOWN, x, y, pressure=1.0, target=target)
        time.sleep(_MIN_GESTURE_INTERVAL)  # DOWN/UP 间留出最小间隔，防止游戏来不及处理
        self._inject_touch(_ACTION_UP, x, y, pressure=0.0, target=target)

        if delay:  # True 才走延迟
            time.sleep(operation_delay())

    def swipe(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        duration: float = 0.5,
        *,
        delay: bool = True,
    ) -> None:
        target = self._input_target
        px1, py1 = self._to_absolute(x1, y1)
        px2, py2 = self._to_absolute(x2, y2)
        ms = int(duration * 1000)
        _log.debug(
            '[Emulator] swipe({:.3f},{:.3f}→{:.3f},{:.3f}) → pixel({},{}→{},{}) {}ms  {}',
            x1,
            y1,
            x2,
            y2,
            px1,
            py1,
            px2,
            py2,
            ms,
            caller_info(),
        )
        # 按下
        self._inject_touch(_ACTION_DOWN, x1, y1, pressure=1.0, target=target)
        time.sleep(_MIN_GESTURE_INTERVAL)  # DOWN 后留出最小间隔，再开始 MOVE 插值
        # 在 duration 内插值若干 MOVE 事件，保证流畅滑动
        steps = max(1, ms // 16)  # ~60fps，每步约 16ms
        step_ms = ms / steps
        for i in range(1, steps + 1):
            t = i / steps
            cx = x1 + (x2 - x1) * t
            cy = y1 + (y2 - y1) * t
            self._inject_touch(_ACTION_MOVE, cx, cy, pressure=1.0, target=target)
            # 每步之间的间隔就是 swipe 本身的节奏（约 16ms/步），
            # 已经足够避免连续发送过快；max() 仅在极短 duration 下兜底。
            time.sleep(max(step_ms / 1000.0, _MIN_GESTURE_INTERVAL))
        # 抬起
        self._inject_touch(_ACTION_UP, x2, y2, pressure=0.0, target=target)

        # 增加延迟，改动同 click_delay
        if delay:  # True 才走延迟
            time.sleep(operation_delay())

    def scroll(
        self,
        x: float,
        y: float,
        *,
        horizontal: float = 0.0,
        vertical: float = 0.0,
        delay: bool = True,
    ) -> None:
        _log.trace(
            '[Emulator] scroll({:.3f}, {:.3f}, h={:.3f}, v={:.3f})  {}',
            x,
            y,
            horizontal,
            vertical,
            caller_info(),
        )
        self._inject_scroll(x, y, horizontal=horizontal, vertical=vertical)
        if delay:
            time.sleep(operation_delay())

    def long_tap(self, x: float, y: float, duration: float = 1.0) -> None:
        target = self._input_target
        px, py = self._to_absolute(x, y)
        ms = int(duration * 1000)
        _log.debug(
            '[Emulator] long_tap({:.3f}, {:.3f}) → pixel({},{}) {}ms  {}',
            x,
            y,
            px,
            py,
            ms,
            caller_info(),
        )
        # 按下后保持不动，再抬起（与 input swipe 同点等价）
        self._inject_touch(_ACTION_DOWN, x, y, pressure=1.0, target=target)
        time.sleep(duration)
        self._inject_touch(_ACTION_UP, x, y, pressure=0.0, target=target)

    # ── 按键 ──
    def key_event(self, key_code: int, *, delay: bool = True) -> None:
        target = self._input_target
        _log.debug('[Emulator] key_event({})  {}', key_code, caller_info())
        # 发送 DOWN + UP 完成一次按键
        self._inject_keycode(key_code, action=_KEY_ACTION_DOWN, target=target)
        time.sleep(_MIN_GESTURE_INTERVAL)  # DOWN/UP 间留出最小间隔
        self._inject_keycode(key_code, action=_KEY_ACTION_UP, target=target)

        # 增加延迟，改动同 click_delay
        if delay:  # True 才走延迟
            time.sleep(operation_delay())

    def text(self, content: str, *, delay: bool = True) -> None:
        _log.debug("[Emulator] text('{}')  {}", content, caller_info())
        if content.isascii():
            # 纯 ASCII/拉丁字符走 INJECT_TEXT（延迟更低）
            self._inject_text(content)
        else:
            # 含中文等多字节字符 → SET_CLIPBOARD + paste（Android ≥ 7）
            self._set_clipboard(content, paste=True)

        # 增加延迟，改动同 click_delay
        if delay:  # True 才走延迟
            time.sleep(operation_delay())

    # ── 应用管理 ──

    def start_app(self, package: str, *, delay: bool = True) -> None:
        if self.before_input is not None:
            self.before_input()
        _log.info('[Emulator] 启动应用: {}  {}', package, caller_info())
        with self._reconnect_lock:
            dev = self._require_device()
            self._package_name = package
            # MuMu 可能在当前 scrcpy 临时镜像屏上启动应用。先撤下镜像，再定位新活动。
            self._close_video_channel()
            dev.app_start(package)
            self._open_video_channel()

        # 增加延迟，改动同 click_delay
        if delay:  # True 才走延迟
            time.sleep(operation_delay())

    def stop_app(self, package: str, *, delay: bool = True) -> None:
        if self.before_input is not None:
            self.before_input()
        dev = self._require_device()
        _log.info('[Emulator] 停止应用: {}  {}', package, caller_info())
        dev.app_stop(package)

        # 增加延迟，改动同 click_delay
        if delay:  # True 才走延迟
            time.sleep(operation_delay())

    def is_app_running(self, package: str) -> bool:
        try:
            dev = self._require_device()
            ps_output = dev.shell('ps -A')
        except Exception as exc:
            _log.debug(
                "[Emulator] is_app_running('{}') → False (设备异常: {})  {}",
                package,
                exc,
                caller_info(),
            )
            return False
        running = package in ps_output
        _log.debug("[Emulator] is_app_running('{}') → {}  {}", package, running, caller_info())
        return running

    # ── Shell ──

    def shell(self, cmd: str) -> str:
        dev = self._require_device()
        result = dev.shell(cmd)
        if not isinstance(result, str):
            return str(result)
        return result
