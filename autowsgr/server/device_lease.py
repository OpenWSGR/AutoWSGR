"""Exclusive ownership for operations that drive the shared emulator."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from functools import wraps
from typing import TYPE_CHECKING, Any

from autowsgr.infra.logger import get_logger


if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine


class DeviceOperationBusyError(RuntimeError):
    """Raised when another operation already owns the shared device."""


@dataclass(frozen=True)
class DeviceOperationToken:
    """Opaque ownership token used for compare-and-release semantics."""

    owner: str
    identity: object


class DeviceOperationLease:
    """A non-blocking, token-owned lease for the shared emulator."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._token: DeviceOperationToken | None = None

    def acquire(self, owner: str) -> DeviceOperationToken:
        """Acquire ownership immediately or report that the device is busy."""
        with self._lock:
            if self._token is not None:
                raise DeviceOperationBusyError(f'设备正由 {self._token.owner} 使用')
            token = DeviceOperationToken(owner=owner, identity=object())
            self._token = token
            return token

    def release(self, token: DeviceOperationToken) -> None:
        """Release ownership only when the exact active token is supplied."""
        with self._lock:
            if self._token is token:
                self._token = None

    @property
    def owner(self) -> str | None:
        """Return the current owner for status and diagnostics."""
        with self._lock:
            return self._token.owner if self._token is not None else None


device_operation_lease = DeviceOperationLease()
_detached_operations: set[asyncio.Task[Any]] = set()
_log = get_logger('server')


def _finish_detached_operation(operation: asyncio.Task[Any]) -> None:
    """Observe failures that can no longer reach the cancelled request."""
    _detached_operations.discard(operation)
    if not operation.cancelled() and (error := operation.exception()) is not None:
        _log.opt(exception=error).error('请求取消后设备操作 {} 失败', operation.get_name())


def exclusive_device_operation(
    owner: str,
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Coroutine[Any, Any, Any]]]:
    """Hold the lease until the handler exits and reject competing requests with HTTP 409."""
    from fastapi import HTTPException

    def decorator(
        handler: Callable[..., Awaitable[Any]],
    ) -> Callable[..., Coroutine[Any, Any, Any]]:
        async def run_operation(*args: Any, **kwargs: Any) -> Any:
            try:
                token = device_operation_lease.acquire(owner)
            except DeviceOperationBusyError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            try:
                return await handler(*args, **kwargs)
            finally:
                device_operation_lease.release(token)

        @wraps(handler)
        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            # Start inline so a concurrent stop cannot overtake system_start
            # before it acquires the lifecycle lock.
            operation = asyncio.eager_task_factory(
                asyncio.get_running_loop(), run_operation(*args, **kwargs), name=owner
            )
            try:
                # Cancelling a request cannot stop a running to_thread worker.
                # Keep the handler and its lease together until it exits.
                return await asyncio.shield(operation)
            except asyncio.CancelledError:
                # The event loop only keeps weak references to tasks.
                _detached_operations.add(operation)
                operation.add_done_callback(_finish_detached_operation)
                raise

        return wrapped

    return decorator
