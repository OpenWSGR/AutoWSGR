"""System lifecycle route tests."""

from __future__ import annotations

import asyncio
import socket
import struct
import sys
import threading
import types
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException

from autowsgr.emulator.controller.scrcpy import ScrcpyController
from autowsgr.server import main as server_main
from autowsgr.server.device_lease import DeviceOperationToken, device_operation_lease
from autowsgr.server.routes import system, task
from autowsgr.server.schemas import ExerciseRequest
from autowsgr.server.task_manager import TaskInfo, TaskManager, TaskOutcome


@pytest.fixture(autouse=True)
def _isolate_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each asyncio.run uses a new loop. A contended lock binds to its loop."""
    lock = asyncio.Lock()
    monkeypatch.setattr(server_main, 'lifecycle_lock', lock)
    monkeypatch.setattr(task, 'lifecycle_lock', lock)
    monkeypatch.setattr(server_main.task_manager, '_loop', None)


class _RunningTaskManager:
    is_running = True

    def __init__(self, *, completed: bool) -> None:
        self.completed = completed
        self.stop_requested = False

    def stop_task(self) -> bool:
        self.stop_requested = True
        return True

    def wait_for_completion(self, timeout: float | None = None) -> bool:
        assert timeout is not None
        return self.completed


class _TerminalTaskManager:
    is_running = False

    def __init__(self, *, completed: bool) -> None:
        self.completed = completed
        self.wait_called = False

    def wait_for_completion(self, timeout: float | None = None) -> bool:
        assert timeout is not None
        self.wait_called = True
        return self.completed


class _StoppingTaskManager:
    def __init__(self) -> None:
        self.is_running = True
        self.stop_event = threading.Event()
        self.worker_terminal = threading.Event()
        self.release_wait = threading.Event()

    def stop_task(self) -> bool:
        return True

    def wait_for_completion(self, timeout: float | None = None) -> bool:
        assert timeout is not None
        self.is_running = False
        self.worker_terminal.set()
        return self.release_wait.wait(timeout=timeout)


def test_system_start_publishes_launched_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A successful start publishes the launched context exactly once."""
    launched_context = object()
    launch_calls: list[str] = []
    scheduler_module = types.ModuleType('autowsgr.scheduler')

    def launch(config_path: str) -> object:
        launch_calls.append(config_path)
        return launched_context

    monkeypatch.setattr(scheduler_module, 'launch', launch, raising=False)
    monkeypatch.setitem(sys.modules, 'autowsgr.scheduler', scheduler_module)
    monkeypatch.setattr(server_main, '_ctx', None)

    response = asyncio.run(system.system_start(system.SystemStartRequest(config_path='test.yaml')))

    assert response.success is True
    assert launch_calls == ['test.yaml']
    assert server_main._ctx is launched_context


def test_system_start_is_idempotent_when_context_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An already published context is not launched again."""
    ctx = object()
    monkeypatch.setattr(server_main, '_ctx', ctx)

    response = asyncio.run(system.system_start(system.SystemStartRequest()))

    assert response.success is True
    assert response.message == '系统已启动'
    assert server_main._ctx is ctx


def test_system_start_reports_launch_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Launch errors leave the global context unpublished."""
    scheduler_module = types.ModuleType('autowsgr.scheduler')

    def launch(*, config_path: str) -> object:
        assert config_path == 'usersettings.yaml'
        raise RuntimeError('launch failed')

    monkeypatch.setattr(scheduler_module, 'launch', launch, raising=False)
    monkeypatch.setitem(sys.modules, 'autowsgr.scheduler', scheduler_module)
    monkeypatch.setattr(server_main, '_ctx', None)

    response = asyncio.run(system.system_start(system.SystemStartRequest()))

    assert response.success is False
    assert response.error == 'launch failed'
    assert server_main._ctx is None


def test_system_start_rejects_active_device_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """System launch cannot connect or navigate while another operation owns the device."""
    monkeypatch.setattr(server_main, '_ctx', None)
    token = device_operation_lease.acquire('api:repair')
    try:
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(system.system_start(system.SystemStartRequest()))
    finally:
        device_operation_lease.release(token)

    assert exc_info.value.status_code == 409
    assert server_main._ctx is None


def test_system_stop_keeps_context_when_worker_does_not_finish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stop timeout must not release a context still used by the worker."""
    ctx = types.SimpleNamespace(ctrl=Mock())
    manager = _RunningTaskManager(completed=False)
    monkeypatch.setattr(server_main, '_ctx', ctx)
    monkeypatch.setattr(system, 'task_manager', manager)

    response = asyncio.run(system.system_stop())

    assert manager.stop_requested is True
    assert response.success is False
    assert server_main._ctx is ctx
    ctx.ctrl.disconnect.assert_not_called()


def test_system_stop_releases_context_after_worker_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The global context is released only after worker termination is confirmed."""
    manager = _RunningTaskManager(completed=True)
    ctx = types.SimpleNamespace(ctrl=Mock())
    monkeypatch.setattr(server_main, '_ctx', ctx)
    monkeypatch.setattr(system, 'task_manager', manager)

    response = asyncio.run(system.system_stop())

    assert response.success is True
    assert server_main._ctx is None
    ctx.ctrl.disconnect.assert_called_once_with()


def test_system_stop_keeps_context_until_terminal_worker_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A terminal task status must not be mistaken for worker termination."""
    ctx = types.SimpleNamespace(ctrl=Mock())
    manager = _TerminalTaskManager(completed=False)
    monkeypatch.setattr(server_main, '_ctx', ctx)
    monkeypatch.setattr(system, 'task_manager', manager)

    response = asyncio.run(system.system_stop())

    assert manager.wait_called is True
    assert response.success is False
    assert server_main._ctx is ctx
    ctx.ctrl.disconnect.assert_not_called()


def test_task_start_cannot_reuse_context_being_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new task cannot claim a context already owned by system shutdown."""
    manager = _StoppingTaskManager()
    ctx = types.SimpleNamespace(ctrl=Mock(), stop_event=None)
    started_contexts: list[object] = []
    monkeypatch.setattr(server_main, '_ctx', ctx)
    monkeypatch.setattr(system, 'task_manager', manager)
    monkeypatch.setattr(task, 'task_manager', manager)

    async def fake_start_exercise(
        received_ctx: object,
        _request: ExerciseRequest,
    ) -> object:
        started_contexts.append(received_ctx)
        return object()

    monkeypatch.setattr(task, '_start_exercise', fake_start_exercise)

    async def run_race() -> None:
        stop_call = asyncio.create_task(system.system_stop())
        assert await asyncio.to_thread(manager.worker_terminal.wait, 1)

        start_call = asyncio.create_task(task.task_start(ExerciseRequest()))
        await asyncio.sleep(0)

        assert start_call.done() is False
        assert started_contexts == []

        manager.release_wait.set()
        stop_response = await stop_call
        assert stop_response.success is True

        with pytest.raises(HTTPException) as exc_info:
            await start_call

        assert exc_info.value.status_code == 503

    asyncio.run(run_race())

    assert server_main._ctx is None
    assert started_contexts == []


def test_system_stop_rejects_non_task_device_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Context teardown cannot race an active direct device operation."""
    ctx = types.SimpleNamespace(ctrl=Mock())
    manager = _TerminalTaskManager(completed=True)
    monkeypatch.setattr(server_main, '_ctx', ctx)
    monkeypatch.setattr(system, 'task_manager', manager)
    token = device_operation_lease.acquire('api:repair')
    try:
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(system.system_stop())
    finally:
        device_operation_lease.release(token)

    assert exc_info.value.status_code == 409
    assert server_main._ctx is ctx
    ctx.ctrl.disconnect.assert_not_called()


def test_failed_disconnect_preserves_context_for_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = types.SimpleNamespace(ctrl=Mock())
    ctx.ctrl.disconnect.side_effect = [OSError('disconnect failed'), None]
    monkeypatch.setattr(server_main, '_ctx', ctx)

    response = asyncio.run(system.system_stop())
    assert not response.success
    assert response.error
    assert '断开' in response.error
    assert server_main._ctx is ctx
    assert device_operation_lease.owner is None

    assert asyncio.run(system.system_stop()).success
    assert server_main._ctx is None
    assert asyncio.run(system.system_stop()).message == '系统未运行'
    assert ctx.ctrl.disconnect.call_count == 2


def test_cancelled_stop_keeps_device_until_disconnect_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def disconnect() -> None:
        started.set()
        assert release.wait(5)

    ctx = types.SimpleNamespace(ctrl=Mock())
    ctx.ctrl.disconnect.side_effect = disconnect
    monkeypatch.setattr(server_main, '_ctx', ctx)

    async def run() -> None:
        stop = asyncio.create_task(system.system_stop())
        try:
            assert await asyncio.to_thread(started.wait, 2)
            for _ in range(2):
                stop.cancel()
                await asyncio.sleep(0)
                assert device_operation_lease.owner == 'api:system-stop'
                assert server_main._ctx is ctx
            repeated = asyncio.create_task(system.system_stop())
            await asyncio.sleep(0)
            assert not repeated.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await stop
        assert (await repeated).message == '系统未运行'

    asyncio.run(run())
    ctx.ctrl.disconnect.assert_called_once_with()
    assert device_operation_lease.owner is None
    assert server_main._ctx is None


def test_shutdown_preserves_running_worker_until_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = types.SimpleNamespace(ctrl=Mock())
    manager = TaskManager()
    monkeypatch.setattr(server_main, '_ctx', ctx)
    monkeypatch.setattr(server_main, 'task_manager', manager)
    monkeypatch.setattr(system, 'task_manager', manager)
    monkeypatch.setattr(system, '_TASK_STOP_TIMEOUT_SECONDS', 0.01)
    release = threading.Event()

    def worker(_task: TaskInfo) -> TaskOutcome:
        assert release.wait(5)
        return TaskOutcome(results=[], success=True)

    async def run() -> None:
        try:
            async with server_main.lifespan(server_main.app):
                task_id = manager.start_task('test', 1, worker)
            assert manager.stop_event.is_set()
            assert device_operation_lease.owner == f'task:{task_id}'
            assert server_main._ctx is ctx
            ctx.ctrl.disconnect.assert_not_called()
        finally:
            release.set()
            assert await asyncio.to_thread(manager.wait_for_completion, 2)
        assert (await system.system_stop()).success

    asyncio.run(run())
    ctx.ctrl.disconnect.assert_called_once_with()
    assert server_main._ctx is None


async def _shutdown() -> None:
    async with server_main.lifespan(server_main.app):
        pass


def test_shutdown_waits_for_active_operation_to_release_device(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = types.SimpleNamespace(ctrl=Mock())
    monkeypatch.setattr(server_main, '_ctx', ctx)
    acquire = device_operation_lease.acquire
    attempted = asyncio.Event()

    def acquire_for_stop(owner: str) -> DeviceOperationToken:
        attempted.set()
        return acquire(owner)

    async def run() -> None:
        token = acquire('api:expedition-check')
        try:
            monkeypatch.setattr(device_operation_lease, 'acquire', acquire_for_stop)
            closing = asyncio.create_task(_shutdown())
            await asyncio.wait_for(attempted.wait(), 2)
            assert not closing.done()
            assert not server_main.lifecycle_lock.locked()
            assert server_main._ctx is ctx
            ctx.ctrl.disconnect.assert_not_called()
        finally:
            device_operation_lease.release(token)
        await asyncio.wait_for(closing, 2)

    asyncio.run(run())
    ctx.ctrl.disconnect.assert_called_once_with()
    assert server_main._ctx is None
    assert device_operation_lease.owner is None


def test_shutdown_yields_lock_to_start_already_holding_device(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = types.SimpleNamespace(ctrl=Mock())
    monkeypatch.setattr(server_main, '_ctx', None)

    async def run() -> None:
        async with server_main.lifecycle_lock:
            closing = asyncio.create_task(_shutdown())
            await asyncio.sleep(0)
            starting = asyncio.create_task(system.system_start(system.SystemStartRequest()))
            await asyncio.sleep(0)
            assert device_operation_lease.owner == 'api:system-start'
        assert (await asyncio.wait_for(starting, 2)).success
        await asyncio.wait_for(closing, 2)

    with patch('autowsgr.scheduler.launch', return_value=ctx):
        asyncio.run(run())
    ctx.ctrl.disconnect.assert_called_once_with()
    assert server_main._ctx is None
    assert device_operation_lease.owner is None


def test_shutdown_does_not_wait_forever_for_lifecycle_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = types.SimpleNamespace(ctrl=Mock())
    monkeypatch.setattr(server_main, '_ctx', ctx)
    monkeypatch.setattr(system, '_TASK_STOP_TIMEOUT_SECONDS', 0.05)

    async def run() -> None:
        async with server_main.lifecycle_lock:
            await asyncio.wait_for(_shutdown(), 2)
            assert server_main.lifecycle_lock.locked()

    asyncio.run(run())
    ctx.ctrl.disconnect.assert_not_called()
    assert server_main._ctx is ctx


@pytest.mark.parametrize('busy', [False, True])
def test_shutdown_does_not_mask_application_error(
    monkeypatch: pytest.MonkeyPatch, busy: bool
) -> None:
    ctx = types.SimpleNamespace(ctrl=Mock())
    ctx.ctrl.disconnect.side_effect = OSError('disconnect failed')
    monkeypatch.setattr(server_main, '_ctx', ctx)
    if busy:
        monkeypatch.setattr(system, '_TASK_STOP_TIMEOUT_SECONDS', 0.05)

    async def run() -> None:
        async with server_main.lifespan(server_main.app):
            raise ValueError('application error')

    token = device_operation_lease.acquire('api:repair') if busy else None
    try:
        with pytest.raises(ValueError, match='application error'):
            asyncio.run(run())
        assert server_main._ctx is ctx
        if token is not None:
            ctx.ctrl.disconnect.assert_not_called()
            assert device_operation_lease.owner == 'api:repair'
        else:
            ctx.ctrl.disconnect.assert_called_once_with()
            assert device_operation_lease.owner is None
    finally:
        if token is not None:
            device_operation_lease.release(token)


@pytest.mark.parametrize('via_api', [True, False], ids=['system-stop', 'lifespan'])
def test_shutdown_closes_live_scrcpy_stream(monkeypatch: pytest.MonkeyPatch, via_api: bool) -> None:
    """Feed the 16x16 H.264 sample from test_scrcpy_protocol without closing the peer."""
    config = bytes.fromhex('000000016742c00ada7a10000003001000000303c8f1226a0000000168ce0fc8')
    frame = bytes.fromhex('000000016588843a2628000902e0')
    ctrl = ScrcpyController(serial='offline')
    ctx = types.SimpleNamespace(ctrl=ctrl)
    monkeypatch.setattr(server_main, '_ctx', None)
    rx, tx = socket.socketpair()
    control, peer = socket.socketpair()
    with rx, tx, control, peer, patch('autowsgr.scheduler.launch', return_value=ctx):
        rx.settimeout(600)
        ctrl._video_socket = rx
        ctrl._control_socket = control
        ctrl._start_decode_thread()
        reader = ctrl._decode_thread
        assert reader is not None

        async def run() -> None:
            async with server_main.lifespan(server_main.app):
                assert (await system.system_start(system.SystemStartRequest())).success
                if via_api:
                    assert (await system.system_stop()).success
                    assert not reader.is_alive()
                    assert rx.fileno() == control.fileno() == -1

        try:
            for flags, data in [(1 << 62, config), ((1 << 61) | 123, frame)]:
                tx.sendall(struct.pack('>QI', flags, len(data)) + data)
            assert ctrl._frame_ready.wait(10)
            assert ctrl.resolution == (16, 16)
            assert reader.is_alive()
            asyncio.run(run())
            assert not reader.is_alive()
            assert rx.fileno() == control.fileno() == -1
            assert server_main._ctx is None
        finally:
            ctrl.disconnect()
