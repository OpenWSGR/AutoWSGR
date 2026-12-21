"""TaskScheduler runner 适配单元测试 (无设备)。

回归: CampaignRunner / ExerciseRunner 的 ``run()`` 返回 ``list[CombatResult]``,
调度器必须经 :class:`BatchRunnerAdapter` 适配为单个结果, 否则 ``on_done`` /
``result.flag`` 会触发 ``'list' object has no attribute 'flag'`` 崩溃。
"""

from __future__ import annotations

import threading
import types
from unittest.mock import MagicMock

import pytest

from autowsgr.combat import CombatResult
from autowsgr.context import GameContext
from autowsgr.infra import EmulatorConnectionError, EmulatorRestartedError
from autowsgr.scheduler.scheduler import BatchRunnerAdapter, FightTask, TaskScheduler
from autowsgr.scheduler.triggers import NormalFightPlan, NormalFightTrigger
from autowsgr.types import ConditionFlag


# ── 假 runner ──


class _ListRunner:
    """模拟 CampaignRunner: run() 返回 list[CombatResult]。"""

    def __init__(self, results: list[CombatResult]) -> None:
        self._results = results

    def run(self) -> list[CombatResult]:
        return list(self._results)


class _SingleRunner:
    """模拟 NormalFightRunner: run() 返回单个 CombatResult。"""

    def __init__(self, result: CombatResult) -> None:
        self._result = result

    def run(self) -> CombatResult:
        return self._result


# ── BatchRunnerAdapter 行为 ──


def test_batch_adapter_preserves_all_results():
    r1 = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    r2 = CombatResult(flag=ConditionFlag.BATTLE_TIMES_EXCEED)
    assert BatchRunnerAdapter(_ListRunner([r1, r2])).run() == [r1, r2]


def test_batch_adapter_single_passthrough():
    r = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    assert BatchRunnerAdapter(_SingleRunner(r)).run() == [r]


def test_batch_adapter_preserves_empty_batch():
    assert BatchRunnerAdapter(_ListRunner([])).run() == []


# ── _run_task 端到端 (list runner 不再崩溃) ──


class _FakeCtx(GameContext):
    """最小 ctx 替身: 仅暴露 _run_task 访问的成员。"""

    def __init__(self) -> None:
        self.active_fight_tasks = 0
        self.stop_event = threading.Event()


@pytest.mark.parametrize(
    ('name', 'operation', 'error'),
    [
        ('远征', 'expedition.collect_expedition', EmulatorRestartedError('重启后操作中断')),
        ('任务奖励', 'reward.collect_rewards', EmulatorConnectionError('重连失败')),
        ('浴室修理', 'repair.repair_one_available', RuntimeError('页面识别失败')),
    ],
)
def test_daily_operation_failure_waits_for_next_interval(
    monkeypatch: pytest.MonkeyPatch, name: str, operation: str, error: Exception
) -> None:
    """异常记为失败，下一次定时检查正常返回 False 仍算检查成功。"""
    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.scheduler import build_daily_plan, triggers

    action = MagicMock(side_effect=[error, False])
    monkeypatch.setattr(f'autowsgr.ops.{operation}', action)
    clock = MagicMock()
    clock.monotonic.return_value = 100.0
    monkeypatch.setattr(triggers, 'time', clock)
    cfg = DailyAutomationConfig(auto_battle=False, auto_exercise=False, auto_normal_fight=False)
    ctx = GameContext(ctrl=MagicMock(), config=MagicMock(daily_automation=cfg))
    scheduler = TaskScheduler(ctx)
    build_daily_plan(scheduler, ctx, expedition_interval=60)
    trigger = next(t for t in scheduler._triggers if t.name == name)

    first = trigger.should_fire(ctx)
    assert first is not None
    scheduler._run_task(first, check_expedition=False)
    assert [r.flag for r in first.results] == [ConditionFlag.ACTION_FAILED]
    action.assert_called_once()
    clock.monotonic.return_value += 59
    assert trigger.should_fire(ctx) is None

    clock.monotonic.return_value += 1
    second = trigger.should_fire(ctx)
    assert second is not None
    scheduler._run_task(second, check_expedition=False)
    assert [r.flag for r in second.results] == [ConditionFlag.OPERATION_SUCCESS]
    assert action.call_count == 2


# ── 每日主页面浮层检查 ──


def test_ensure_main_page_clean_calls_daily_overlay_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """调度器将当前上下文交给每日浮层处理入口。"""
    from autowsgr.ops import startup

    handler = MagicMock()
    monkeypatch.setattr(startup, 'handle_daily_overlays', handler)
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)

    sched._ensure_main_page_clean()

    handler.assert_called_once_with(ctx)


def test_ensure_main_page_clean_does_not_interrupt_scheduler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """浮层识别异常只记录警告，不能中断后续任务。"""
    import autowsgr.scheduler.scheduler as scheduler_module
    from autowsgr.ops import startup

    handler = MagicMock(side_effect=RuntimeError('截图失败'))
    logger = MagicMock()
    monkeypatch.setattr(startup, 'handle_daily_overlays', handler)
    monkeypatch.setattr(scheduler_module, '_log', logger)
    sched = TaskScheduler(_FakeCtx(), expedition_interval=0)

    sched._ensure_main_page_clean()

    logger.opt.assert_called_once_with(exception=True)
    logger.opt.return_value.warning.assert_called_once()


def test_idle_overlay_failure_does_not_retry_every_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    """关不掉的提督信息不能在队列空闲时反复触发错误截图。"""
    from autowsgr.ops import startup
    from autowsgr.scheduler import scheduler
    from autowsgr.ui.utils import NavigationError

    clock = MagicMock()
    monkeypatch.setattr(scheduler, 'time', clock)
    error = NavigationError('提督信息关闭超时')
    handle = MagicMock(side_effect=[error, error, True, False])
    monkeypatch.setattr(startup, 'handle_daily_overlays', handle)
    sched = TaskScheduler(_FakeCtx())

    for now, calls in [(100, 1), (105, 1), (160, 2), (275, 2), (280, 3), (285, 4)]:
        clock.monotonic.return_value = now
        sched._ensure_main_page_clean()
        assert handle.call_count == calls


def test_run_checks_daily_overlays_before_each_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """顺序调度每项任务前都检查一次主页面浮层。"""
    result = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    task = FightTask(runner=_SingleRunner(result), times=1)
    sched = TaskScheduler(_FakeCtx(), expedition_interval=0)
    sched.add(task)
    clean = MagicMock()
    run_task = MagicMock()
    monkeypatch.setattr(sched, '_ensure_main_page_clean', clean)
    monkeypatch.setattr(sched, '_run_task', run_task)
    monkeypatch.setattr(sched, '_print_summary', MagicMock())

    assert sched.run() == [task]

    clean.assert_called_once_with()
    run_task.assert_called_once_with(task)


def test_run_daily_checks_overlays_while_queue_is_idle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """空闲时仍检查浮层，等待期间可以通过当前上下文的停止信号唤醒。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0, idle_sleep=60)
    waiting = threading.Event()
    wait = ctx.stop_event.wait

    def wait_for_stop(timeout: float) -> bool:
        waiting.set()
        return wait(timeout)

    clean = MagicMock()
    idle_wait = MagicMock(side_effect=wait_for_stop)
    monkeypatch.setattr(ctx.stop_event, 'wait', idle_wait)
    monkeypatch.setattr(sched, '_ensure_main_page_clean', clean)
    monkeypatch.setattr(sched, '_sync_initial_counts', MagicMock())
    monkeypatch.setattr(sched, '_check_daily_reset', MagicMock())
    monkeypatch.setattr(sched, '_print_summary', MagicMock())

    worker = threading.Thread(target=sched.run_daily, daemon=True)
    worker.start()
    try:
        assert waiting.wait(5)
    finally:
        ctx.stop_event.set()
        worker.join(5)

    assert not worker.is_alive()
    clean.assert_called_once_with()
    idle_wait.assert_called_once_with(60)


def test_run_task_handles_list_runner(monkeypatch: pytest.MonkeyPatch):
    """返回 list 的 runner 经调度器后保留并通知每个结果。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    monkeypatch.setattr(sched, '_maybe_collect_expedition', lambda: None)

    received: list[CombatResult] = []
    first = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    second = CombatResult(flag=ConditionFlag.ACTION_FAILED)
    task = FightTask(
        runner=_ListRunner([first, second]),
        times=1,
        on_done=received.append,
    )

    sched._run_task(task)  # 不应抛 AttributeError

    assert received == [first, second]
    assert task.results == [first, second]
    assert task.completed == 1


def test_run_task_list_runner_exceed_flag(monkeypatch: pytest.MonkeyPatch):
    """list runner 的每场 flag 都按顺序传递给 on_done。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    monkeypatch.setattr(sched, '_maybe_collect_expedition', lambda: None)

    seen: list[ConditionFlag] = []
    ok = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    exceed = CombatResult(flag=ConditionFlag.BATTLE_TIMES_EXCEED)
    task = FightTask(
        runner=_ListRunner([ok, exceed]),
        times=1,
        on_done=lambda r: seen.append(r.flag),
    )

    sched._run_task(task)

    assert seen == [ConditionFlag.OPERATION_SUCCESS, ConditionFlag.BATTLE_TIMES_EXCEED]


def test_run_task_single_runner_still_works(monkeypatch: pytest.MonkeyPatch):
    """单个 CombatResult runner 经适配后仍正确 (passthrough 不破坏)。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    monkeypatch.setattr(sched, '_maybe_collect_expedition', lambda: None)

    received: list[CombatResult] = []
    result = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    task = FightTask(runner=_SingleRunner(result), times=1, on_done=received.append)

    sched._run_task(task)

    assert received == [result]
    assert task.results == [result]


def test_run_task_empty_batch_is_explicit_failure(monkeypatch: pytest.MonkeyPatch):
    """未执行任何战斗不能伪造成成功。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    monkeypatch.setattr(sched, '_maybe_collect_expedition', lambda: None)
    received: list[CombatResult] = []
    task = FightTask(runner=_ListRunner([]), times=1, on_done=received.append)

    sched._run_task(task)

    assert len(task.results) == 1
    assert task.results[0].flag == ConditionFlag.ACTION_FAILED
    assert received == task.results
    assert task.completed == 1


def test_run_task_dock_full_batch_stops_outer_repetition(monkeypatch: pytest.MonkeyPatch):
    """批次内船坞满保留已返回结果，并阻止下一次 runner 调用。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    monkeypatch.setattr(sched, '_maybe_collect_expedition', lambda: None)
    ok = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    full = CombatResult(flag=ConditionFlag.DOCK_FULL)
    runner = _ListRunner([ok, full])
    calls = 0

    def run() -> list[CombatResult]:
        nonlocal calls
        calls += 1
        return [ok, full]

    runner.run = run
    task = FightTask(runner=runner, times=3)

    sched._run_task(task)

    assert calls == 1
    assert task.results == [ok, full]
    assert task.completed == 1


def test_run_task_concatenates_results_from_repeated_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """多次 runner 调用的批量结果按实际执行顺序完整保留。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    monkeypatch.setattr(sched, '_maybe_collect_expedition', lambda: None)
    first = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    second = CombatResult(flag=ConditionFlag.ACTION_FAILED)
    third = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    batches = iter([[first, second], [third]])
    runner = _ListRunner([])
    runner.run = lambda: next(batches)
    received: list[CombatResult] = []
    task = FightTask(runner=runner, times=2, on_done=received.append)

    sched._run_task(task)

    assert task.results == [first, second, third]
    assert received == task.results
    assert task.completed == 2


# ── 浴室修理优先级 (空闲修船: 所有战斗完成后才执行) ──


def test_bath_repair_priority_after_all_combat():
    """浴室修理优先级 > 所有战斗任务, 还原 classic '所有战斗 (含常规战) 完成后才修船'。"""
    from autowsgr.scheduler.daily_plan import (
        PRIO_BATH_REPAIR,
        PRIO_BONUS,
        PRIO_CAMPAIGN,
        PRIO_EXERCISE,
        PRIO_EXPEDITION,
        PRIO_NORMAL_FIGHT,
    )

    assert PRIO_BATH_REPAIR > PRIO_NORMAL_FIGHT
    assert PRIO_BATH_REPAIR > PRIO_EXERCISE
    assert PRIO_BATH_REPAIR > PRIO_CAMPAIGN
    assert PRIO_BATH_REPAIR > PRIO_BONUS
    assert PRIO_BATH_REPAIR > PRIO_EXPEDITION


def test_bath_repair_queues_behind_normal_fight():
    """同一队列里浴室修理 (prio 200) 永远排在常规战 (prio 100) 之后出队。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    bath = FightTask(runner=object(), priority=200, name='浴室修理')
    normal = FightTask(runner=object(), priority=100, name='常规战')

    # 无论入队顺序, 常规战 (100) 先出队 → 浴室修理等常规战打完才轮到
    sched._enqueue(bath)
    sched._enqueue(normal)
    assert sched._dequeue() is normal
    assert sched._dequeue() is bath


# ── 无限常规战饿死浴室修理的启动告警 ──


def test_starvation_warned_when_infinite_normal_fight_no_limits():
    """无限常规战 (times=None) + 停止上限全关 + 启用浴室修理 → 应告警。"""
    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.scheduler.daily_plan import _bath_repair_starved_by_normal_fight

    cfg = DailyAutomationConfig(
        auto_bath_repair=True,
        auto_normal_fight=True,
        normal_fight_tasks=[{'name': 'x'}],  # times 默认 None
    )
    assert _bath_repair_starved_by_normal_fight(cfg) is True


def test_starvation_not_warned_when_times_set():
    """常规战设了 times (有限) → 不会饿死浴室修理, 不告警。"""
    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.scheduler.daily_plan import _bath_repair_starved_by_normal_fight

    cfg = DailyAutomationConfig(
        auto_bath_repair=True,
        auto_normal_fight=True,
        normal_fight_tasks=[{'name': 'x', 'times': 10}],
    )
    assert _bath_repair_starved_by_normal_fight(cfg) is False


def test_starvation_not_warned_when_stop_limit_enabled():
    """开启任一停止上限 → 常规战终会耗尽让位, 不告警。"""
    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.scheduler.daily_plan import _bath_repair_starved_by_normal_fight

    cfg = DailyAutomationConfig(
        auto_bath_repair=True,
        auto_normal_fight=True,
        normal_fight_tasks=[{'name': 'x'}],
        stop_max_ship=True,
    )
    assert _bath_repair_starved_by_normal_fight(cfg) is False


def test_starvation_not_warned_when_bath_repair_off():
    """未启用浴室修理 → 无所谓饿死, 不告警。"""
    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.scheduler.daily_plan import _bath_repair_starved_by_normal_fight

    cfg = DailyAutomationConfig(
        auto_bath_repair=False,
        auto_normal_fight=True,
        normal_fight_tasks=[{'name': 'x'}],
    )
    assert _bath_repair_starved_by_normal_fight(cfg) is False


# ── 启动计数器校准 (避免常规战误触发) ──


class _FakeDA:
    """daily_automation 替身: 仅暴露 stop_max_ship / stop_max_loot。"""

    def __init__(self, stop_max_ship: bool = False, stop_max_loot: bool = False) -> None:
        self.stop_max_ship = stop_max_ship
        self.stop_max_loot = stop_max_loot


def _ctx_with_da(da: _FakeDA | None) -> _FakeCtx:
    ctx = _FakeCtx()
    ctx.config = MagicMock(daily_automation=da)
    return ctx


def test_sync_initial_counts_skipped_when_no_stop_limit():
    """未启用 stop_max_ship/loot → 不校准 (常规战无限打, 计数器无需校准)。"""
    ctx = _ctx_with_da(_FakeDA(stop_max_ship=False, stop_max_loot=False))
    called: list = []
    ctx.sync_daily_drop_counts = lambda: called.append(1)

    sched = TaskScheduler(ctx, expedition_interval=0)
    sched._sync_initial_counts()
    assert called == []


def test_sync_initial_counts_runs_when_stop_max_ship():
    """启用 stop_max_ship → 调 ctx.sync_daily_drop_counts 校准。"""
    ctx = _ctx_with_da(_FakeDA(stop_max_ship=True))
    called: list = []
    ctx.sync_daily_drop_counts = lambda: called.append(1)

    sched = TaskScheduler(ctx, expedition_interval=0)
    sched._sync_initial_counts()
    assert called == [1]


def test_sync_initial_counts_runs_when_stop_max_loot():
    """启用 stop_max_loot (未启用 ship) → 仍校准。"""
    ctx = _ctx_with_da(_FakeDA(stop_max_loot=True))
    called: list = []
    ctx.sync_daily_drop_counts = lambda: called.append(1)

    sched = TaskScheduler(ctx, expedition_interval=0)
    sched._sync_initial_counts()
    assert called == [1]


def test_sync_initial_counts_skipped_when_da_none():
    """未配置 daily_automation (None) → 不校准。"""
    ctx = _ctx_with_da(None)
    called: list = []
    ctx.sync_daily_drop_counts = lambda: called.append(1)

    sched = TaskScheduler(ctx, expedition_interval=0)
    sched._sync_initial_counts()
    assert called == []


def test_sync_initial_counts_disables_normal_fight_on_failure():
    """校准抛异常 → 不降级, 直接禁用 NormalFightTrigger 并提示 (不阻塞主循环)。"""
    from autowsgr.scheduler.triggers import NormalFightPlan, NormalFightTrigger

    def boom() -> None:
        raise RuntimeError('OCR 不可用')

    ctx = _ctx_with_da(_FakeDA(stop_max_ship=True))
    ctx.sync_daily_drop_counts = boom

    plan = NormalFightPlan(factory=lambda _c: object(), name='x', fleet_id=1)
    trigger = NormalFightTrigger(priority=100, name='常规战', plans=[plan])

    sched = TaskScheduler(ctx, expedition_interval=0)
    sched.register_trigger(trigger)
    sched._sync_initial_counts()  # 不抛

    assert trigger._disabled is True
    assert trigger.should_fire(ctx) is None  # 禁用后不再产出


# ── GameContext.sync_daily_drop_counts (识别 + 同步每日计数器) ──


class _FakeSortiePage:
    """MapPage 替身: ensure_panel no-op, get_loot_and_ship_count 返回预设值。"""

    def __init__(
        self,
        *,
        ship: int | None,
        loot: int | None,
        raises: type[Exception] | None = None,
    ) -> None:
        self._ship = ship
        self._loot = loot
        self._raises = raises

    def ensure_panel(self, _panel: object) -> None:
        return None

    def get_loot_and_ship_count(self) -> types.SimpleNamespace:
        if self._raises is not None:
            raise self._raises('OCR 不可用')
        return types.SimpleNamespace(ship=self._ship, loot=self._loot)


def _patch_ctx_sortie(monkeypatch: pytest.MonkeyPatch, page: _FakeSortiePage) -> None:
    """替换 ctx.sync_daily_drop_counts 的设备依赖 (goto_page / MapPage / sleep) 为 no-op。"""
    import autowsgr.context.game_context as gc_mod
    import autowsgr.ops as ops_mod
    import autowsgr.ui as ui_mod

    monkeypatch.setattr(ops_mod, 'goto_page', lambda *_a, **_kw: None)
    monkeypatch.setattr(ui_mod, 'MapPage', lambda _ctx: page)
    monkeypatch.setattr(gc_mod, 'time', types.SimpleNamespace(sleep=lambda *_a: None))


def _make_ctx() -> GameContext:
    return GameContext(ctrl=MagicMock(), config=MagicMock(), ocr=MagicMock())


def test_ctx_sync_drop_counts_writes_both(monkeypatch: pytest.MonkeyPatch):
    """读到真实计数 → 同步到 dropped_ship_count / dropped_loot_count。"""
    _patch_ctx_sortie(monkeypatch, _FakeSortiePage(ship=500, loot=50))
    ctx = _make_ctx()
    ctx.dropped_ship_count = 0
    ctx.dropped_loot_count = 0

    ctx.sync_daily_drop_counts()
    assert ctx.dropped_ship_count == 500
    assert ctx.dropped_loot_count == 50


def test_ctx_sync_drop_counts_ignores_none(monkeypatch: pytest.MonkeyPatch):
    """单项 OCR 解析失败 (None) → 不覆盖, 只同步成功的那项。"""
    _patch_ctx_sortie(monkeypatch, _FakeSortiePage(ship=None, loot=50))
    ctx = _make_ctx()
    ctx.dropped_ship_count = 0
    ctx.dropped_loot_count = 0

    ctx.sync_daily_drop_counts()
    assert ctx.dropped_ship_count == 0  # None 未覆盖
    assert ctx.dropped_loot_count == 50


def test_ctx_sync_drop_counts_raises_on_ocr_unavailable(monkeypatch: pytest.MonkeyPatch):
    """OCR 引擎不可用 (RuntimeError) → 抛出, 不降级, 计数保持不变。"""
    _patch_ctx_sortie(monkeypatch, _FakeSortiePage(ship=500, loot=50, raises=RuntimeError))
    ctx = _make_ctx()
    ctx.dropped_ship_count = 0
    ctx.dropped_loot_count = 0

    with pytest.raises(RuntimeError):
        ctx.sync_daily_drop_counts()
    assert ctx.dropped_ship_count == 0  # 未同步
    assert ctx.dropped_loot_count == 0


# ── NormalFightTrigger.disable ──


def test_normal_fight_trigger_disable_stops_production():
    """disable() 后 should_fire 永远返回 None。"""
    from autowsgr.scheduler.triggers import NormalFightPlan, NormalFightTrigger

    plan = NormalFightPlan(factory=lambda _c: object(), name='x', fleet_id=1)
    ctx = _ctx_with_da(None)
    trigger = NormalFightTrigger(priority=100, name='常规战', plans=[plan])
    assert trigger.should_fire(ctx) is not None  # 未禁用能产出

    trigger.disable(reason='OCR 不可用')
    assert trigger._disabled is True
    assert trigger.should_fire(ctx) is None  # 禁用后不产出


def test_normal_fight_trigger_disable_survives_reset():
    """reset() (跨日) 不清除禁用 (OCR 可用性不跨日变化)。"""
    from autowsgr.scheduler.triggers import NormalFightPlan, NormalFightTrigger

    plan = NormalFightPlan(factory=lambda _c: object(), name='x', fleet_id=1)
    ctx = _ctx_with_da(None)
    trigger = NormalFightTrigger(priority=100, name='常规战', plans=[plan])
    trigger.disable(reason='OCR 不可用')
    trigger.reset()

    assert trigger._disabled is True
    assert trigger.should_fire(ctx) is None


# ── 战果条件计数 + DOCK_FULL 解装自愈 ──


def _fight_result(node: str, grade: str) -> CombatResult:
    """构造一场成功战斗: flag=SUCCESS + 单节点战果。"""
    from autowsgr.combat.history import CombatEvent, EventType

    result = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    result.history.add(CombatEvent(event_type=EventType.RESULT, node=node, result=grade))
    return result


def _make_normal_trigger(
    conditions: tuple = (),
    target: int = 3,
) -> tuple[NormalFightTrigger, NormalFightPlan]:
    plan: NormalFightPlan = NormalFightPlan(
        factory=lambda _c: object(),
        name='x',
        fleet_id=1,
        target=target,
        conditions=conditions,
    )
    trigger: NormalFightTrigger = NormalFightTrigger(priority=100, name='常规战', plans=[plan])
    return trigger, plan


def test_normal_fight_trigger_counts_condition_met():
    """conditions 计划: 达标场次计数, 打满 target 后停止产出。"""
    from autowsgr.combat import GradeCondition

    trigger, plan = _make_normal_trigger(
        conditions=(GradeCondition(node='F', grade='S'),),
        target=2,
    )
    ctx = _ctx_with_da(None)

    for _ in range(2):
        trigger.should_fire(ctx)
        trigger._on_done(_fight_result('F', 'S'))

    assert plan.completed == 2
    assert trigger.should_fire(ctx) is None  # 打满


def test_normal_fight_trigger_condition_not_met_not_counted():
    """conditions 计划: 不达标场次 (评级不足) 不计数, 触发器继续产出。"""
    from autowsgr.combat import GradeCondition

    trigger, plan = _make_normal_trigger(conditions=(GradeCondition(node='F', grade='S'),))
    ctx = _ctx_with_da(None)

    trigger.should_fire(ctx)
    trigger._on_done(_fight_result('F', 'A'))  # 评级不足

    assert plan.completed == 0
    assert trigger._idle is True
    assert trigger.should_fire(ctx) is not None  # 未达标 → 下轮继续产出


def test_navigation_failure_defers_normal_fight_without_blocking_queue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#517 导航异常后让出队列，重试不扣次数，成功后恢复正常频率。"""
    from autowsgr.scheduler import triggers
    from autowsgr.ui.utils import NavigationError

    clock = MagicMock()
    clock.monotonic.return_value = 100.0
    monkeypatch.setattr(triggers, 'time', clock)
    run = MagicMock(side_effect=NavigationError('无法识别当前页面'))
    plan = NormalFightPlan(
        factory=lambda _: types.SimpleNamespace(run=run), name='H5', fleet_id=1, target=2
    )
    trigger = NormalFightTrigger(priority=100, name='常规战', plans=[plan])
    ctx = _FakeCtx()
    scheduler = TaskScheduler(ctx).register_trigger(trigger)
    success = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    other = FightTask(runner=_SingleRunner(success), priority=200)
    scheduler._enqueue(other)

    for delay in (60, 120, 240, 480, 600, 600):
        assert scheduler._run_ready()
        if not other.completed:
            assert scheduler._run_ready()
            assert other.completed == 1
        assert plan.completed == 0
        assert not trigger._is_exhausted(ctx)
        clock.monotonic.return_value += delay - 1
        assert not scheduler._run_ready()
        clock.monotonic.return_value += 1

    run.side_effect = [success, NavigationError('导航失败'), success]
    assert scheduler._run_ready()
    assert plan.completed == 1
    assert scheduler._run_ready()
    assert not scheduler._run_ready()
    clock.monotonic.return_value += 60
    assert scheduler._run_ready()
    assert plan.completed == 2
    assert not scheduler._run_ready()


@pytest.mark.parametrize('kind', ['演习', '战役'])
def test_daily_fight_failure_does_not_immediately_requeue(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """演习或固定战役也可能在同一画面导航失败。跨周期后允许重新检查。"""
    from autowsgr.scheduler import triggers

    clock = MagicMock()
    clock.monotonic.return_value = 100.0
    clock.localtime.return_value.tm_hour = 10
    monkeypatch.setattr(triggers, 'time', clock)
    cls = triggers.ExerciseTrigger if kind == '演习' else triggers.CampaignTrigger
    trigger = cls(priority=10, name=kind, task_factory=lambda _: object())
    ctx = _FakeCtx()
    task = trigger.should_fire(ctx)
    assert task is not None
    assert task.on_done is not None
    task.on_done(CombatResult(flag=ConditionFlag.ACTION_FAILED))
    assert trigger.should_fire(ctx) is None
    trigger.reset()
    assert trigger.should_fire(ctx) is not None


@pytest.mark.parametrize('flag', [ConditionFlag.SL, ConditionFlag.DOCK_FULL])
def test_daily_fight_keeps_fixed_retry_interval(
    monkeypatch: pytest.MonkeyPatch, flag: ConditionFlag
) -> None:
    """重开或船坞满沿用固定间隔，打断连续操作失败的计数。"""
    from autowsgr.scheduler import triggers

    clock = MagicMock()
    clock.monotonic.return_value = 100.0
    monkeypatch.setattr(triggers, 'time', clock)
    trigger = triggers.CampaignTrigger(
        priority=5, name='战役', task_factory=lambda _: object(), retry_interval=60
    )
    ctx = _FakeCtx()
    for outcome in (ConditionFlag.ACTION_FAILED, flag, ConditionFlag.ACTION_FAILED):
        task = trigger.should_fire(ctx)
        assert task is not None
        assert task.on_done is not None
        task.on_done(CombatResult(flag=outcome))
        clock.monotonic.return_value += 59
        assert trigger.should_fire(ctx) is None
        clock.monotonic.return_value += 1
    assert trigger.should_fire(ctx) is not None


def test_normal_fight_trigger_dock_full_resolved_not_counted_retries():
    """计数污染根治的自愈路径: 解装轮未开打, 不计数; 触发器翻回后重新产出重打。"""
    trigger, plan = _make_normal_trigger(target=3)
    ctx = _ctx_with_da(None)

    trigger.should_fire(ctx)
    trigger._on_done(
        CombatResult(flag=ConditionFlag.DOCK_FULL, dock_full_destroyed=True),
    )

    assert plan.completed == 0  # 未开打, 不计数 (旧版翻 SUCCESS 会 +1)
    assert trigger._idle is True
    assert trigger.should_fire(ctx) is not None  # 下轮重试
    assert trigger._current is plan  # 有限未完成 plan 仍被选中


def test_run_task_dock_full_resolved_round_does_not_consume_times(
    monkeypatch: pytest.MonkeyPatch,
):
    """scheduler: 解装轮不占 times — 解装 1 次 + 真打 3 次, 共 4 次 run 打满 3 轮。"""
    ctx = _FakeCtx()
    sched = TaskScheduler(ctx, expedition_interval=0)
    monkeypatch.setattr(sched, '_maybe_collect_expedition', lambda: None)

    resolved = CombatResult(flag=ConditionFlag.DOCK_FULL, dock_full_destroyed=True)
    ok = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    seq = [resolved, ok, ok, ok]
    calls: list[int] = []
    runner = _SingleRunner(ok)

    def run() -> CombatResult:
        calls.append(1)
        return seq[len(calls) - 1]

    runner.run = run
    task = FightTask(runner=runner, times=3)

    sched._run_task(task)

    assert len(calls) == 4
    assert task.completed == 3
    assert task.results == [resolved, ok, ok, ok]


def test_register_normal_fight_passes_condition(monkeypatch: pytest.MonkeyPatch):
    """daily_plan: CombatPlan.condition 镜像到 NormalFightPlan (触发器按条件计数)。"""
    from autowsgr.combat import CombatPlan, GradeCondition
    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.ops import normal_fight as nf_mod
    from autowsgr.scheduler.daily_plan import _register_normal_fight

    plan = CombatPlan.from_dict({'node_args': {'F': {'grade': 'S'}}})
    monkeypatch.setattr(nf_mod, 'get_normal_fight_plan', lambda *_a, **_k: plan)

    sched = TaskScheduler(_FakeCtx(), expedition_interval=0)
    cfg = DailyAutomationConfig(
        auto_normal_fight=True,
        normal_fight_tasks=[{'name': 'x', 'times': 3}],
    )
    _register_normal_fight(sched, cfg)

    trigger = sched._triggers[-1]
    assert isinstance(trigger, NormalFightTrigger)
    assert trigger._plans[0].conditions == (GradeCondition('F', 'S'),)


def test_decisive_round_resumes_after_scheduled_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    """维修还差 738 秒时队列里没有决战、派修；远征到点能执行，到期只续战一次。"""
    import time

    from autowsgr.ops.decisive.controller import DecisiveResult
    from autowsgr.ops.decisive.repair import RepairOutcome, RepairStatus
    from autowsgr.scheduler.triggers import ExpeditionTrigger

    ctx = _FakeCtx()
    scheduler = TaskScheduler(ctx, expedition_interval=0, idle_sleep=300)
    clock = 0.0
    monkeypatch.setattr(time, 'monotonic', lambda: clock)
    trips: list[float] = []
    runner = MagicMock(run=MagicMock())
    runner.run.side_effect = lambda: (
        trips.append(clock) or CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    )
    scheduler.register_trigger(
        ExpeditionTrigger(name='远征', priority=0, interval=300, task_factory=lambda _ctx: runner)
    )

    def wait(seconds: float) -> None:
        nonlocal clock
        assert not scheduler._queue
        clock += seconds

    monkeypatch.setattr(ctx.stop_event, 'wait', wait)
    advance = MagicMock(side_effect=[None, DecisiveResult.CHAPTER_CLEAR])
    reenter = RepairOutcome(RepairStatus.REENTER)
    next_repair = MagicMock(side_effect=[RepairOutcome(RepairStatus.NEEDS_BATH), reenter])
    dispatch = MagicMock(return_value=RepairOutcome(RepairStatus.WAITING, wait_seconds=738))
    resume = MagicMock()

    assert (
        scheduler.run_decisive(advance, next_repair, dispatch, resume)
        is DecisiveResult.CHAPTER_CLEAR
    )
    dispatch.assert_called_once_with()
    assert clock == 738
    assert trips == [300, 600]
    resume.assert_called_once_with(reenter)
    assert advance.call_count == 2


@pytest.mark.parametrize('expedition_due', [False, True])
def test_decisive_nodes_only_park_for_ready_task(expedition_due: bool) -> None:
    from autowsgr.ops.decisive.controller import DecisiveResult

    ctx = _FakeCtx()
    scheduler = TaskScheduler(ctx)
    order = []
    foreign = MagicMock(run=MagicMock())
    foreign.run.side_effect = lambda: (
        order.append('远征') or CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    )
    scheduler._maybe_collect_expedition = MagicMock(side_effect=AssertionError('绕过远征触发器'))

    def advance() -> DecisiveResult:
        if not order:
            order.append('A')
            if expedition_due:
                scheduler._enqueue(FightTask(foreign, priority=0))
            return DecisiveResult.NODE_COMPLETE
        order.append('B')
        return DecisiveResult.CHAPTER_CLEAR

    def park() -> bool:
        order.append('确认暂离')
        return True

    assert scheduler.run_decisive(advance, MagicMock(), MagicMock(), MagicMock(), park=park) is (
        DecisiveResult.CHAPTER_CLEAR
    )
    assert order == (['A', '确认暂离', '远征', 'B'] if expedition_due else ['A', 'B'])
    scheduler._maybe_collect_expedition.assert_not_called()


def test_decisive_recovery_precedes_an_unsafe_handoff() -> None:
    from autowsgr.ops.decisive.controller import DecisiveResult

    scheduler = TaskScheduler(_FakeCtx())
    order = []
    foreign = MagicMock(run=MagicMock())
    foreign.run.side_effect = lambda: (
        order.append('远征') or CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    )
    foreign_task = FightTask(foreign, priority=0)

    def advance() -> DecisiveResult:
        if not order:
            order.append('A超时')
            scheduler._enqueue(foreign_task)
            return DecisiveResult.RETRY
        if '恢复A' not in order:
            assert scheduler._queue == [foreign_task]
            order.append('恢复A')
            return DecisiveResult.NODE_COMPLETE
        order.append('B')
        return DecisiveResult.CHAPTER_CLEAR

    park = MagicMock(side_effect=[False, True])
    assert scheduler.run_decisive(advance, MagicMock(), MagicMock(), MagicMock(), park=park) is (
        DecisiveResult.CHAPTER_CLEAR
    )
    assert order == ['A超时', '恢复A', '远征', 'B']


@pytest.mark.parametrize('stop', [False, True])
def test_decisive_interrupted_handoff_preserves_pending_task(stop: bool) -> None:
    from autowsgr.ops.decisive.controller import DecisiveResult

    ctx = _FakeCtx()
    scheduler = TaskScheduler(ctx)
    runner = MagicMock(run=MagicMock())
    external = FightTask(runner, priority=0)

    def advance() -> DecisiveResult:
        scheduler._enqueue(external)
        return DecisiveResult.NODE_COMPLETE

    def park() -> bool:
        if stop:
            ctx.stop_event.set()
            return True
        raise RuntimeError('暂离后未确认总览')

    if stop:
        assert scheduler.run_decisive(
            advance, MagicMock(), MagicMock(), MagicMock(), park=park
        ) is (DecisiveResult.STOPPED)
    else:
        with pytest.raises(RuntimeError, match='暂离后未确认总览'):
            scheduler.run_decisive(advance, MagicMock(), MagicMock(), MagicMock(), park=park)
    assert scheduler._queue == [external]
    runner.run.assert_not_called()


def test_decisive_immediate_resume_deduplicates_dispatch_callback() -> None:
    from autowsgr.ops.decisive.controller import DecisiveResult
    from autowsgr.ops.decisive.repair import RepairOutcome, RepairStatus
    from autowsgr.scheduler.daily_plan import PRIO_DECISIVE

    scheduler = TaskScheduler(_FakeCtx())
    advance = MagicMock(side_effect=[None, DecisiveResult.CHAPTER_CLEAR])
    reenter = RepairOutcome(RepairStatus.REENTER)

    def dispatch() -> RepairOutcome:
        assert [task.priority for task in scheduler._queue] == [PRIO_DECISIVE]
        return reenter

    resume = MagicMock()
    assert (
        scheduler.run_decisive(
            advance,
            lambda: RepairOutcome(RepairStatus.NEEDS_BATH, resume_immediately=True),
            dispatch,
            resume,
        )
        is DecisiveResult.CHAPTER_CLEAR
    )
    assert not scheduler._queue
    assert advance.call_count == 2
    resume.assert_called_once_with(reenter)


def test_decisive_mode_only_registers_enabled_dailies() -> None:
    from autowsgr.infra.config import DailyAutomationConfig

    cfg = DailyAutomationConfig(
        auto_expedition=True,
        auto_exercise=False,
        auto_battle=False,
        auto_gain_bonus=False,
        auto_bath_repair=False,
        auto_normal_fight=True,
        normal_fight_tasks=['示例计划'],
    )
    settings = MagicMock(daily_automation=cfg)
    scheduler = TaskScheduler.for_decisive(_FakeCtx(), user_config=settings)
    assert [trigger.name for trigger in scheduler._triggers] == ['远征']


@pytest.mark.parametrize(('decisive', 'cooldown'), [(False, 60), (True, 600)])
def test_exercise_retries_after_unresponsive_rival(
    decisive: bool, cooldown: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.ops.exercise import ExerciseOnceRunner
    from autowsgr.scheduler import build_daily_plan, triggers

    ctx = _FakeCtx()
    ctx.ctrl = MagicMock()
    cfg = DailyAutomationConfig(
        auto_exercise=True,
        auto_battle=False,
        auto_expedition=False,
        auto_gain_bonus=False,
        auto_normal_fight=False,
        auto_bath_repair=False,
    )
    clock = MagicMock()
    clock.monotonic.return_value = 100.0
    clock.localtime.return_value.tm_hour = 12
    monkeypatch.setattr(triggers, 'time', clock)
    run = MagicMock(
        side_effect=[
            CombatResult(flag=ConditionFlag.ACTION_FAILED),
            CombatResult(flag=ConditionFlag.SKIP_FIGHT),
        ]
    )
    monkeypatch.setattr(ExerciseOnceRunner, 'run', run)
    scheduler = TaskScheduler(ctx)
    build_daily_plan(
        scheduler, ctx, user_config=MagicMock(daily_automation=cfg), decisive_session=decisive
    )
    assert scheduler._run_ready()
    clock.monotonic.return_value += cooldown - 1
    assert not scheduler._run_ready()
    clock.monotonic.return_value += 1
    assert scheduler._run_ready()
    clock.monotonic.return_value += cooldown
    assert not scheduler._run_ready()
    assert run.call_count == 2


def test_daily_fights_only_run_during_repair_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """决战派修和续战优先。等待期间的战役、演习失败后不能一直重试。"""
    import time

    from autowsgr.infra.config import DailyAutomationConfig
    from autowsgr.ops.decisive.controller import DecisiveResult
    from autowsgr.ops.decisive.repair import RepairOutcome, RepairStatus

    cfg = DailyAutomationConfig(
        auto_battle=True,
        auto_exercise=True,
        auto_expedition=False,
        auto_gain_bonus=False,
        auto_bath_repair=False,
    )
    ctx = _FakeCtx()
    scheduler = TaskScheduler.for_decisive(ctx, user_config=MagicMock(daily_automation=cfg))
    order: list[str] = []
    clock = 100.0
    monkeypatch.setattr(time, 'monotonic', lambda: clock)

    def wait(seconds: float) -> None:
        nonlocal clock
        assert seconds > 0
        clock += seconds

    monkeypatch.setattr(ctx.stop_event, 'wait', wait)

    def fail(name: str) -> CombatResult:
        order.append(name)
        if len(order) > 4:
            ctx.stop_event.set()
        return CombatResult(flag=ConditionFlag.ACTION_FAILED)

    for trigger in scheduler._triggers:
        runner = types.SimpleNamespace(run=lambda name=trigger.name: fail(name))
        monkeypatch.setattr(trigger, '_task_factory', lambda _ctx, task=runner: task)

    def advance() -> DecisiveResult | None:
        order.append('决战')
        return None if len(order) == 1 else DecisiveResult.CHAPTER_CLEAR

    def dispatch() -> RepairOutcome:
        order.append('派修')
        return RepairOutcome(RepairStatus.WAITING, wait_seconds=10)

    actions = [RepairOutcome(RepairStatus.NEEDS_BATH), RepairOutcome(RepairStatus.REENTER)]
    result = scheduler.run_decisive(
        advance, MagicMock(side_effect=actions), dispatch, MagicMock(), park=lambda: True
    )
    assert result is DecisiveResult.CHAPTER_CLEAR
    assert order == ['决战', '派修', *(trigger.name for trigger in scheduler._triggers), '决战']
    clock += 600
    assert all(trigger.should_fire(ctx) is not None for trigger in scheduler._triggers)


def test_pending_normal_fight_survives_midnight_without_duplicate() -> None:
    plan = NormalFightPlan(factory=lambda _ctx: object(), name='x', fleet_id=1, target=1)
    trigger = NormalFightTrigger(priority=100, name='常规战', plans=[plan])
    ctx = _FakeCtx()
    pending = trigger.should_fire(ctx)
    trigger.reset()
    assert trigger.should_fire(ctx) is None
    assert pending is not None
    assert pending.on_done is not None
    pending.on_done(CombatResult(flag=ConditionFlag.OPERATION_SUCCESS))
    assert plan.completed == 1
