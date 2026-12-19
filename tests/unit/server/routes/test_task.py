"""测试 autowsgr.server.routes.task."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from autowsgr import ops
from autowsgr.combat import CombatResult
from autowsgr.server.device_lease import DeviceOperationLease
from autowsgr.server.routes import health, system, task
from autowsgr.server.routes.task import (
    _start_normal_fight,
    task_start,
)
from autowsgr.server.schemas import (
    CombatPlanRequest,
    NormalFightRequest,
    TaskType,
)
from autowsgr.server.task_manager import TaskManager
from autowsgr.types import ConditionFlag


if TYPE_CHECKING:
    from fastapi.testclient import TestClient


# ═══════════════════════════════════════════════════════════════════════════════
# task_start 端点
# ═══════════════════════════════════════════════════════════════════════════════


def test_task_start_already_running(client: TestClient) -> None:
    """任务已在运行时返回 409。"""
    with patch('autowsgr.server.routes.task.task_manager') as mock_tm:
        mock_tm.is_running = True
        response = client.post('/api/task/start', json={'type': 'normal_fight', 'times': 1})
        assert response.status_code == 409
        assert response.json()['detail'] == '已有任务正在运行'


def test_task_start_no_context(client: TestClient) -> None:
    """无上下文时返回 503。"""
    with (
        patch('autowsgr.server.routes.task.task_manager') as mock_tm,
        patch('autowsgr.server.routes.task.get_context') as mock_get_ctx,
    ):
        mock_tm.is_running = False
        mock_get_ctx.side_effect = RuntimeError('系统未启动，请先调用 POST /api/system/start')
        response = client.post('/api/task/start', json={'type': 'normal_fight', 'times': 1})
        assert response.status_code == 503
        assert '系统未启动' in response.json()['detail']


def test_task_start_unknown_type() -> None:
    """未知任务类型时返回 400（绕过 Pydantic discriminator 直接调用）。"""
    mock_request = MagicMock()
    with (
        patch('autowsgr.server.routes.task.task_manager') as mock_tm,
        patch('autowsgr.server.routes.task.get_context'),
    ):
        mock_tm.is_running = False
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(task_start(mock_request))
        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == '未知的任务类型'


@pytest.mark.parametrize(
    ('task_type', 'request_body', 'helper_name'),
    [
        (
            'normal_fight',
            {'type': 'normal_fight', 'times': 2, 'plan_id': 'test_plan'},
            '_start_normal_fight',
        ),
        (
            'event_fight',
            {'type': 'event_fight', 'times': 1, 'plan_id': 'event_plan'},
            '_start_event_fight',
        ),
        (
            'campaign',
            {'type': 'campaign', 'campaign_name': '困难航母', 'times': 1},
            '_start_campaign',
        ),
        (
            'exercise',
            {'type': 'exercise', 'fleet_id': 2},
            '_start_exercise',
        ),
        (
            'decisive',
            {'type': 'decisive', 'chapter': 3, 'decisive_rounds': 2},
            '_start_decisive',
        ),
    ],
)
def test_task_start_valid_types(
    client: TestClient,
    task_type: str,
    request_body: dict[str, Any],
    helper_name: str,
) -> None:
    """各有效任务类型正确分派到对应 helper 并返回 200。"""
    with (
        patch('autowsgr.server.routes.task.get_context') as mock_get_ctx,
        patch('autowsgr.server.routes.task.task_manager') as mock_tm,
        patch(
            f'autowsgr.server.routes.task.{helper_name}',
            new_callable=AsyncMock,
        ) as mock_helper,
    ):
        mock_get_ctx.return_value = MagicMock()
        mock_tm.is_running = False
        mock_helper.return_value = {
            'success': True,
            'data': {'task_id': f'task_{task_type}', 'status': 'running'},
            'message': '任务已启动',
        }

        response = client.post('/api/task/start', json=request_body)
        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['data']['task_id'] == f'task_{task_type}'
        assert data['data']['status'] == 'running'
        mock_helper.assert_awaited_once()


# ═══════════════════════════════════════════════════════════════════════════════
# task_stop 端点
# ═══════════════════════════════════════════════════════════════════════════════


def test_task_stop_not_running(client: TestClient) -> None:
    """无运行任务时返回提示消息。"""
    with patch.object(task, 'task_manager', TaskManager()):
        response = client.post('/api/task/stop')
        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['message'] == '没有正在运行的任务'


def test_task_stop_waits_for_worker_before_confirming_exit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """停止申请可重试。旧 GUI 按 status != running 确认退出，必须等到线程结束。"""
    manager = TaskManager(DeviceOperationLease())
    for route in (task, health, system):
        monkeypatch.setattr(route, 'task_manager', manager)
    ctx = SimpleNamespace()
    monkeypatch.setattr(task, 'get_context', lambda: ctx)
    started = threading.Event()
    release = threading.Event()

    def run() -> list[CombatResult]:
        started.set()
        assert release.wait(10)
        return [CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)]

    runner = MagicMock()
    runner.return_value.run.side_effect = run
    monkeypatch.setattr(ops, 'ExerciseRunner', runner)
    start = client.post('/api/task/start', json={'type': 'exercise'})
    assert start.status_code == 200
    task_id = start.json()['data']['task_id']
    stopping = {'task_id': task_id, 'status': 'stopping'}
    try:
        assert started.wait(5)
        assert ctx.stop_event is manager.stop_event
        assert not ctx.stop_event.is_set()
        for _ in range(2):
            response = client.post('/api/task/stop')
            assert response.status_code == 200
            assert response.json() == {
                'success': True,
                'data': stopping,
                'message': '已请求停止任务',
                'error': None,
            }
        assert ctx.stop_event.is_set()
        legacy = client.get('/api/task/status').json()['data']
        assert legacy == {
            'task_id': task_id,
            'status': 'running',
            'stop_requested': True,
            'progress': {'current': 1, 'total': 1, 'node': '演习'},
            'result': None,
            'error': None,
        }
        assert client.get('/api/task/status?include_stopping=true').json()['data'] == {
            **legacy,
            **stopping,
        }
        assert client.get('/api/health').json()['data']['current_task'] == stopping
        assert client.get('/api/system/status').json()['data']['status'] == 'stopping'
        response = client.post('/api/task/start', json={'type': 'exercise'})
        assert response.status_code == 409
    finally:
        release.set()
        assert manager.wait_for_completion(5)

    status = client.get('/api/task/status').json()['data']
    assert status['status'] == 'stopped'
    assert status['progress'] is None
    assert status['result']['success_runs'] == 1
    assert status['result']['details'][0]['success'] is True
    assert 'stop_requested' not in status
    assert client.post('/api/task/stop').json()['message'] == '没有正在运行的任务'
    assert client.get('/api/task/status').json()['data'] == status
    assert client.get('/api/task/status?include_stopping=true').json()['data'] == status


@pytest.mark.parametrize(
    ('body', 'operation'),
    [
        ({'type': 'normal_fight', 'plan': {'fleet': ['岛风']}}, 'run_normal_fight'),
        ({'type': 'event_fight', 'plan': {'fleet': ['岛风']}}, 'run_event_fight'),
        ({'type': 'campaign', 'campaign_name': '困难航母'}, 'CampaignRunner'),
        ({'type': 'exercise'}, 'ExerciseRunner'),
        ({'type': 'decisive'}, 'DecisiveController'),
    ],
)
def test_stop_does_not_hide_exception_without_message(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, body: dict[str, Any], operation: str
) -> None:
    """每种任务的执行器都要区分无消息异常和无错误的协作中断。"""
    manager = TaskManager(DeviceOperationLease())
    monkeypatch.setattr(task, 'task_manager', manager)
    monkeypatch.setattr(task, 'get_context', SimpleNamespace)
    started = threading.Event()

    def fail(*_args: object, **_kwargs: object) -> None:
        started.set()
        assert manager.stop_event.wait(10)
        raise TimeoutError

    runner = MagicMock(return_value=SimpleNamespace(run=fail))
    monkeypatch.setattr(ops, operation, fail if operation.startswith('run_') else runner)
    assert client.post('/api/task/start', json=body).status_code == 200
    try:
        assert started.wait(5)
        assert client.post('/api/task/stop').json()['data']['status'] == 'stopping'
    finally:
        manager.stop_event.set()
        assert manager.wait_for_completion(5)

    status = client.get('/api/task/status').json()['data']
    assert status['status'] == 'failed'
    assert status['error'] == 'TimeoutError'
    assert status['result']['details'] == [{'round': 1, 'success': False, 'error': 'TimeoutError'}]


# ═══════════════════════════════════════════════════════════════════════════════
# task_status 端点
# ═══════════════════════════════════════════════════════════════════════════════


def test_task_status(client: TestClient) -> None:
    """查询状态返回 task_manager.get_status() 的 ApiResponse 包装。"""
    with patch('autowsgr.server.routes.task.task_manager') as mock_tm:
        mock_tm.get_status.return_value = {
            'task_id': None,
            'status': 'idle',
            'progress': None,
            'result': None,
        }

        response = client.get('/api/task/status')
        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['data']['status'] == 'idle'
        assert data['data']['task_id'] is None


# ═══════════════════════════════════════════════════════════════════════════════
# _start_normal_fight helper
# ═══════════════════════════════════════════════════════════════════════════════


def test_start_normal_fight_plan_id() -> None:
    """_start_normal_fight 通过 plan_id 解析计划。"""
    request = NormalFightRequest(type=TaskType.NORMAL_FIGHT, plan_id='my_plan', times=1)
    ctx = MagicMock()

    with (
        patch('autowsgr.combat.CombatPlan') as mock_plan_cls,
        patch('autowsgr.ops.run_normal_fight') as mock_run,
        patch('autowsgr.server.routes.task.convert_combat_result') as mock_convert,
        patch('autowsgr.server.routes.task.build_combat_plan') as mock_build,
        patch('autowsgr.server.routes.task.task_manager') as mock_tm,
    ):
        mock_plan = MagicMock()
        mock_plan_cls.from_yaml.return_value = mock_plan
        mock_run.return_value = [MagicMock()]
        mock_convert.return_value = {'round': 1, 'success': True}
        mock_tm.start_task.return_value = 'task_123'
        mock_tm.should_stop.return_value = True  # 立刻终止循环

        result = asyncio.run(_start_normal_fight(ctx, request))
        assert result.success is True
        assert result.data == {'task_id': 'task_123', 'status': 'running'}

        # 运行 executor 验证计划解析逻辑
        executor = mock_tm.start_task.call_args[1]['executor']
        task_info = MagicMock()
        executor(task_info)

        mock_plan_cls.from_yaml.assert_called_once_with('my_plan')
        mock_build.assert_not_called()


def test_start_normal_fight_plan_object() -> None:
    """_start_normal_fight 通过 plan 对象构建计划。"""
    plan_req = CombatPlanRequest(name='test_plan', chapter=2, map=3)
    request = NormalFightRequest(type=TaskType.NORMAL_FIGHT, plan=plan_req, times=1)
    ctx = MagicMock()

    with (
        patch('autowsgr.combat.CombatPlan') as mock_plan_cls,
        patch('autowsgr.ops.run_normal_fight') as mock_run,
        patch('autowsgr.server.routes.task.convert_combat_result') as mock_convert,
        patch('autowsgr.server.routes.task.build_combat_plan') as mock_build,
        patch('autowsgr.server.routes.task.task_manager') as mock_tm,
    ):
        mock_plan = MagicMock()
        mock_build.return_value = mock_plan
        mock_run.return_value = [MagicMock()]
        mock_convert.return_value = {'round': 1, 'success': True}
        mock_tm.start_task.return_value = 'task_456'
        mock_tm.should_stop.return_value = True

        result = asyncio.run(_start_normal_fight(ctx, request))
        assert result.success is True
        assert result.data == {'task_id': 'task_456', 'status': 'running'}

        executor = mock_tm.start_task.call_args[1]['executor']
        task_info = MagicMock()
        executor(task_info)

        mock_build.assert_called_once()
        mock_plan_cls.from_yaml.assert_not_called()


def test_start_normal_fight_missing_plan() -> None:
    """_start_normal_fight 缺少 plan 和 plan_id 时 executor 抛出 ValueError。"""
    request = NormalFightRequest(type=TaskType.NORMAL_FIGHT, times=1)
    ctx = MagicMock()

    with (
        patch('autowsgr.combat.CombatPlan'),
        patch('autowsgr.ops.run_normal_fight'),
        patch('autowsgr.server.routes.task.convert_combat_result'),
        patch('autowsgr.server.routes.task.build_combat_plan'),
        patch('autowsgr.server.routes.task.task_manager') as mock_tm,
    ):
        mock_tm.start_task.return_value = 'task_789'
        mock_tm.should_stop.return_value = True

        result = asyncio.run(_start_normal_fight(ctx, request))
        assert result.success is True

        executor = mock_tm.start_task.call_args[1]['executor']
        task_info = MagicMock()
        with pytest.raises(ValueError, match='必须提供 plan 或 plan_id'):
            executor(task_info)


@pytest.mark.parametrize('completed', [0, 1])
def test_decisive_stop_keeps_only_completed_rounds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, completed: int
) -> None:
    """从任务 API 停止决战，返回已通关的轮次且最终状态为 stopped。"""
    from autowsgr.ops import DecisiveResult

    manager = TaskManager(DeviceOperationLease())
    monkeypatch.setattr(task, 'task_manager', manager)
    monkeypatch.setattr(task, 'get_context', SimpleNamespace)
    started = threading.Event()

    class StoppableController:
        def __init__(self, _ctx: object, _config: object) -> None:
            self.rounds = 0

        def run(self) -> DecisiveResult:
            if self.rounds < completed:
                self.rounds += 1
                return DecisiveResult.CHAPTER_CLEAR
            started.set()
            assert manager.stop_event.wait(10)
            return DecisiveResult.STOPPED

    monkeypatch.setattr(ops, 'DecisiveController', StoppableController)
    body = {'type': 'decisive', 'decisive_rounds': 3}
    assert client.post('/api/task/start', json=body).status_code == 200
    try:
        assert started.wait(5)
        assert client.post('/api/task/stop').status_code == 200
    finally:
        manager.stop_event.set()
        assert manager.wait_for_completion(5)

    status = client.get('/api/task/status').json()['data']
    assert status['status'] == 'stopped'
    assert status.get('error') is None
    assert manager.current_task is not None
    assert manager.current_task.results == [
        {'round': i + 1, 'success': True, 'result': 'chapter_clear'} for i in range(completed)
    ]
