"""Request cancellation must not let another route take a live worker's device."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from adbutils.errors import AdbError
from fastapi import HTTPException

from autowsgr.server import device_lease, main
from autowsgr.server.device_lease import (
    DeviceOperationBusyError,
    DeviceOperationToken,
    device_operation_lease,
)
from autowsgr.server.routes import ops, system
from autowsgr.server.task_manager import TaskManager


async def _cancel_request(request: asyncio.Task[object], started: threading.Event) -> None:
    assert await asyncio.to_thread(started.wait, 2)
    request.cancel()
    await asyncio.sleep(0)
    request.cancel()
    done, _ = await asyncio.wait({request}, timeout=2)
    assert request in done
    with pytest.raises(asyncio.CancelledError):
        await request


async def _check_exclusion(owner: str) -> None:
    assert device_operation_lease.owner == owner
    with pytest.raises(HTTPException) as conflict:
        await system.system_start(system.SystemStartRequest(config_path='offline.yaml'))
    assert conflict.value.status_code == 409
    assert owner in conflict.value.detail
    with pytest.raises(DeviceOperationBusyError):
        device_operation_lease.acquire('task:other')


@pytest.mark.parametrize('fail', [False, True], ids=['success', 'failure'])
def test_cancelled_expedition_rejects_repeated_stop_until_worker_exits(
    monkeypatch: pytest.MonkeyPatch, fail: bool
) -> None:
    ctx = SimpleNamespace(ctrl=Mock())
    started = threading.Event()
    finish = threading.Event()
    released = asyncio.Event()
    release = device_operation_lease.release

    def notify_release(token: DeviceOperationToken) -> None:
        release(token)
        released.set()

    def collect(context: object) -> int:
        assert context is ctx
        started.set()
        assert finish.wait(5)
        if fail:
            raise RuntimeError('expedition failed')
        return 1

    monkeypatch.setattr(device_operation_lease, 'release', notify_release)
    monkeypatch.setattr(main, '_ctx', ctx)
    monkeypatch.setattr(main, 'lifecycle_lock', asyncio.Lock())
    monkeypatch.setattr(system, 'task_manager', TaskManager())
    monkeypatch.setattr('autowsgr.ops.expedition.collect_expedition', collect)

    async def run() -> None:
        request = asyncio.create_task(ops.expedition_check())
        try:
            await _cancel_request(request, started)
            await _check_exclusion('api:expedition-check')
            for _ in range(2):
                with pytest.raises(HTTPException) as conflict:
                    await system.system_stop()
                assert conflict.value.status_code == 409
                assert main._ctx is ctx
        finally:
            finish.set()

        await asyncio.wait_for(released.wait(), timeout=2)
        assert device_operation_lease.owner is None
        assert (await system.system_stop()).success
        assert main._ctx is None

    asyncio.run(run())


def test_cancelled_reward_disconnect_logs_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    finish = threading.Event()
    log = Mock()

    def collect(_context: object) -> None:
        started.set()
        assert finish.wait(5)
        raise AdbError('closed')

    monkeypatch.setattr(main, '_ctx', object())
    monkeypatch.setattr('autowsgr.ops.collect_rewards', collect)
    monkeypatch.setattr(ops, '_log', log)
    monkeypatch.setattr(device_lease, '_log', log)

    async def run() -> None:
        request = asyncio.create_task(ops.reward_collect())
        try:
            await _cancel_request(request, started)
            assert device_operation_lease.owner == 'api:reward-collect'
            (operation,) = device_lease._detached_operations
        finally:
            finish.set()
        await asyncio.wait({operation}, timeout=2)
        assert device_operation_lease.owner is None
        assert operation not in device_lease._detached_operations

    asyncio.run(run())
    log.warning.assert_called_once()
    log.opt.assert_not_called()


@pytest.mark.parametrize('fail', [False, True], ids=['success', 'failure'])
def test_cancelled_launch_keeps_device_and_serializes_stop(
    monkeypatch: pytest.MonkeyPatch, fail: bool
) -> None:
    ctx = SimpleNamespace(ctrl=Mock())
    started = threading.Event()
    finish = threading.Event()

    def launch(*, config_path: str) -> object:
        assert config_path == 'offline.yaml'
        started.set()
        assert finish.wait(5)
        if fail:
            raise RuntimeError('launch failed')
        return ctx

    monkeypatch.setattr(main, '_ctx', None)
    monkeypatch.setattr(main, 'lifecycle_lock', asyncio.Lock())
    monkeypatch.setattr(system, 'task_manager', TaskManager())
    monkeypatch.setattr('autowsgr.scheduler.launch', launch)

    async def run() -> None:
        request = asyncio.create_task(
            system.system_start(system.SystemStartRequest(config_path='offline.yaml'))
        )
        # A stop submitted immediately after start must not overtake it.
        stop = asyncio.create_task(system.system_stop())
        try:
            await _cancel_request(request, started)
            await _check_exclusion('api:system-start')
            with pytest.raises(HTTPException) as conflict:
                await ops.expedition_check()
            assert conflict.value.status_code == 409
            repeated_stop = asyncio.create_task(system.system_stop())
            await asyncio.sleep(0)
            assert not stop.done()
            assert not repeated_stop.done()
            assert main._ctx is None
        finally:
            finish.set()

        first, second = await asyncio.wait_for(asyncio.gather(stop, repeated_stop), timeout=2)
        assert first.success
        assert second.success
        assert first.message == ('系统未运行' if fail else '系统已停止')
        assert second.message == '系统未运行'
        assert main._ctx is None
        assert device_operation_lease.owner is None

    asyncio.run(run())
