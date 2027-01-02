"""基础任务调度器 — 按顺序执行提交的战斗任务，定时插入远征检查。

使用方式::

    from autowsgr.scheduler import launch, TaskScheduler, FightTask

    ctx = launch("user_settings.yaml")

    scheduler = TaskScheduler(ctx, expedition_interval=15 * 60)
    scheduler.add(FightTask(runner=my_event_runner, times=30))
    scheduler.add(FightTask(runner=my_normal_runner, times=5))
    scheduler.run()

调度逻辑:

1. 按提交顺序依次执行每个 ``FightTask``
2. 每个 task 内循环执行 ``runner.run()``，直到达到指定次数或船坞满
3. 每次战斗完成后检查距上次远征收取是否超过 ``expedition_interval``，
   若超过则插入一次 ``collect_expedition``
4. 所有 task 执行完毕后调度器退出
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from autowsgr.combat import CombatResult
from autowsgr.infra.logger import get_logger
from autowsgr.scheduler.retry import FailureBackoff
from autowsgr.types import ConditionFlag


if TYPE_CHECKING:
    from collections.abc import Callable

    from autowsgr.context import GameContext
    from autowsgr.infra.config import UserConfig
    from autowsgr.ops.decisive.controller import DecisiveResult
    from autowsgr.ops.decisive.repair import RepairOutcome
    from autowsgr.scheduler.decisive import ScheduledAction
    from autowsgr.scheduler.triggers import Trigger

_log = get_logger('scheduler')


# ═══════════════════════════════════════════════════════════════════════════════
# Runner 协议
# ═══════════════════════════════════════════════════════════════════════════════


@runtime_checkable
class FightRunnerProtocol(Protocol):
    """所有战斗执行器的公共协议。

    要求实现 ``run() → CombatResult``。
    :class:`EventFightRunner`, :class:`NormalFightRunner` 天然满足。
    :class:`CampaignRunner`, :class:`ExerciseRunner` 返回 ``list[CombatResult]``，
    需要通过 :class:`BatchRunnerAdapter` 适配。
    """

    def run(self) -> CombatResult: ...


@runtime_checkable
class _BatchRunner(Protocol):
    def run(self) -> CombatResult | list[CombatResult]: ...


class BatchRunnerAdapter:
    """将 runner 输出规范化为完整的 ``list[CombatResult]``。

    适用于 :class:`CampaignRunner` (内部自带循环，每次 ``run()`` 已执行多场)
    和 :class:`ExerciseRunner`。
    """

    def __init__(self, inner: object) -> None:
        if not isinstance(inner, _BatchRunner):
            raise TypeError(f'{type(inner).__name__} 没有 run() 方法')
        self._inner = inner

    def run(self) -> list[CombatResult]:
        results = self._inner.run()
        if isinstance(results, list):
            return results
        return [results]


# ═══════════════════════════════════════════════════════════════════════════════
# 战斗任务
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class FightTask:
    """一个战斗任务。

    Parameters
    ----------
    runner:
        战斗执行器实例。需满足 ``run() → CombatResult`` 协议。
        对于 ``CampaignRunner`` / ``ExerciseRunner``（返回 list），
        可传原始 runner，调度器会自动包装。
    times:
        执行次数。``CampaignRunner`` 自带 times 时此处设 1 即可。
    name:
        任务名称（用于日志），留空则自动推导。
    priority:
        优先级（数值越小越先执行），用于 ``run_daily`` 触发器队列排序。默认 50。
    on_done:
        每场战斗结束后的回调（接收 ``CombatResult``）。触发器用它更新
        ``_idle`` / ``_exhausted`` 等内部状态。
    """

    runner: object
    times: int = 1
    name: str = ''
    priority: int = 50
    on_done: Callable[[CombatResult], None] | None = None

    # 运行时状态
    completed: int = field(default=0, init=False, repr=False)
    results: list[CombatResult] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        if not self.name:
            self.name = type(self.runner).__name__


# ═══════════════════════════════════════════════════════════════════════════════
# 调度器
# ═══════════════════════════════════════════════════════════════════════════════


class TaskScheduler:
    """基础任务调度器。

    Parameters
    ----------
    ctx:
        游戏上下文 (用于远征检查)。
    expedition_interval:
        远征检查间隔 (秒)。默认 ``900`` (15 分钟)。
        设为 ``0`` 或负数则禁用自动远征。
    """

    def __init__(
        self,
        ctx: GameContext,
        *,
        expedition_interval: float = 900.0,
        idle_sleep: float = 5.0,
        checkpoint: Callable[[], None] | None = None,
    ) -> None:
        self._checkpoint = checkpoint
        self._ctx = ctx
        self._expedition_interval = expedition_interval
        self._idle_sleep = idle_sleep
        self._tasks: list[FightTask] = []
        self._last_expedition_time: float = 0.0
        self._overlay_backoff = FailureBackoff()
        # 触发器调度 (auto_daily 长期挂机)
        self._triggers: list[Trigger] = []
        self._queue: list[FightTask | ScheduledAction] = []
        self._last_date: date = date.today()  # noqa: DTZ011  # 跨日按本地墙上时钟 (游戏 0 点刷新)

    # ── 任务管理 ──

    def add(self, task: FightTask) -> TaskScheduler:
        """添加一个战斗任务。支持链式调用。"""
        self._tasks.append(task)
        _log.info(
            '[Scheduler] 添加任务: {} x{}',
            task.name,
            task.times,
        )
        return self

    @property
    def tasks(self) -> list[FightTask]:
        """当前任务列表 (只读副本)。"""
        return list(self._tasks)

    # ── 执行 ──

    def run(self) -> list[FightTask]:
        """按顺序执行所有任务。

        Returns
        -------
        list[FightTask]
            执行完毕的任务列表 (包含结果)。
        """
        if not self._tasks:
            _log.warning('[Scheduler] 无任务，直接退出')
            return []

        _log.info(
            '[Scheduler] 开始调度: {} 个任务',
            len(self._tasks),
        )
        self._last_expedition_time = time.monotonic()

        for i, task in enumerate(self._tasks):
            _log.info(
                '[Scheduler] ── 任务 {}/{}: {} x{} ──',
                i + 1,
                len(self._tasks),
                task.name,
                task.times,
            )
            self._ensure_main_page_clean()
            self._run_task(task)

        self._print_summary()
        return list(self._tasks)

    def run_decisive(
        self,
        advance: Callable[[], DecisiveResult | None],
        next_repair: Callable[[], RepairOutcome],
        dispatch: Callable[[], RepairOutcome],
        resume: Callable[[RepairOutcome], None],
        *,
        park: Callable[[], bool] | None = None,
    ) -> DecisiveResult:
        """将一轮决战的节点和维修放进日常任务的同一队列，到大关结算后返回。"""
        from autowsgr.ops.decisive.controller import DecisiveResult
        from autowsgr.scheduler.decisive import DecisiveRound

        chapter = DecisiveRound(self, advance, next_repair, dispatch, resume, park)
        stop = self._ctx.stop_event
        self._enqueue(chapter.node)
        try:
            while not stop.is_set() and chapter.result is None:
                chapter.wake_if_due()
                if chapter.result is not None or stop.is_set():
                    break
                if self._run_ready(chapter.select) or stop.is_set():
                    continue
                # 等待期间设备空闲，仍按日常调度间隔检查远征、奖励等触发器。
                if chapter.wake_at is None:
                    raise RuntimeError('决战缺少待执行的任务或维修结束时间')
                delay = max(0.0, chapter.wake_at - time.monotonic())
                stop.wait(min(self._idle_sleep, delay) if self._triggers else delay)
            return chapter.result if chapter.result is not None else DecisiveResult.STOPPED
        finally:
            self._discard(chapter.node)
            self._discard(chapter.repair)

    @classmethod
    def for_decisive(
        cls, ctx: GameContext, *, user_config: UserConfig | None = None
    ) -> TaskScheduler:
        """构建决战会话。跨轮复用，保留日常触发器的时钟和未完成任务。"""
        from autowsgr.scheduler.daily_plan import build_daily_plan

        scheduler = cls(ctx, expedition_interval=0)
        build_daily_plan(scheduler, ctx, decisive_session=True, user_config=user_config)
        return scheduler

    def _ensure_main_page_clean(self) -> None:
        """常驻弹窗检查: 每日首次消除主页面浮层 (新闻公告 / 每日签到 / 活动预约)。

        在任务执行前、挂机等待时调用; 内部由
        :func:`autowsgr.ops.startup.handle_daily_overlays` 的时间戳 gate 短路:
        每天 0 点后第一次调用才真正截图检测并消除, 当天已处理过则直接返回,
        不干扰正常流程。
        """
        # 等待战斗重试时队列可能为空，不能每次空闲轮询都重试同一个关不掉的弹窗。
        if time.monotonic() < self._overlay_backoff.retry_at:
            return
        try:
            from autowsgr.ops.startup import handle_daily_overlays

            handle_daily_overlays(self._ctx)
        except Exception as exc:
            delay = self._overlay_backoff.fail(time.monotonic())
            _log.opt(exception=True).warning(
                '[Scheduler] 主页面浮层检查失败，{:.0f} 秒后重试: {}',
                delay,
                exc,
            )
        else:
            self._overlay_backoff.reset()

    def _run_task(self, task: FightTask, *, check_expedition: bool = True) -> None:
        """执行单个任务的全部轮次。"""
        # 统一用 BatchRunnerAdapter 包装: 完整保留 run()→list[CombatResult],
        # 对 run()→单个 CombatResult 规范化为单元素列表, 兼容两类 runner
        # (CampaignRunner / ExerciseRunner 返回 list, 其余返回单个)。
        # 不能靠 isinstance(FightRunnerProtocol) 判断: @runtime_checkable 不检查
        # 返回类型, CampaignRunner 有 run() 方法即被误判满足协议而跳过适配
        # (曾致战役 on_done 回调 'list' object has no attribute 'flag' 崩溃)。
        runner = BatchRunnerAdapter(task.runner)

        self._ctx.active_fight_tasks += 1
        try:
            # 按「真实开打的轮次」计数: 解装完毕的船坞满轮 (DOCK_FULL +
            # dock_full_destroyed, 本轮未开打) 不占次数, 立即重试; 否则打满
            # task.times 轮为止
            rounds = 0
            while rounds < task.times:
                if self._ctx.stop_event.is_set():
                    _log.info('[Scheduler] {} 检测到停止信号, 中断', task.name)
                    break

                _log.info(
                    '[Scheduler] {} 第 {}/{} 次',
                    task.name,
                    rounds + 1,
                    task.times,
                )

                # 远征检查 (战斗前) — 仅旧 run() 路径有效;run_daily() 下由触发器接管
                if check_expedition:
                    self._maybe_collect_expedition()

                try:
                    results = runner.run()
                except Exception as exc:
                    # 子任务异常: 结束本子任务, 不崩溃主循环。ACTION_FAILED 不属
                    # 于任何触发器的成功/耗尽标志, 故 on_done 不会计入战斗次数、
                    # 不会误判耗尽 —— 远征出错等下次定时重试, 战斗出错不扣次数。
                    _log.opt(exception=True).error(
                        '[Scheduler] {} 第 {} 次异常, 结束本子任务: {}',
                        task.name,
                        rounds + 1,
                        exc,
                    )
                    results = [CombatResult(flag=ConditionFlag.ACTION_FAILED)]

                if not results:
                    _log.error(
                        '[Scheduler] {} 第 {} 次未执行任何战斗',
                        task.name,
                        rounds + 1,
                    )
                    results = [CombatResult(flag=ConditionFlag.ACTION_FAILED)]

                task.results.extend(results)

                # 本轮全部为「解装完毕的船坞满」→ 未开打, 不占轮次,
                # on_done 后立即重试 (下轮 run 重新导航进图)
                dock_resolved = results and all(
                    r.flag == ConditionFlag.DOCK_FULL and r.dock_full_destroyed for r in results
                )
                if not dock_resolved:
                    rounds += 1
                    task.completed = rounds

                # 通知触发器更新状态 (auto_daily 触发器调度用)
                for result in results:
                    if task.on_done is not None:
                        try:
                            task.on_done(result)
                        except Exception as exc:
                            _log.opt(exception=True).warning(
                                '[Scheduler] {} on_done 回调异常: {}',
                                task.name,
                                exc,
                            )

                    _log.info(
                        '[Scheduler] {} [{}/{}] → {}{}',
                        task.name,
                        task.completed,
                        task.times,
                        result.flag.value if result.flag else 'N/A',
                        ' (解装完毕, 重试)' if dock_resolved else '',
                    )

                # 船坞满且未解装 → 停止当前任务 (解装完毕的轮不进此分支,
                # 循环自然进入下一轮重试)
                if any(
                    r.flag == ConditionFlag.DOCK_FULL and not r.dock_full_destroyed for r in results
                ):
                    _log.warning(
                        '[Scheduler] {} 船坞已满且无法解装, 跳过剩余 {} 次',
                        task.name,
                        task.times - task.completed,
                    )
                    break
        finally:
            self._ctx.active_fight_tasks -= 1

    # ═══════════════════════════════════════════════════════════════════════════════
    # 触发器调度 (auto_daily 长期挂机)
    # ═══════════════════════════════════════════════════════════════════════════════

    def register_trigger(self, trigger: Trigger) -> TaskScheduler:
        """注册一个触发器。支持链式调用。"""
        self._triggers.append(trigger)
        _log.info(
            '[Scheduler] 注册触发器: {} (prio={})',
            trigger.name,
            trigger.priority,
        )
        return self

    def run_daily(self, *, until: Callable[[], bool] | None = None) -> None:
        """触发器驱动的长期挂机主循环 (auto_daily)。

        一次性计划可传入 ``until``，启动校准后及每轮派发前同步检查。
        返回真则置停止信号并结束调度，异常直接交给调用方。外部停止信号优先。

        循环逻辑::

            while not stop_event:
                1. 检测跨日 → reset 所有触发器 (战役 _exhausted / 常规战计数清零)
                2. 询问每个触发器 should_fire → 命中的任务按 priority 入队
                3. 队首有任务 → 执行，队列空 → 等待停止信号或 idle_sleep 超时

        与 :meth:`run` 的区别:后者顺序执行预提交任务后退出;
        本方法由触发器持续产出任务,适合全天 / 跨日挂机。
        """
        _log.info(
            '[Scheduler] 开始触发器调度: {} 个触发器',
            len(self._triggers),
        )
        self._last_date = date.today()  # noqa: DTZ011  # 本地墙上时钟
        # 启动时校准每日掉落计数器 (避免首次常规战误触发, 见 _sync_initial_counts)
        self._sync_initial_counts()

        while not self._ctx.stop_event.is_set():
            if until is not None and until():
                self._ctx.stop_event.set()
                break
            if not self._run_ready():
                # 队列空:所有触发器暂无任务 (常规战打满 / 只等远征定时) → 挂机等待
                # 挂机期间顺带做常驻弹窗检查, 保证回到主页面时浮层不残留
                self._ensure_main_page_clean()
                self._ctx.stop_event.wait(self._idle_sleep)

        _log.info('[Scheduler] 收到停止信号, 调度结束')
        self._print_summary()

    def _run_ready(
        self,
        select: Callable[[FightTask | ScheduledAction], FightTask | ScheduledAction] | None = None,
    ) -> bool:
        """收集触发器产出的任务，串行执行一次。现场安全交接后才取走队首。"""
        if self._checkpoint is not None:
            self._checkpoint()
            if self._ctx.stop_event.is_set():
                return False
        self._check_daily_reset()
        for trigger in self._triggers:
            try:
                task = trigger.should_fire(self._ctx)
            except Exception as exc:
                _log.opt(exception=True).warning(
                    '[Scheduler] 触发器 {} 异常: {}', trigger.name, exc
                )
                continue
            if task is not None:
                self._enqueue(task)
        if not self._queue or self._ctx.stop_event.is_set():
            return False
        selected = self._queue[0]
        if select is not None:
            selected = select(selected)
        if self._ctx.stop_event.is_set():
            return True
        self._discard(selected)
        if not isinstance(selected, FightTask):
            selected.run()
            return True
        try:
            self._run_task(selected, check_expedition=False)
        except Exception as exc:
            _log.opt(exception=True).error('[Scheduler] 子任务 {} 执行崩溃: {}', selected.name, exc)
            if selected.on_done is not None:
                try:
                    selected.on_done(CombatResult(flag=ConditionFlag.ACTION_FAILED))
                except Exception as error:
                    _log.warning('[Scheduler] {} 结束回调失败: {}', selected.name, error)
        return True

    def _enqueue(self, task: FightTask | ScheduledAction) -> None:
        """按 priority 插入队列 (数值小先出;同 priority FIFO)。"""
        idx = len(self._queue)
        for i, existing in enumerate(self._queue):
            if existing is task:
                return
            if existing.priority > task.priority:
                idx = i
                break
        self._queue.insert(idx, task)
        _log.debug(
            '[Scheduler] 入队: {} (prio={}, 队列长度={})',
            task.name,
            task.priority,
            len(self._queue),
        )

    def _discard(self, task: FightTask | ScheduledAction) -> None:
        self._queue[:] = [queued for queued in self._queue if queued is not task]

    def _dequeue(self) -> FightTask | ScheduledAction | None:
        """取出队首任务 (priority 最小者)。"""
        if not self._queue:
            return None
        return self._queue.pop(0)

    def _check_daily_reset(self) -> None:
        """检测跨日 (0 点) → 通知所有触发器 reset。

        游戏每日 0 点刷新战役次数、演习时段、掉落上限。
        大部分由游戏自身重置 (脚本每次读画面值);脚本只需 reset 自身状态
        (战役 _exhausted、常规战完成计数、ctx 每日计数器)。
        """
        today = date.today()  # noqa: DTZ011  # 本地墙上时钟 (跨日检测)
        if today == self._last_date:
            return
        _log.info(
            '[Scheduler] 检测到跨日 ({} → {}), 重置触发器',
            self._last_date,
            today,
        )
        for trigger in self._triggers:
            try:
                trigger.reset()
            except Exception as exc:
                _log.opt(exception=True).warning(
                    '[Scheduler] 触发器 {} reset 异常: {}',
                    trigger.name,
                    exc,
                )
        # 清零 ctx 每日计数器 (掉落 / 快修累计)
        self._ctx.dropped_ship_count = 0
        self._ctx.dropped_loot_count = 0
        self._ctx.quick_repair_used = 0
        self._overlay_backoff.reset()
        self._last_date = today

    # ── 启动校准 ──

    def _sync_initial_counts(self) -> None:
        """启动时校准每日掉落计数器, 避免常规战误触发。

        仅当启用了 ``stop_max_ship`` / ``stop_max_loot`` (二者依赖 ``ctx`` 每日
        计数器判断是否达上限) 时执行; 否则跳过 (常规战无限打, 计数器无需校准)。

        ``ctx.dropped_ship_count`` / ``dropped_loot_count`` 初始为 0; 若不同步,
        首次 :meth:`NormalFightTrigger.should_fire` 会因 ``0 >= limit`` 为假而误
        产出一场常规战 (即使游戏内已达上限)。

        校准失败 (OCR 引擎不可用 / 导航异常) **不降级** —— 战斗未必掉落, 降级
        靠首场战斗自行校准不可靠 (计数器可能一直为 0 → 持续误触发)。改为直接
        禁用依赖计数器的常规战触发器并提示用户, 不阻塞主循环。
        """
        da = self._ctx.config.daily_automation
        if da is None or not (da.stop_max_ship or da.stop_max_loot):
            return
        try:
            counts = self._ctx.sync_daily_drop_counts()
            if da.stop_max_ship and counts.ship is None:
                raise RuntimeError('未能识别今日舰船数量')
            if da.stop_max_loot and counts.loot is None:
                raise RuntimeError('未能识别今日战利品数量')
        except Exception as exc:
            _log.opt(exception=True).error(
                '[Scheduler] 每日掉落计数器校准失败, 已禁用常规战触发器以避免误触发: {}',
                exc,
            )
            _log.error(
                '[Scheduler] 请检查 OCR 引擎 (ocr_backend) 与截图/导航是否正常后重启脚本',
            )
            self._disable_normal_fight(reason=str(exc))

    def _disable_normal_fight(self, reason: str) -> None:
        """禁用所有常规战触发器 (计数器无法校准时, 避免误触发)。"""
        from autowsgr.scheduler.triggers import NormalFightTrigger

        for trigger in self._triggers:
            if isinstance(trigger, NormalFightTrigger):
                trigger.disable(reason=reason)

    # ── 远征检查 ──

    def _maybe_collect_expedition(self) -> None:
        """若距上次远征检查超过 interval，执行一次收取。"""
        if self._expedition_interval <= 0:
            return

        elapsed = time.monotonic() - self._last_expedition_time
        if elapsed < self._expedition_interval:
            return

        _log.info(
            '[Scheduler] 远征检查 (距上次 {:.0f}s)',
            elapsed,
        )
        try:
            from autowsgr.ops.expedition import collect_expedition

            collect_expedition(self._ctx)
        except Exception as exc:
            _log.opt(exception=True).warning(
                '[Scheduler] 远征检查失败: {}',
                exc,
            )

        self._last_expedition_time = time.monotonic()

    # ── 汇总 ──

    def _print_summary(self) -> None:
        """打印执行汇总。"""
        _log.info('[Scheduler] ' + '=' * 50)
        _log.info('[Scheduler] 调度完成')

        total_fights = 0
        total_success = 0

        for task in self._tasks:
            success = sum(1 for r in task.results if r.flag == ConditionFlag.OPERATION_SUCCESS)
            total_fights += len(task.results)
            total_success += success
            _log.info(
                '[Scheduler]   {} : {}/{} 次执行, {} 场结果, {} 成功',
                task.name,
                task.completed,
                task.times,
                len(task.results),
                success,
            )

        _log.info(
            '[Scheduler] 总计: {} 场战斗, {} 成功',
            total_fights,
            total_success,
        )
        _log.info('[Scheduler] ' + '=' * 50)
