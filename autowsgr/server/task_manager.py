"""异步任务管理 — 后台执行战斗任务并管理状态。"""

from __future__ import annotations

import asyncio
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from autowsgr.infra.logger import get_logger
from autowsgr.server.device_lease import (
    DeviceOperationLease,
    DeviceOperationToken,
    device_operation_lease,
)
from autowsgr.server.schemas import TaskStatusEnum as TaskStatus
from autowsgr.server.ws_manager import ws_manager


if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine


_log = get_logger('server.task')


@dataclass(frozen=True)
class TaskOutcome:
    """任务执行器的最终结果。

    执行器应当把每轮结果完整返回，并显式表达任务整体是否成功。这样
    ``TaskManager`` 无须根据“executor 是否抛异常”猜测业务结果。
    """

    results: list[dict[str, Any]]
    success: bool
    error: str | None = None
    # 协作停止可能没有执行任何轮次，或留下未成功且无错误信息的中断轮次。
    inferred_failure: bool = False

    @classmethod
    def from_results(
        cls,
        results: list[dict[str, Any]],
        error: str | None = None,
    ) -> TaskOutcome:
        """根据逐轮结果构建任务结果，优先保留显式任务级错误。"""
        if error is not None:
            return cls(results=results, success=False, error=error)

        failed_results = [result for result in results if not result.get('success', False)]
        if failed_results:
            error = next(
                (str(result['error']) for result in failed_results if result.get('error')),
                None,
            )
            return cls(
                results=results,
                success=False,
                error=error or '一个或多个任务轮次失败',
                inferred_failure=error is None,
            )
        if not results:
            return cls(results=[], success=False, error='任务未执行任何轮次', inferred_failure=True)
        return cls(results=results, success=True)


@dataclass
class TaskInfo:
    """任务信息。"""

    task_id: str
    task_type: str
    status: TaskStatus = TaskStatus.IDLE
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    started_at: str | None = None
    finished_at: str | None = None

    # 进度
    current_round: int = 0
    total_rounds: int = 0
    current_node: str | None = None

    # 结果
    results: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    # 控制
    stop_requested: bool = False

    @property
    def active(self) -> bool:
        return self.status in (TaskStatus.RUNNING, TaskStatus.STOPPING)

    def finish(self, outcome: TaskOutcome) -> None:
        """停止请求优先于正常返回，但不能掩盖执行器或单轮报告的错误。"""
        self.results = outcome.results
        self.finished_at = datetime.now(UTC).isoformat()
        if self.stop_requested and (outcome.success or outcome.inferred_failure):
            self.status = TaskStatus.STOPPED
        elif outcome.success:
            self.status = TaskStatus.COMPLETED
        else:
            self.error = outcome.error
            self.status = TaskStatus.FAILED

    @property
    def progress(self) -> dict[str, Any]:
        """返回进度信息。"""
        return {
            'current': self.current_round,
            'total': self.total_rounds,
            'node': self.current_node,
        }

    @property
    def result_summary(self) -> dict[str, Any]:
        """返回结果摘要。"""
        return {
            'total_runs': self.total_rounds,
            'success_runs': len([r for r in self.results if r.get('success', False)]),
            'details': self.results,
        }


class TaskManager:
    """任务管理器。

    管理任务的创建、执行、状态查询和取消。
    所有战斗操作在后台线程执行，避免阻塞事件循环。
    """

    def __init__(self, device_lease: DeviceOperationLease | None = None) -> None:
        self._current_task: TaskInfo | None = None
        self._executor_thread: threading.Thread | None = None
        self._outcome: TaskOutcome | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._device_lease = device_lease or device_operation_lease

    @property
    def current_task(self) -> TaskInfo | None:
        """当前任务。"""
        with self._lock:
            return self._refresh_task_locked()

    def _refresh_task_locked(self) -> TaskInfo | None:
        """查询、停止、启动和通知共用同一终态提交点，只读取已退出线程的结果。"""
        task = self._current_task
        worker = self._executor_thread
        if task is not None and task.active and worker is not None and not worker.is_alive():
            outcome = self._outcome or TaskOutcome(task.results, False, '任务线程异常退出')
            task.finish(outcome)
            # 与进度通知在同一把锁下排队，即使直到线程退出前一刻才收到停止请求。
            self._submit(
                ws_manager.send_task_completed(
                    task_id=task.task_id,
                    status=task.status.value,
                    success=task.status == TaskStatus.COMPLETED,
                    result=task.result_summary,
                    error=task.error,
                )
            )
            _log.info('[Task] 任务完成: {} ({})', task.task_id, task.status.value)
        return task

    @property
    def is_running(self) -> bool:
        """任务运行中或正在停止时均占用执行位置。"""
        with self._lock:
            task = self._refresh_task_locked()
            return task is not None and task.active

    @property
    def stop_event(self) -> threading.Event:
        """任务执行使用的协作式停止信号。"""
        return self._stop_event

    def device_stop_requested(self) -> bool:
        """任务释放设备后，保留的停止信号不能影响下一次单独操作。"""
        if not self._stop_event.is_set():
            return False
        with self._lock:
            task = self._current_task
            return task is not None and self._device_lease.owner == f'task:{task.task_id}'

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """设置事件循环引用，用于从线程中调用 async 函数。"""
        self._loop = loop

    def _submit(self, coro: Coroutine[Any, Any, None]) -> None:
        """只投递到事件循环，不占用任务锁等待网络 I/O。"""
        loop = self._loop
        if loop is None or loop.is_closed():
            coro.close()
            return
        try:
            asyncio.run_coroutine_threadsafe(coro, loop)
        except RuntimeError as error:
            # 回调投递失败不影响已生效的停止请求，客户端仍可通过轮询确认退出。
            coro.close()
            _log.warning('[Task] 事件循环未接收任务回调: {}', error)

    def start_task(
        self,
        task_type: str,
        total_rounds: int,
        executor: Callable[[TaskInfo], TaskOutcome],
    ) -> str:
        """启动新任务。

        Parameters
        ----------
        task_type:
            任务类型标识
        total_rounds:
            总轮次
        executor:
            执行函数，接收 TaskInfo，返回显式任务结果

        Returns
        -------
        str
            任务 ID
        """
        with self._lock:
            current = self._refresh_task_locked()
            if current is not None and current.active:
                raise RuntimeError('已有任务正在运行')

            task_id = f'task_{uuid.uuid4().hex[:8]}'
            lease_token = self._device_lease.acquire(f'task:{task_id}')
            self._current_task = TaskInfo(
                task_id=task_id,
                task_type=task_type,
                status=TaskStatus.RUNNING,
                total_rounds=total_rounds,
                started_at=datetime.now(UTC).isoformat(),
            )
            self._outcome = None
            self._stop_event.clear()

            # 启动后台线程执行
            self._executor_thread = threading.Thread(
                target=self._run_in_thread,
                args=(self._current_task, executor, lease_token),
                daemon=True,
            )
            try:
                self._executor_thread.start()
            except Exception:
                self._current_task = None
                self._executor_thread = None
                self._device_lease.release(lease_token)
                raise

            _log.info('[Task] 启动任务: {} ({})', task_id, task_type)
            return task_id

    def _run_in_thread(
        self,
        task: TaskInfo,
        executor: Callable[[TaskInfo], TaskOutcome],
        lease_token: DeviceOperationToken,
    ) -> None:
        """在后台线程中执行任务。"""
        try:
            self._outcome = executor(task)
        except Exception as e:
            error = str(e) or type(e).__name__
            self._outcome = TaskOutcome(task.results, False, error)
            _log.error('[Task] 任务失败: {} - {}', task.task_id, error)
        finally:
            self._device_lease.release(lease_token)
            self._submit(self._refresh_after_exit(threading.current_thread()))

    async def _refresh_after_exit(self, worker: threading.Thread) -> None:
        """没有客户端轮询时也要在实际退出后提交终态，不能等待下一任务的线程。"""
        if worker.is_alive():
            await asyncio.to_thread(worker.join)
        with self._lock:
            if worker is self._executor_thread:
                self._refresh_task_locked()

    def stop_task(self) -> bool:
        """保留生命周期调用方的布尔返回值。"""
        return self.request_stop() is not None

    def request_stop(self) -> str | None:
        """原子地请求停止并返回对应任务 ID。重复请求不重复发信号或通知。"""
        with self._lock:
            task = self._refresh_task_locked()
            if task is None or not task.active:
                return None

            if task.status == TaskStatus.RUNNING:
                task.stop_requested = True
                task.status = TaskStatus.STOPPING
                self._stop_event.set()
                self._notify_progress(task)
                _log.info('[Task] 请求停止任务: {}', task.task_id)
            return task.task_id

    def wait_for_completion(self, timeout: float | None = None) -> bool:
        """等待当前 worker 实际退出。

        ``stop_task()`` 只发出协作式停止信号。生命周期调用方必须使用本方法
        确认 worker 已结束后，才能释放或替换其持有的 ``GameContext``。
        """
        with self._lock:
            thread = self._executor_thread
        if thread is None:
            return True
        if thread is threading.current_thread():
            return False
        thread.join(timeout=timeout)
        if thread.is_alive():
            return False
        with self._lock:
            self._refresh_task_locked()
        return True

    def update_progress(
        self,
        current_round: int | None = None,
        current_node: str | None = None,
    ) -> None:
        """更新任务进度 (从执行线程调用)。"""
        with self._lock:
            task = self._refresh_task_locked()
            if task is None or not task.active:
                return
            if current_round is not None:
                task.current_round = current_round
            if current_node is not None:
                task.current_node = current_node
            self._notify_progress(task)

    def _notify_progress(self, task: TaskInfo) -> None:
        """在锁内按状态变更顺序投递快照，避免停止后又推送 running。"""
        self._submit(
            ws_manager.send_task_update(
                task_id=task.task_id,
                status=task.status.value,
                progress=task.progress,
            )
        )

    def add_result(self, result: dict[str, Any]) -> None:
        """添加一轮结果 (从执行线程调用)。"""
        with self._lock:
            task = self._refresh_task_locked()
            if task is not None and task.active:
                task.results.append(result)

    def should_stop(self) -> bool:
        """检查是否应该停止 (从执行线程调用)。"""
        task = self.current_task
        return task is None or task.stop_requested

    def get_status(self) -> dict[str, Any]:
        """获取当前任务状态。"""
        with self._lock:
            task = self._refresh_task_locked()
            if task is None:
                return {
                    'task_id': None,
                    'status': TaskStatus.IDLE.value,
                    'progress': None,
                    'result': None,
                }

            return {
                'task_id': task.task_id,
                'status': task.status.value,
                'progress': task.progress if task.active else None,
                'result': None if task.active else task.result_summary,
                'error': task.error,
            }


# 全局单例
task_manager = TaskManager()
