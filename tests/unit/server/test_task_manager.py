"""Task manager outcome contract tests."""

from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING, Any

import pytest

from autowsgr.server import task_manager as task_manager_module
from autowsgr.server.device_lease import DeviceOperationBusyError, DeviceOperationLease
from autowsgr.server.task_manager import (
    TaskInfo,
    TaskManager,
    TaskOutcome,
    TaskStatus,
)


if TYPE_CHECKING:
    from collections.abc import Callable


def test_failed_round_marks_task_failed_and_preserves_details() -> None:
    """A handled round failure must not be broadcast as task success."""
    manager = TaskManager()
    failed_round = {'round': 1, 'success': False, 'error': 'fleet change failed'}

    manager.start_task(
        task_type='normal_fight',
        total_rounds=1,
        executor=lambda _task: TaskOutcome.from_results([failed_round]),
    )
    assert manager.wait_for_completion(5)

    assert manager.current_task is not None
    assert manager.current_task.status is TaskStatus.FAILED
    assert manager.current_task.results == [failed_round]
    assert manager.current_task.error == 'fleet change failed'
    assert manager.get_status()['result'] == {
        'total_runs': 1,
        'success_runs': 0,
        'details': [failed_round],
    }


def test_successful_rounds_mark_task_completed() -> None:
    """A task completes only when every returned round succeeded."""
    manager = TaskManager()
    results = [
        {'round': 1, 'success': True},
        {'round': 2, 'success': True},
    ]

    manager.start_task(
        task_type='normal_fight',
        total_rounds=2,
        executor=lambda _task: TaskOutcome.from_results(results),
    )
    assert manager.wait_for_completion(5)

    assert manager.current_task is not None
    assert manager.current_task.status is TaskStatus.COMPLETED
    assert manager.current_task.error is None
    assert manager.get_status()['result'] == {
        'total_runs': 2,
        'success_runs': 2,
        'details': results,
    }


def test_empty_outcome_is_not_synthetic_success() -> None:
    """Returning no rounds without a stop request is an execution failure."""
    manager = TaskManager()

    manager.start_task(
        task_type='normal_fight',
        total_rounds=1,
        executor=lambda _task: TaskOutcome.from_results([]),
    )
    assert manager.wait_for_completion(5)

    assert manager.current_task is not None
    assert manager.current_task.status is TaskStatus.FAILED
    assert manager.current_task.error == '任务未执行任何轮次'


def test_explicit_task_error_overrides_failed_round_error() -> None:
    """An aggregate failure reason must outrank an incidental round error."""
    failed_round = {'round': 1, 'success': False, 'error': 'low-level OCR failure'}

    outcome = TaskOutcome.from_results(
        [failed_round],
        error='决战异常退出',
    )

    assert outcome.results == [failed_round]
    assert outcome.success is False
    assert outcome.error == '决战异常退出'


def test_failed_round_error_is_inferred_without_explicit_task_error() -> None:
    """Existing callers retain first-specific-round error inference."""
    results = [
        {'round': 1, 'success': False},
        {'round': 2, 'success': False, 'error': 'fleet change failed'},
    ]

    outcome = TaskOutcome.from_results(results)

    assert outcome.success is False
    assert outcome.error == 'fleet change failed'


def test_explicit_task_error_explains_empty_result_failure() -> None:
    """An executor can explain why it terminated before producing a round."""
    outcome = TaskOutcome.from_results([], error='决战初始化失败')

    assert outcome.results == []
    assert outcome.success is False
    assert outcome.error == '决战初始化失败'


def test_stop_event_is_exposed_as_read_only_execution_token() -> None:
    """Callers can inject cancellation without reaching into private manager state."""
    manager = TaskManager()

    token = manager.stop_event
    assert not token.is_set()
    token.set()
    assert manager.stop_event.is_set()
    with pytest.raises(AttributeError):
        manager.stop_event = threading.Event()  # ty: ignore[invalid-assignment]  # 验证信号可设置但不可替换


def test_wait_for_completion_does_not_acknowledge_a_running_worker() -> None:
    """Shutdown callers can distinguish a stop request from actual worker termination."""
    manager = TaskManager(DeviceOperationLease())
    worker_started = threading.Event()
    release_worker = threading.Event()

    def executor(_task: object) -> TaskOutcome:
        worker_started.set()
        assert release_worker.wait(timeout=10)
        return TaskOutcome.from_results([{'round': 1, 'success': True}])

    task_id = manager.start_task(task_type='normal_fight', total_rounds=1, executor=executor)
    try:
        assert worker_started.wait(timeout=5)
        assert manager.stop_task() is True
        assert manager.request_stop() == task_id
        assert manager.is_running
        assert manager.should_stop()
        assert manager.stop_event.is_set()
        assert manager.wait_for_completion(timeout=0) is False
        assert manager.current_task is not None
        assert manager.current_task.status is TaskStatus.STOPPING
        assert manager.current_task.finished_at is None
        with pytest.raises(RuntimeError, match='已有任务'):
            manager.start_task('another', 1, executor)
    finally:
        release_worker.set()
        assert manager.wait_for_completion(timeout=5) is True

    assert manager.current_task is not None
    assert manager.current_task.status is TaskStatus.STOPPED
    assert manager.current_task.finished_at is not None
    assert not manager.is_running
    assert manager.stop_task() is False

    def next_task(_task: object) -> TaskOutcome:
        assert not manager.stop_event.is_set()
        assert not manager.should_stop()
        return TaskOutcome.from_results([{'round': 1, 'success': True}])

    manager.start_task('exercise', 1, next_task)
    assert manager.wait_for_completion(5)
    assert manager.get_status()['status'] == 'completed'


def test_task_owns_device_until_worker_exits() -> None:
    """A second task cannot start until the active worker releases the device."""
    lease = DeviceOperationLease()
    first_manager = TaskManager(device_lease=lease)
    second_manager = TaskManager(device_lease=lease)
    worker_started = threading.Event()
    release_worker = threading.Event()

    def blocking_executor(_task: object) -> TaskOutcome:
        worker_started.set()
        release_worker.wait(timeout=1)
        return TaskOutcome.from_results([{'round': 1, 'success': True}])

    first_manager.start_task(
        task_type='normal_fight',
        total_rounds=1,
        executor=blocking_executor,
    )
    assert worker_started.wait(timeout=1)

    with pytest.raises(DeviceOperationBusyError):
        second_manager.start_task(
            task_type='exercise',
            total_rounds=1,
            executor=lambda _task: TaskOutcome.from_results(
                [{'round': 1, 'success': True}],
            ),
        )

    assert second_manager.current_task is None

    release_worker.set()
    assert first_manager.wait_for_completion(timeout=1) is True

    second_manager.start_task(
        task_type='exercise',
        total_rounds=1,
        executor=lambda _task: TaskOutcome.from_results(
            [{'round': 1, 'success': True}],
        ),
    )
    assert second_manager.wait_for_completion(timeout=1) is True


@pytest.mark.parametrize(
    'executor',
    [
        lambda _task: TaskOutcome(results=[], success=False, error='failed'),
        lambda _task: (_ for _ in ()).throw(RuntimeError('crashed')),
    ],
)
def test_task_releases_device_after_failure(executor: Callable[[object], TaskOutcome]) -> None:
    """Failed outcomes and unexpected exceptions both release ownership."""
    lease = DeviceOperationLease()
    manager = TaskManager(device_lease=lease)

    manager.start_task(
        task_type='normal_fight',
        total_rounds=1,
        executor=executor,
    )
    assert manager.wait_for_completion(timeout=1) is True

    token = lease.acquire('next-operation')
    lease.release(token)


def test_stop_request_does_not_release_device_before_worker_exit() -> None:
    """Cooperative cancellation retains ownership while code still runs."""
    lease = DeviceOperationLease()
    manager = TaskManager(device_lease=lease)
    worker_started = threading.Event()
    release_worker = threading.Event()

    def executor(_task: object) -> TaskOutcome:
        worker_started.set()
        release_worker.wait(timeout=1)
        return TaskOutcome.from_results([{'round': 1, 'success': True}])

    manager.start_task(task_type='normal_fight', total_rounds=1, executor=executor)
    assert worker_started.wait(timeout=1)
    assert manager.stop_task() is True

    with pytest.raises(DeviceOperationBusyError):
        lease.acquire('next-operation')

    release_worker.set()
    assert manager.wait_for_completion(timeout=1) is True
    token = lease.acquire('next-operation')
    lease.release(token)


def test_thread_start_failure_rolls_back_task_and_device(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failure to launch the worker cannot publish a task or leak ownership."""
    lease = DeviceOperationLease()
    manager = TaskManager(device_lease=lease)

    def fail_start(_thread: threading.Thread) -> None:
        raise RuntimeError('thread failed')

    monkeypatch.setattr(threading.Thread, 'start', fail_start)

    with pytest.raises(RuntimeError, match='thread failed'):
        manager.start_task(
            task_type='normal_fight',
            total_rounds=1,
            executor=lambda _task: TaskOutcome.from_results([]),
        )

    assert manager.current_task is None
    assert lease.owner is None


@pytest.mark.parametrize(
    ('outcome', 'status', 'error'),
    [
        (
            TaskOutcome.from_results(
                [{'round': 1, 'success': True}, {'round': 2, 'success': True}]
            ),
            'stopped',
            None,
        ),
        (TaskOutcome.from_results([]), 'stopped', None),
        (TaskOutcome.from_results([{'round': 1, 'success': False}]), 'stopped', None),
        (
            TaskOutcome.from_results([{'round': 1, 'success': False, 'error': 'round failed'}]),
            'failed',
            'round failed',
        ),
        (TaskOutcome.from_results([], error='task failed'), 'failed', 'task failed'),
        (RuntimeError('crashed'), 'failed', 'crashed'),
        (TimeoutError(), 'failed', 'TimeoutError'),
    ],
)
def test_stopping_progress_and_final_notification_match_polling(
    monkeypatch: pytest.MonkeyPatch,
    outcome: TaskOutcome | Exception,
    status: str,
    error: str | None,
) -> None:
    """Only the first stop emits a transition. Late progress and failures keep their meaning."""
    manager = TaskManager(DeviceOperationLease())
    ready = threading.Event()
    release = threading.Event()
    messages: list[dict[str, Any]] = []
    partial = {'round': 1, 'success': True}

    def execute(_task: TaskInfo) -> TaskOutcome:
        manager.update_progress(current_node='A')
        if isinstance(outcome, Exception):
            manager.add_result(partial)
        ready.set()
        assert release.wait(10)
        manager.update_progress(current_node='B')
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def scenario() -> str:
        stopping = asyncio.Event()
        completed = asyncio.Event()

        async def record(message: dict[str, Any]) -> None:
            messages.append(message)
            if message['type'] == 'task_completed':
                completed.set()
            elif message['status'] == 'stopping':
                stopping.set()

        monkeypatch.setattr(task_manager_module.ws_manager, 'broadcast', record)
        manager.set_loop(asyncio.get_running_loop())
        task_id = manager.start_task('normal_fight', 3, execute)
        try:
            assert await asyncio.to_thread(ready.wait, 5)
            requests = [asyncio.to_thread(manager.request_stop) for _ in range(4)]
            assert await asyncio.gather(*requests) == [task_id] * 4
            await asyncio.wait_for(stopping.wait(), 5)
            assert not completed.is_set()
            snapshot = manager.get_status()
            assert snapshot['status'] == 'stopping'
            assert snapshot['progress'] == {'current': 0, 'total': 3, 'node': 'A'}
            assert snapshot['result'] is None
            release.set()
            # 无需客户端轮询或主动 join，仍会在真正退出后收到完成通知。
            await asyncio.wait_for(completed.wait(), 5)
            assert manager.wait_for_completion(0)
        finally:
            release.set()
            assert await asyncio.to_thread(manager.wait_for_completion, 5)
        return task_id

    task_id = asyncio.run(scenario())
    initial, stopping, late_progress, completed = messages
    assert initial == {
        'type': 'task_update',
        'task_id': task_id,
        'status': 'running',
        'progress': {'current': 0, 'total': 3, 'node': 'A'},
    }
    assert stopping == {**initial, 'status': 'stopping'}
    assert late_progress == {**stopping, 'progress': {'current': 0, 'total': 3, 'node': 'B'}}
    details = [partial] if isinstance(outcome, Exception) else outcome.results
    result = {
        'total_runs': 3,
        'success_runs': sum(row['success'] for row in details),
        'details': details,
    }
    assert manager.get_status() == {
        'task_id': task_id,
        'status': status,
        'progress': None,
        'result': result,
        'error': error,
    }
    assert completed == {
        'type': 'task_completed',
        'task_id': task_id,
        'status': status,
        'success': False,
        'result': result,
        'error': error,
    }


@pytest.mark.parametrize('observe_before_stop', [False, True])
def test_stop_at_worker_exit_preserves_notification_order(
    monkeypatch: pytest.MonkeyPatch,
    observe_before_stop: bool,
) -> None:
    """执行器已返回但线程还没退出。事件循环先后处理退出回调，通知顺序应相同。"""
    manager = TaskManager(DeviceOperationLease())
    returning = threading.Event()
    release = threading.Event()
    run = manager._run_in_thread
    delivered = asyncio.Event()
    messages: list[tuple[str, str]] = []

    def delay_return(*args: Any) -> None:
        run(*args)
        returning.set()
        assert release.wait(10)

    async def record(message: dict[str, Any]) -> None:
        messages.append((message['task_id'], message['status']))
        if len(messages) == 3:
            delivered.set()

    def execute(_task: TaskInfo) -> TaskOutcome:
        return TaskOutcome.from_results([{'round': 1, 'success': True}])

    monkeypatch.setattr(task_manager_module.ws_manager, 'broadcast', record)
    with asyncio.Runner() as runner:
        manager.set_loop(runner.get_loop())
        with monkeypatch.context() as patch:
            patch.setattr(manager, '_run_in_thread', delay_return)
            first = manager.start_task('exercise', 1, execute)
            try:
                assert returning.wait(5)
                if observe_before_stop:
                    # 先处理已投递的退出回调。等待还在收尾的线程不能阻塞事件循环。
                    runner.run(asyncio.sleep(0))
                    assert messages == []
                assert manager.request_stop() == first
                assert manager.get_status()['status'] == 'stopping'
                assert not manager.wait_for_completion(0)
                with pytest.raises(RuntimeError, match='已有任务'):
                    manager.start_task('exercise', 1, execute)
            finally:
                release.set()
                assert manager.wait_for_completion(5)

        second = manager.start_task('exercise', 1, execute)
        assert manager.wait_for_completion(5)
        runner.run(asyncio.wait_for(delivered.wait(), 5))

    assert messages == [(first, 'stopping'), (first, 'stopped'), (second, 'completed')]


@pytest.mark.parametrize('failed', [False, True])
def test_stop_does_not_overwrite_an_exited_worker(failed: bool) -> None:
    """A stop arriving before the first status read still observes an already finished worker."""
    manager = TaskManager(DeviceOperationLease())

    def execute(_task: TaskInfo) -> TaskOutcome:
        if failed:
            raise RuntimeError('crashed')
        return TaskOutcome.from_results([{'round': 1, 'success': True}])

    manager.start_task('exercise', 1, execute)
    worker = manager._executor_thread
    assert worker is not None
    worker.join(5)
    assert not worker.is_alive()
    assert manager.request_stop() is None
    assert not manager.stop_event.is_set()
    status = manager.get_status()
    assert status['status'] == ('failed' if failed else 'completed')
    assert status['error'] == ('crashed' if failed else None)


def test_idle_status_and_stop_without_worker() -> None:
    manager = TaskManager()
    assert manager.get_status() == {
        'task_id': None,
        'status': 'idle',
        'progress': None,
        'result': None,
    }
    assert manager.stop_task() is False
    assert manager.should_stop() is True
    assert manager.wait_for_completion(0)


@pytest.mark.parametrize('closed', [True, False])
def test_notification_submission_failure_does_not_block_stop_or_change_outcome(
    monkeypatch: pytest.MonkeyPatch, closed: bool
) -> None:
    """即使通知投递失败，已经发出的停止信号仍然有效，查询仍能确认终态。"""
    manager = TaskManager(DeviceOperationLease())

    def execute(_task: TaskInfo) -> TaskOutcome:
        assert not manager.wait_for_completion(0)
        assert manager.stop_event.wait(5)
        return TaskOutcome.from_results([])

    def reject(*_args: object) -> None:
        raise RuntimeError('无法提交回调')

    loop = asyncio.new_event_loop()
    manager.set_loop(loop)
    try:
        if closed:
            loop.close()
        else:
            monkeypatch.setattr(loop, 'call_soon_threadsafe', reject)
        manager.start_task('exercise', 1, execute)
        assert manager.stop_task()
        assert manager.wait_for_completion(5)
        assert manager.get_status()['status'] == 'stopped'
    finally:
        loop.close()


def test_running_task_progress_is_replaced_by_final_result() -> None:
    manager = TaskManager()
    ready = threading.Event()
    release = threading.Event()
    detail = {'round': 1, 'success': True}

    def execute(task: TaskInfo) -> TaskOutcome:
        manager.update_progress(current_round=1, current_node='A')
        manager.add_result(detail)
        ready.set()
        assert release.wait(5)
        return TaskOutcome.from_results(task.results)

    task_id = manager.start_task('normal_fight', 2, execute)
    try:
        assert ready.wait(5)
        status = manager.get_status()
        assert status['task_id'] == task_id
        assert status['status'] == 'running'
        assert status['progress'] == {'current': 1, 'total': 2, 'node': 'A'}
        assert status['result'] is None
        assert not manager.should_stop()
        with pytest.raises(RuntimeError, match='已有任务'):
            manager.start_task('another', 1, execute)
    finally:
        release.set()
        assert manager.wait_for_completion(5)
    status = manager.get_status()
    assert status['status'] == 'completed'
    assert status['progress'] is None
    assert status['result'] == {'total_runs': 2, 'success_runs': 1, 'details': [detail]}
    manager.update_progress(2, 'B')
    manager.add_result({'round': 2, 'success': False})
    assert manager.get_status()['result']['details'] == [detail]
