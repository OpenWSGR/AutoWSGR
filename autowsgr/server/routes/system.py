"""系统管理路由 — /api/system/*"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from autowsgr.infra.local_path import resolve_local_path
from autowsgr.infra.logger import get_logger
from autowsgr.server import main as _main
from autowsgr.server.device_lease import (
    DeviceOperationBusyError,
    device_operation_lease,
    exclusive_device_operation,
)
from autowsgr.server.schemas import ApiResponse
from autowsgr.server.task_manager import task_manager


_log = get_logger('server')

router = APIRouter(prefix='/api/system', tags=['system'])
_TASK_STOP_TIMEOUT_SECONDS = 30.0
_DEVICE_RETRY_SECONDS = 0.05


class SystemStartRequest(BaseModel):
    """系统启动请求。"""

    config_path: str | None = None


def _server_config_path(value: str) -> str:
    """HTTP 请求只能选择服务端信任的配置。GUI 的用户目录与后端工作目录不同。"""
    path = resolve_local_path(value)
    if path.suffix.lower() not in ('.yaml', '.yml'):
        raise ValueError('服务配置需要 YAML 文件')
    cwd = Path.cwd().resolve()
    if path.is_relative_to(cwd):
        return str(path if Path(value).is_absolute() else path.relative_to(cwd))
    extra = os.environ.get('AUTOWSGR_CONFIG_DIR')
    if extra and path.is_relative_to(resolve_local_path(extra)):
        return str(path)
    if sys.platform == 'darwin':
        data = Path.home() / 'Library' / 'Application Support'
    else:
        data = Path(os.environ.get('APPDATA') or Path.home() / '.config')
    # Electron 开发版和打包版的目录名可能不同。只放行 GUI 自己保存的配置文件。
    if any(path == data / name / 'usersettings.yaml' for name in ('wsgrgui', 'AutoWSGR-GUI')):
        return str(path)
    raise ValueError('配置文件不在服务工作目录或允许的配置目录内')


@router.post('/start', response_model=ApiResponse)
@exclusive_device_operation('api:system-start')
async def system_start(request: SystemStartRequest) -> ApiResponse:
    """启动系统 (连接模拟器、启动游戏)。"""
    async with _main.lifecycle_lock:
        if _main._ctx is not None:
            return ApiResponse(success=True, message='系统已启动')

        try:
            from autowsgr.scheduler import launch

            config_path = _server_config_path(request.config_path or 'usersettings.yaml')
            _log.info('[System] 正在启动, 配置: {}', config_path)
            _main._ctx = await asyncio.to_thread(launch, config_path=config_path)
            _log.info('[System] 启动成功')

            return ApiResponse(success=True, message='系统启动成功')

        except Exception as e:
            _log.error('[System] 启动失败: {}', e)
            return ApiResponse(success=False, error=str(e))


async def _disconnect_context() -> None:
    """在生命周期锁和设备租约内断开，成功后才清空上下文。"""
    from autowsgr.scheduler.launcher import disconnect_controller

    # disconnect 可能等待解码线程退出。请求取消不能中止线程，也不能提前交还设备。
    future = asyncio.get_running_loop().run_in_executor(
        None, disconnect_controller, _main._ctx.ctrl
    )
    cancelled = None
    while not future.done():
        try:
            await asyncio.shield(future)
        except asyncio.CancelledError as exc:
            cancelled = exc

    disconnected = future.result()
    if disconnected:
        _main._ctx = None
    if cancelled is not None:
        raise cancelled
    if not disconnected:
        raise RuntimeError('断开模拟器连接失败，已保留系统上下文，请重试')


async def _stop_worker(deadline: float | None) -> None:
    if task_manager.is_running:
        task_manager.stop_task()

    # 任务状态已终结时，执行线程仍可能在收尾。
    timeout = _TASK_STOP_TIMEOUT_SECONDS
    if deadline is not None:
        timeout = max(0.0, deadline - asyncio.get_running_loop().time())
    if not await asyncio.to_thread(task_manager.wait_for_completion, timeout):
        raise TimeoutError('任务未在超时前停止，系统上下文仍保持活动状态')


async def _shutdown_once(wait: asyncio.Timeout | None = None) -> bool:
    async with _main.lifecycle_lock:
        if _main._ctx is not None:
            await _stop_worker(wait.when() if wait is not None else None)
        elif wait is None:
            return False

        # 服务退出时即使尚无上下文，也要检查是否有已取得设备、等待发布上下文的启动操作。
        lease_token = device_operation_lease.acquire('api:system-stop')
        try:
            if _main._ctx is None:
                return False
            if wait is not None:
                # 限时等待的是设备空闲。已开始的断开操作必须执行完毕。
                wait.reschedule(None)
            await _disconnect_context()
        finally:
            device_operation_lease.release(lease_token)
        _log.info('[System] 系统已停止')
        return True


async def shutdown_system(*, wait_for_device: bool = False) -> bool:
    """停止任务并回收上下文。仅服务退出时限时等待其他设备操作。"""
    if not wait_for_device:
        return await _shutdown_once()

    async with asyncio.timeout(_TASK_STOP_TIMEOUT_SECONDS) as wait:
        while True:
            try:
                return await _shutdown_once(wait)
            except DeviceOperationBusyError:
                # system_start 先取得设备，再取生命周期锁。必须在锁外等它完成。
                await asyncio.sleep(_DEVICE_RETRY_SECONDS)


@router.post('/stop', response_model=ApiResponse)
async def system_stop() -> ApiResponse:
    """停止系统。"""
    try:
        stopped = await shutdown_system()
    except DeviceOperationBusyError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except Exception as error:
        _log.error('[System] 停止失败: {}', error)
        return ApiResponse(success=False, error=str(error))
    return ApiResponse(success=True, message='系统已停止' if stopped else '系统未运行')


@router.get('/status', response_model=ApiResponse)
async def system_status() -> ApiResponse:
    """获取系统状态。"""
    return ApiResponse(
        success=True,
        data={
            'status': task_manager.current_task.status.value
            if task_manager.current_task
            else 'idle',
            'emulator_connected': _main._ctx is not None,
            'game_running': _main._ctx is not None,
            'current_task': task_manager.current_task.task_id
            if task_manager.current_task
            else None,
        },
    )


@router.get('/emulator/devices', response_model=ApiResponse)
async def emulator_devices() -> ApiResponse:
    """查询 ADB 设备列表，用于检查模拟器运行状态。

    会先对已知 TCP serial（MuMu 等）执行 adb connect，再列出设备。
    """
    try:
        from autowsgr.emulator.detector import connect_and_list_devices

        devices = await asyncio.to_thread(connect_and_list_devices)
        return ApiResponse(
            success=True,
            data=[{'serial': s, 'status': st} for s, st in devices],
        )
    except Exception as e:
        _log.warning('[System] ADB 设备查询失败: {}', e)
        return ApiResponse(success=False, error=str(e))
