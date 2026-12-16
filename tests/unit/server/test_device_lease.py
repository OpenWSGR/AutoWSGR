"""Shared emulator ownership tests."""

from __future__ import annotations

import asyncio
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from autowsgr.server.device_lease import (
    DeviceOperationLease,
    exclusive_device_operation,
)


def test_stale_token_cannot_release_new_owner() -> None:
    """Only the exact current owner can release the device."""
    lease = DeviceOperationLease()
    first = lease.acquire('first')
    lease.release(first)
    second = lease.acquire('second')

    lease.release(first)

    assert lease.owner == 'second'
    lease.release(second)
    assert lease.owner is None


def test_http_device_operation_rejects_busy_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Device-driving HTTP operations return 409 instead of waiting."""
    lease = DeviceOperationLease()
    monkeypatch.setattr(
        'autowsgr.server.device_lease.device_operation_lease',
        lease,
    )
    active = lease.acquire('task:active')
    called = False

    @exclusive_device_operation('api:test')
    async def operation() -> None:
        nonlocal called
        called = True

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(operation())

    assert exc_info.value.status_code == 409
    assert called is False
    lease.release(active)


def test_http_device_operation_releases_after_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An operation exception cannot leak device ownership."""
    lease = DeviceOperationLease()
    monkeypatch.setattr(
        'autowsgr.server.device_lease.device_operation_lease',
        lease,
    )

    @exclusive_device_operation('api:test')
    async def operation() -> None:
        raise RuntimeError('failed')

    with pytest.raises(RuntimeError, match='failed'):
        asyncio.run(operation())

    assert lease.owner is None


def test_cancel_before_start_does_not_claim_device(monkeypatch: pytest.MonkeyPatch) -> None:
    lease = DeviceOperationLease()
    monkeypatch.setattr('autowsgr.server.device_lease.device_operation_lease', lease)
    calls = []

    @exclusive_device_operation('api:test')
    async def operation() -> int:
        calls.append(lease.owner)
        return 42

    async def run() -> None:
        request = asyncio.create_task(operation())
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        assert calls == []
        assert lease.owner is None
        assert await operation() == 42
        assert calls == ['api:test']
        assert lease.owner is None

    asyncio.run(run())


@pytest.mark.parametrize('failure_type', [RuntimeError, asyncio.CancelledError])
def test_cancelled_request_keeps_lease_through_handler_cleanup(
    monkeypatch: pytest.MonkeyPatch, failure_type: type[BaseException]
) -> None:
    lease = DeviceOperationLease()
    failure = failure_type('failed')
    logger = Mock()
    monkeypatch.setattr('autowsgr.server.device_lease.device_operation_lease', lease)
    monkeypatch.setattr('autowsgr.server.device_lease._log', logger)
    cleaning = asyncio.Event()
    finish = asyncio.Event()
    cleaned = asyncio.Event()

    @exclusive_device_operation('api:test')
    async def operation() -> None:
        try:
            raise failure
        finally:
            cleaning.set()
            await finish.wait()
            cleaned.set()

    async def run() -> None:
        async with asyncio.timeout(2):
            request = asyncio.create_task(operation())
            await cleaning.wait()
            request.cancel()
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert lease.owner == 'api:test'
            assert not cleaned.is_set()
            finish.set()
            await cleaned.wait()
            assert lease.owner is None

    asyncio.run(run())
    if isinstance(failure, asyncio.CancelledError):
        logger.opt.assert_not_called()
    else:
        logger.opt.assert_called_once_with(exception=failure)
