"""在设备、视频流和输入注入边界验证 scrcpy 控制器行为。"""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.emulator import ScrcpyController
from autowsgr.emulator.controller import scrcpy
from autowsgr.infra import EmulatorConnectionError


# ═══════════════════════════════════════════════
# ScrcpyController — 初始化 / 状态
# ═══════════════════════════════════════════════


class TestScrcpyControllerInit:
    def test_disconnect_resets_state(self) -> None:
        ctrl = ScrcpyController(serial='s')
        ctrl._device = MagicMock()
        ctrl._alive = True
        ctrl._publish_frame(np.zeros((3, 4, 3), dtype=np.uint8), ctrl._stream_id)
        control, video, server, thread = (MagicMock() for _ in range(4))
        ctrl._control_socket, ctrl._video_socket = control, video
        ctrl._server_stream, ctrl._decode_thread = server, thread
        control.close.side_effect = OSError('disconnected')
        ctrl.disconnect()
        ctrl.disconnect()
        for channel in (control, video, server):
            channel.close.assert_called_once_with()
        thread.join.assert_called_once()
        assert ctrl._device is None
        assert ctrl.resolution == (0, 0)
        assert not ctrl._frame_ready.is_set()
        assert ctrl._last_frame is None

    @pytest.mark.parametrize('serial', ['127.0.0.1:5555', 'emulator-5554'])
    def test_retries_device_lookup_after_transient_failure(self, serial: str) -> None:
        ctrl = ScrcpyController(serial=serial)
        device = MagicMock()
        with (
            patch('adbutils.adb') as adb,
            patch.object(ctrl, '_restart_adb_server') as restart,
            patch.object(scrcpy, 'time'),
        ):
            adb.device.side_effect = [OSError('offline'), device]
            ctrl._connect_adb_device(serial)
        assert ctrl._require_device() is device
        restart.assert_called_once_with()
        assert adb.device.call_args_list == [call(serial=serial)] * 2
        assert adb.connect.call_count == (2 if ':' in serial else 0)

    def test_reopening_stream_never_returns_stale_frame(self) -> None:
        ctrl = ScrcpyController(serial='test', screenshot_timeout=0)
        ctrl._publish_frame(np.zeros((3, 4, 3), dtype=np.uint8), ctrl._stream_id)
        with (
            patch.object(ctrl, '_deploy_server'),
            patch.object(ctrl, '_start_server'),
            patch.object(ctrl, '_connect_video_socket'),
            patch.object(ctrl, '_connect_control_socket'),
            patch.object(ctrl, '_start_decode_thread'),
            pytest.raises(EmulatorConnectionError, match='无首帧'),
        ):
            ctrl.screenshot()
        assert not ctrl._frame_ready.is_set()
        assert ctrl._last_frame is None


class TestScrcpyControllerCoordinates:
    """测试相对坐标 [0, 1] → 像素坐标的转换（纯函数 _to_absolute）。

    预期像素值由 int(x * w) / int(y * h) 手工计算，不依赖任何线缆格式。
    """

    @pytest.fixture
    def ctrl(self) -> ScrcpyController:
        c = ScrcpyController(serial='test')
        c._resolution = (960, 540)
        return c

    def test_center(self, ctrl: ScrcpyController):
        assert ctrl._to_absolute(0.5, 0.5) == (480, 270)

    def test_top_left(self, ctrl: ScrcpyController):
        assert ctrl._to_absolute(0.0, 0.0) == (0, 0)

    def test_bottom_right(self, ctrl: ScrcpyController):
        assert ctrl._to_absolute(1.0, 1.0) == (960, 540)

    def test_quarter(self, ctrl: ScrcpyController):
        assert ctrl._to_absolute(0.25, 0.75) == (240, 405)

    def test_high_resolution(self):
        """1920x1080 分辨率下转换正确。"""
        c = ScrcpyController(serial='test')
        c._resolution = (1920, 1080)
        assert c._to_absolute(0.5, 0.5) == (960, 540)


# ═══════════════════════════════════════════════
# ScrcpyController — 控制流编排
# ═══════════════════════════════════════════════


class TestScrcpyControllerControlFlow:
    """测试 click/swipe/long_tap/key_event/text 的控制流编排。

    在 _inject_touch / _inject_keycode / _inject_text / _set_clipboard 边界上
    断言控制器发出了语义正确的动作序列、坐标与文本路由，而不关心底层字节如何打包。

    动作码取自 Android 官方定义（不导入实现侧常量，从而能捕获实现侧常量写错的 bug）：
    - MotionEvent: ACTION_DOWN=0, ACTION_UP=1, ACTION_MOVE=2
    - KeyEvent:    ACTION_DOWN=0, ACTION_UP=1
    """

    @pytest.fixture
    def ctrl(self, monkeypatch: pytest.MonkeyPatch) -> ScrcpyController:
        monkeypatch.setattr(scrcpy, 'time', MagicMock())
        c = ScrcpyController(serial='test')
        c._resolution = (960, 540)
        c._device = MagicMock()
        return c

    def test_click_down_then_up(self, ctrl: ScrcpyController):
        """click = 同一点先 DOWN(pressure=1) 后 UP(pressure=0)。"""
        ctrl._inject_touch = MagicMock()
        ctrl.click(0.5, 0.5, delay=False)
        assert ctrl._inject_touch.call_args_list == [
            call(0, 0.5, 0.5, pressure=1.0, target=(None, 0)),  # ACTION_DOWN
            call(1, 0.5, 0.5, pressure=0.0, target=(None, 0)),  # ACTION_UP
        ]

    def test_swipe_down_moves_up(self, ctrl: ScrcpyController):
        """swipe = DOWN → 若干 MOVE → UP，首末坐标落在两端点。"""
        ctrl._inject_touch = MagicMock()
        ctrl.swipe(0.1, 0.2, 0.9, 0.8, duration=0.1, delay=False)
        calls = ctrl._inject_touch.call_args_list
        actions = [c.args[0] for c in calls]
        assert actions[0] == 0  # DOWN
        assert actions[-1] == 1  # UP
        assert 2 in actions[1:-1]  # 中间至少一个 MOVE
        assert calls[0].args[1:3] == (0.1, 0.2)  # 起点
        assert calls[-1].args[1:3] == (0.9, 0.8)  # 终点

    def test_scroll_routes_fractional_delta_to_protocol_injector(
        self,
        ctrl: ScrcpyController,
    ) -> None:
        ctrl._inject_scroll = MagicMock()

        ctrl.scroll(0.5, 0.6, vertical=-0.25, delay=False)

        ctrl._inject_scroll.assert_called_once_with(0.5, 0.6, horizontal=0.0, vertical=-0.25)

    def test_long_tap_down_then_up_same_point(self, ctrl: ScrcpyController):
        """long_tap = 同一点 DOWN → 保持 → UP。"""
        ctrl._inject_touch = MagicMock()
        ctrl.long_tap(0.5, 0.5, duration=0.01)
        calls = ctrl._inject_touch.call_args_list
        assert len(calls) == 2
        assert calls[0].args[1:3] == calls[1].args[1:3] == (0.5, 0.5)

    def test_key_event_down_then_up(self, ctrl: ScrcpyController):
        """key_event = 同一 keycode 先 DOWN 后 UP。"""
        ctrl._inject_keycode = MagicMock()
        ctrl.key_event(4, delay=False)  # KEYCODE_BACK
        assert ctrl._inject_keycode.call_args_list == [
            call(4, action=0, target=(None, 0)),  # ACTION_DOWN
            call(4, action=1, target=(None, 0)),  # ACTION_UP
        ]

    def test_text_ascii_uses_inject_text(self, ctrl: ScrcpyController):
        """纯 ASCII 文本走 INJECT_TEXT 低延迟路径。"""
        ctrl._inject_text = MagicMock()
        ctrl._set_clipboard = MagicMock()
        ctrl.text('hello', delay=False)
        ctrl._inject_text.assert_called_once_with('hello')
        ctrl._set_clipboard.assert_not_called()

    def test_text_non_ascii_uses_clipboard(self, ctrl: ScrcpyController):
        """含中文等多字节字符走 SET_CLIPBOARD + paste。"""
        ctrl._inject_text = MagicMock()
        ctrl._set_clipboard = MagicMock()
        ctrl.text('你好', delay=False)
        ctrl._set_clipboard.assert_called_once_with('你好', paste=True)
        ctrl._inject_text.assert_not_called()

    def test_send_control_raises_when_disconnected(self, ctrl: ScrcpyController) -> None:
        ctrl._alive = True
        with pytest.raises(EmulatorConnectionError, match='控制通道未连接'):
            ctrl._send_control(b'input')

    def test_send_retries_once_on_new_connection(self, ctrl: ScrcpyController) -> None:
        broken, replacement = MagicMock(), MagicMock()
        broken.sendall.side_effect = BrokenPipeError
        ctrl._control_socket = broken
        ctrl._alive = True

        def reconnect() -> None:
            ctrl._control_socket = replacement
            ctrl._alive = True

        with patch.object(ctrl, '_reopen_stream', side_effect=reconnect) as reopen:
            ctrl._send_control(b'input')
        reopen.assert_called_once_with()
        broken.sendall.assert_called_once_with(b'input')
        replacement.sendall.assert_called_once_with(b'input')


class TestScrcpyControllerScreenshot:
    @pytest.fixture
    def ctrl(self) -> ScrcpyController:
        controller = ScrcpyController(serial='test', screenshot_timeout=1)
        controller._alive = True
        return controller

    def test_screenshot_returns_last_frame(self, ctrl: ScrcpyController) -> None:
        img = np.zeros((3, 4, 3), dtype=np.uint8)
        ctrl._publish_frame(img, ctrl._stream_id)
        assert ctrl.screenshot() is img
        assert ctrl.resolution == (4, 3)

    def test_screenshot_timeout(self, ctrl: ScrcpyController) -> None:
        with patch.object(scrcpy, 'time') as clock:
            clock.monotonic.side_effect = [0.0, 0.5, 1.1]
            with pytest.raises(EmulatorConnectionError, match='截图超时'):
                ctrl.screenshot()
        clock.sleep.assert_called_once()

    def test_screenshot_retry_on_initial_none(self, ctrl: ScrcpyController) -> None:
        img = np.zeros((2, 2, 3), dtype=np.uint8)
        with patch.object(scrcpy, 'time') as clock:
            clock.monotonic.return_value = 0.0
            clock.sleep.side_effect = lambda _: ctrl._publish_frame(img, ctrl._stream_id)
            assert ctrl.screenshot() is img
        clock.sleep.assert_called_once()
