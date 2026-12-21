"""任务执行路由 — /api/task/*"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import Discriminator

from autowsgr.emulator import ScrcpyController
from autowsgr.infra.logger import get_logger
from autowsgr.server.device_lease import DeviceOperationBusyError
from autowsgr.server.main import get_context, lifecycle_lock
from autowsgr.server.schemas import (
    ApiResponse,
    CampaignRequest,
    DecisiveRequest,
    EventFightRequest,
    ExerciseRequest,
    NormalFightRequest,
    TaskStatusEnum,
    TaskStatusResponse,
)
from autowsgr.server.serializers import (
    build_combat_plan,
    build_fleet_selection,
    convert_combat_result,
)
from autowsgr.server.task_manager import TaskOutcome, task_manager


_log = get_logger('server')

router = APIRouter(prefix='/api/task', tags=['task'])


TaskRequestUnion = Annotated[
    NormalFightRequest | EventFightRequest | CampaignRequest | ExerciseRequest | DecisiveRequest,
    Discriminator('type'),
]


@router.post('/start', response_model=ApiResponse)
async def task_start(request: TaskRequestUnion) -> ApiResponse:
    """启动任务 (异步执行，立即返回)。"""
    async with lifecycle_lock:
        if task_manager.is_running:
            raise HTTPException(status_code=409, detail='已有任务正在运行')

        try:
            ctx = get_context()
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

        ctx.stop_event = task_manager.stop_event
        ctrl = getattr(ctx, 'ctrl', None)
        if isinstance(ctrl, ScrcpyController) and ctrl.stop_requested is not None:
            ctrl.stop_requested = task_manager.device_stop_requested

        try:
            if isinstance(request, NormalFightRequest):
                return await _start_normal_fight(ctx, request)
            elif isinstance(request, EventFightRequest):
                return await _start_event_fight(ctx, request)
            elif isinstance(request, CampaignRequest):
                return await _start_campaign(ctx, request)
            elif isinstance(request, ExerciseRequest):
                return await _start_exercise(ctx, request)
            elif isinstance(request, DecisiveRequest):
                return await _start_decisive(ctx, request)
            else:
                raise HTTPException(status_code=400, detail='未知的任务类型')
        except DeviceOperationBusyError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error


@router.post('/stop', response_model=ApiResponse)
async def task_stop() -> ApiResponse:
    """请求协作停止。stopping 表示已受理，需等待任务终态。"""
    task_id = task_manager.request_stop()
    if task_id is None:
        return ApiResponse(success=True, message='没有正在运行的任务')

    return ApiResponse(
        success=True,
        data={'task_id': task_id, 'status': TaskStatusEnum.STOPPING.value},
        message='已请求停止任务',
    )


@router.get(
    '/status',
    response_model=ApiResponse[TaskStatusResponse],
    response_model_exclude_unset=True,
)
async def task_status(include_stopping: bool = False) -> ApiResponse[TaskStatusResponse]:
    """查询任务。停止中默认返回 running 和 stop_requested=true。

    设置 include_stopping=true 可直接获取与停止响应、WebSocket 一致的 stopping 状态。
    """
    status = task_manager.get_status()
    if status['status'] == TaskStatusEnum.STOPPING:
        status['stop_requested'] = True
        # GUI v2.1.2 的手动停止与条件停止均将非 running 视为已退出。
        if not include_stopping:
            status['status'] = TaskStatusEnum.RUNNING.value
    return ApiResponse[TaskStatusResponse](success=True, data=status)


# ═══════════════════════════════════════════════════════════════════════════════
# 任务启动辅助
# ═══════════════════════════════════════════════════════════════════════════════


def _failed_round(round_number: int, error: Exception) -> dict[str, Any]:
    """无消息的异常也要保留错误，避免在停止期间被当成正常中断。"""
    return {'round': round_number, 'success': False, 'error': str(error) or type(error).__name__}


async def _start_normal_fight(ctx: Any, request: NormalFightRequest) -> ApiResponse:
    """启动常规战任务。"""
    from autowsgr.combat import CombatPlan
    from autowsgr.ops import run_normal_fight

    def executor(_task_info: Any) -> TaskOutcome:
        results = []

        if request.plan_id:
            plan = CombatPlan.from_yaml(request.plan_id)
        elif request.plan:
            plan = build_combat_plan(request.plan)
        else:
            raise ValueError('必须提供 plan 或 plan_id')

        # API plan 覆盖 YAML 舰队；DTO 在 runner 启动前转换成领域模型。
        fleet_selection = build_fleet_selection(plan, request.plan)

        for i in range(request.times):
            if task_manager.should_stop():
                break

            task_manager.update_progress(current_round=i + 1)
            _log.info('[Task] 常规战第 {}/{} 轮', i + 1, request.times)

            try:
                result = run_normal_fight(
                    ctx,
                    plan,
                    times=1,
                    fleet_selection=fleet_selection,
                )[0]
                results.append(convert_combat_result(result, i + 1))
                task_manager.add_result(results[-1])
            except Exception as e:
                _log.error('[Task] 第 {} 轮失败: {}', i + 1, e)
                results.append(_failed_round(i + 1, e))

        return TaskOutcome.from_results(results)

    task_id = task_manager.start_task(
        task_type='normal_fight',
        total_rounds=request.times,
        executor=executor,
    )

    return ApiResponse(
        success=True,
        data={'task_id': task_id, 'status': 'running'},
        message='任务已启动',
    )


async def _start_event_fight(ctx: Any, request: EventFightRequest) -> ApiResponse:
    """启动活动战任务。"""
    from autowsgr.combat import CombatPlan
    from autowsgr.ops import run_event_fight

    def executor(_task_info: Any) -> TaskOutcome:
        results = []

        if request.plan_id:
            plan = CombatPlan.from_yaml(request.plan_id)
        elif request.plan:
            plan = build_combat_plan(request.plan)
        else:
            raise ValueError('必须提供 plan 或 plan_id')

        # 活动战顶层 fleet_id 优先，其余覆盖规则与普通战完全一致。
        fleet_selection = build_fleet_selection(
            plan,
            request.plan,
            fleet_id=request.fleet_id,
        )

        for i in range(request.times):
            if task_manager.should_stop():
                break

            task_manager.update_progress(current_round=i + 1)
            _log.info('[Task] 活动战第 {}/{} 轮', i + 1, request.times)

            try:
                result = run_event_fight(
                    ctx,
                    plan,
                    times=1,
                    fleet_selection=fleet_selection,
                )[0]
                results.append(convert_combat_result(result, i + 1))
                task_manager.add_result(results[-1])
            except Exception as e:
                _log.error('[Task] 第 {} 轮失败: {}', i + 1, e)
                results.append(_failed_round(i + 1, e))

        return TaskOutcome.from_results(results)

    task_id = task_manager.start_task(
        task_type='event_fight',
        total_rounds=request.times,
        executor=executor,
    )

    return ApiResponse(
        success=True,
        data={'task_id': task_id, 'status': 'running'},
        message='任务已启动',
    )


async def _start_campaign(ctx: Any, request: CampaignRequest) -> ApiResponse:
    """启动战役任务。"""
    from autowsgr.ops import CampaignRunner

    def executor(_task_info: Any) -> TaskOutcome:
        runner = CampaignRunner(
            ctx,
            campaign_name=request.campaign_name,
            times=1,
        )

        results = []
        for i in range(request.times):
            if task_manager.should_stop():
                break

            task_manager.update_progress(current_round=i + 1)
            _log.info('[Task] 战役第 {}/{} 轮', i + 1, request.times)

            try:
                result = runner.run()
                for j, r in enumerate(result):
                    converted = convert_combat_result(r, i * len(result) + j + 1)
                    results.append(converted)
                    task_manager.add_result(converted)
            except Exception as e:
                _log.error('[Task] 第 {} 轮失败: {}', i + 1, e)
                results.append(_failed_round(i + 1, e))

        return TaskOutcome.from_results(results)

    task_id = task_manager.start_task(
        task_type='campaign',
        total_rounds=request.times,
        executor=executor,
    )

    return ApiResponse(
        success=True,
        data={'task_id': task_id, 'status': 'running'},
        message='任务已启动',
    )


async def _start_exercise(ctx: Any, request: ExerciseRequest) -> ApiResponse:
    """启动演习任务。"""
    from autowsgr.ops import ExerciseRunner

    def executor(_task_info: Any) -> TaskOutcome:
        runner = ExerciseRunner(ctx, fleet_id=request.fleet_id)
        task_manager.update_progress(current_round=1, current_node='演习')

        try:
            results = runner.run()
            return TaskOutcome.from_results(
                [convert_combat_result(r, i + 1) for i, r in enumerate(results)]
            )
        except Exception as e:
            return TaskOutcome.from_results([_failed_round(1, e)])

    task_id = task_manager.start_task(
        task_type='exercise',
        total_rounds=1,
        executor=executor,
    )

    return ApiResponse(
        success=True,
        data={'task_id': task_id, 'status': 'running'},
        message='任务已启动',
    )


async def _start_decisive(ctx: Any, request: DecisiveRequest) -> ApiResponse:
    """启动决战任务。"""
    from autowsgr.infra import DecisiveConfig
    from autowsgr.ops import DecisiveController, DecisiveResult

    def executor(_task_info: Any) -> TaskOutcome:
        config = DecisiveConfig(
            chapter=request.chapter,
            decisive_rounds=request.decisive_rounds,
            level1=request.level1,
            level2=request.level2,
            flagship_priority=request.flagship_priority,
            # 未显式提交的开关交由控制器从个人配置继承，避免 API 默认值重新开启用桶或重置。
            **request.model_dump(
                include={'use_new_fleet_change_algorithm', 'use_quick_repair', 'allow_reset'},
                exclude_unset=True,
            ),
        )

        controller = DecisiveController(ctx, config)
        results: list[dict[str, Any]] = []
        task_error: str | None = None

        try:
            for i in range(request.decisive_rounds):
                if task_manager.should_stop():
                    break

                task_manager.update_progress(current_round=i + 1, current_node='决战')
                _log.info('[Task] 决战第 {}/{} 轮', i + 1, request.decisive_rounds)
                result = controller.run()
                if result is DecisiveResult.STOPPED:
                    # 与轮次开始前收到停止请求走同一收尾路径。中断的轮次不计入战果，
                    # 由 TaskInfo.finish 根据 stop_requested 区分协作停止和真正失败。
                    _log.info('[Task] 决战第 {} 轮收到停止请求', i + 1)
                    break
                is_error = result is DecisiveResult.ERROR
                converted = {
                    'round': i + 1,
                    'success': not is_error,
                    'result': result.value,
                }
                if is_error:
                    task_error = '决战异常退出'
                    converted['error'] = task_error
                results.append(converted)
                task_manager.add_result(converted)

                if result is not DecisiveResult.CHAPTER_CLEAR:
                    _log.warning('[Task] 决战第 {} 轮终止: {}', i + 1, result.value)
                    break
        except Exception as e:
            results.append(_failed_round(len(results) + 1, e))

        return TaskOutcome.from_results(results, error=task_error)

    task_id = task_manager.start_task(
        task_type='decisive',
        total_rounds=request.decisive_rounds,
        executor=executor,
    )

    return ApiResponse(
        success=True,
        data={'task_id': task_id, 'status': 'running'},
        message='任务已启动',
    )
