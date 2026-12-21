"""用真实条件变量验证等帧，不连接设备。"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock

import numpy as np
import pytest

from autowsgr.emulator.controller.protocol import AndroidController
from autowsgr.emulator.controller.scrcpy import ScrcpyController
from autowsgr.infra import EmulatorConnectionError


@pytest.fixture
def ctrl() -> ScrcpyController:
    controller = ScrcpyController(serial='offline')
    controller._alive = True
    controller._publish_frame(np.zeros((2, 3, 3), dtype=np.uint8), controller._stream_id)
    return controller


def test_wait_only_consumes_new_decodes_and_returns_latest(ctrl: ScrcpyController) -> None:
    first = ctrl.capture_frame()
    assert ctrl.wait_for_new_frame(first, timeout=0) is None
    assert ctrl.wait_for_new_frame(first, timeout=0.01) is None
    assert ctrl.capture_frame().sequence == first.sequence
    ctrl._publish_frame(first.image.copy(), ctrl._stream_id)
    last_image = first.image.copy()
    ctrl._publish_frame(last_image, ctrl._stream_id)
    frame = ctrl.wait_for_new_frame(first, timeout=0)
    assert frame is not None
    assert frame.stream_id == first.stream_id == ctrl._stream_id
    assert frame.sequence == ctrl.capture_frame().sequence
    assert frame.image is last_image
    stop = threading.Event()
    stop.set()
    assert ctrl.wait_for_new_frame(first, timeout=1, stop_event=stop) is None


def test_controller_fallback_does_not_invent_frame_ids(ctrl: ScrcpyController) -> None:
    first = ctrl.capture_frame()
    unknown = replace(first, sequence=None)
    assert ctrl.wait_for_new_frame(unknown, timeout=1) is None
    device = cast('AndroidController', SimpleNamespace(capture_frame=MagicMock(return_value=first)))
    wait = AndroidController.wait_for_new_frame
    assert wait(device, unknown, timeout=1) is None
    assert wait(device, first, timeout=0) is None
    assert wait(device, replace(first, sequence=0), timeout=0) is first
    assert wait(device, replace(first, stream_id=-1), timeout=0) is first


@pytest.mark.parametrize('event', ['publish', 'disconnect', 'stop', 'reconnect'])
def test_wake_all_readers(
    ctrl: ScrcpyController, monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    first = ctrl.capture_frame()
    stop = threading.Event()
    ready = threading.Event()
    waiting = set()
    wait = ctrl._frame_changed.wait

    def entered(timeout: float) -> bool:
        # 在条件锁内登记，主线程发布时两名读者均已执行 wait。
        waiting.add(threading.get_ident())
        if len(waiting) == 2:
            ready.set()
        return wait(timeout)

    monkeypatch.setattr(ctrl._frame_changed, 'wait', entered)
    with ThreadPoolExecutor(max_workers=2) as readers:
        results = [
            readers.submit(ctrl.wait_for_new_frame, first, timeout=3, stop_event=stop)
            for _ in range(2)
        ]
        assert ready.wait(2)
        with ctrl._frame_changed:
            ctrl._frame_changed.notify_all()  # 无新帧的唤醒不得返回旧帧
        if event == 'disconnect':
            ctrl.disconnect()
        elif event == 'stop':
            stop.set()
        else:
            with ctrl._reconnect_lock:
                if event == 'reconnect':
                    old = ctrl._stream_id
                    ctrl._close_video_channel()
                    ctrl._alive = True
                    ctrl._publish_frame(first.image, old)
                ctrl._publish_frame(first.image.copy(), ctrl._stream_id)
        for future in results:
            if event == 'disconnect':
                with pytest.raises(EmulatorConnectionError, match='断开'):
                    future.result(timeout=1)
                continue
            frame = future.result(timeout=1)
            if event == 'stop':
                assert frame is None
            else:
                assert frame is not None
                assert frame.is_newer_than(first, allow_static=False)
                assert (frame.stream_id != first.stream_id) == (event == 'reconnect')
                assert frame.sequence == ctrl.capture_frame().sequence
