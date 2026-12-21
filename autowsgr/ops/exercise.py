"""演习战斗操作。

TODO: 支持细化规则刷新对手
TODO: 支持细化阵形规则
TODO: 修船逻辑
涉及跨页面操作: 主页面 → 地图页面(演习面板) → 出征准备 → 战斗 → 演习页面。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from autowsgr.combat import CombatMode, CombatPlan, CombatResult, NodeDecision, run_combat
from autowsgr.infra.logger import get_logger
from autowsgr.ops.navigate import goto_page
from autowsgr.types import ConditionFlag, Formation, PageName, ShipDamageState
from autowsgr.ui import BattlePreparationPage, MapPage, MapPanel
from autowsgr.ui.map.panels.exercise import ExerciseSelectionTimeoutError


if TYPE_CHECKING:
    from autowsgr.context import GameContext


_log = get_logger('ops')

# ═══════════════════════════════════════════════════════════════════════════════
# 配置
# ═══════════════════════════════════════════════════════════════════════════════


class ExerciseRunner:
    """演习战斗执行器。"""

    def __init__(
        self,
        ctx: GameContext,
        fleet_id: int = 1,
    ) -> None:
        self._ctx = ctx
        self._ctrl = ctx.ctrl
        self._fleet_id = fleet_id

    # ── 公共接口 ──

    def run(self) -> list[CombatResult]:
        """执行完整的演习流程。

        Returns
        -------
        list[CombatResult]
            每次演习的战斗结果列表。
        """
        _log.info('[OPS] 开始演习流程')
        results = self._run_available(once=False)
        _log.info('[OPS] 演习流程结束, 共完成 {} 场', len(results))
        return results

    def _run_available(self, *, once: bool) -> list[CombatResult]:
        """按顺序复核候选，只在确认仍处于列表时尝试下一位。"""
        self._enter_exercise_page()
        rivals_status = MapPage(self._ctx).get_exercise_rival_status()
        _log.info('[OPS] 当前可挑战对手: {}', rivals_status)
        results = []
        last_error = None
        for index, available in enumerate(rivals_status.rivals, start=1):
            if not available:
                continue
            try:
                result = self._challenge_rival(index)
            except ExerciseSelectionTimeoutError as exc:
                _log.warning('[OPS] {}，跳过该对手', exc)
                last_error = exc
                continue
            if result is not None:
                results.append(result)
                if once:
                    break
        if not results and last_error is not None:
            raise last_error
        return results

    # ── 导航 ──

    def _enter_exercise_page(self) -> None:
        """导航到地图页面的演习面板。"""
        goto_page(self._ctx, PageName.MAP)
        map_page = MapPage(self._ctx)
        map_page.switch_panel(MapPanel.EXERCISE)
        time.sleep(1.0)

    # ── 对手选择 ──

    def _challenge_rival(self, rival: int) -> CombatResult | None:
        """挑战一个对手。复核时已不可挑战则跳过，不生成战斗结果。"""
        if rival < 1 or rival > 5:
            raise ValueError(f'无效的对手索引: {rival} (应在 1-5 之间)')
        self._enter_exercise_page()
        _log.info('[OPS] 选择对手 {}', rival)
        map_page = MapPage(self._ctx)
        if not map_page.challenge_rival(rival):
            return None
        ship_stats = self._prepare_for_battle()
        return self._do_combat(ship_stats)

    # ── 出征准备 ──

    def _prepare_for_battle(self) -> list[ShipDamageState]:
        """在出征准备页面执行舰队选择和修理。"""
        time.sleep(1.0)
        page = BattlePreparationPage(self._ctx)

        # 选择舰队
        page.select_fleet(self._fleet_id)
        time.sleep(0.5)

        screen = self._ctrl.screenshot()
        damage = page.detect_ship_damage(screen)
        ship_stats = [damage.get(i, ShipDamageState.NORMAL) for i in range(6)]

        # 出征
        page.start_battle()
        time.sleep(1.0)
        return ship_stats

    # ── 战斗 ──

    def _do_combat(self, ship_stats: list[ShipDamageState]) -> CombatResult:
        """构建 CombatPlan 并执行战斗。"""
        _log.debug('[OPS] 演习战斗开始')
        plan = CombatPlan(
            name='演习',
            mode=CombatMode.EXERCISE,
            default_node=NodeDecision(formation=Formation.single_column, night=True),
        )

        result = run_combat(
            self._ctx,
            plan,
            ship_stats=ship_stats,
        )
        _log.debug('[OPS] 演习战斗结束')
        return result


class ExerciseOnceRunner(ExerciseRunner):
    """单次演习执行器 (auto_daily 触发器用)。

    与 :class:`ExerciseRunner` 不同: 每次 :meth:`run` 只挑战**一个**可用的对手,
    无可用对手时返回 ``SKIP_FIGHT`` —— 供 :class:`~autowsgr.scheduler.triggers.ExerciseTrigger`
    判定本时段已打满 (跨时段再 reset)。

    这样把「打完 5 场」从 runner 内部循环上移到触发器层, 场与场之间允许
    远征等高优先级任务插队。
    """

    # 单场调度返回一场结果，父类返回批次列表。
    def run(self) -> CombatResult:  # ty: ignore[incompatible-method-override]
        """挑战下一个可用对手。只有确认没有对手时才返回 SKIP_FIGHT。"""
        try:
            results = self._run_available(once=True)
        except ExerciseSelectionTimeoutError:
            return CombatResult(flag=ConditionFlag.ACTION_FAILED)
        if results:
            return results[0]
        _log.info('[OPS] 无可挑战对手, 本时段演习已打满')
        return CombatResult(flag=ConditionFlag.SKIP_FIGHT)


def run_exercise(
    ctx: GameContext,
    fleet_id: int = 1,
    rival: int | None = 1,
) -> list[CombatResult]:
    """指定对手不可挑战时返回空列表，传入 None 时挑战全部可用对手。"""
    runner = ExerciseRunner(ctx, fleet_id)
    if rival is None:
        return runner.run()
    result = runner._challenge_rival(rival)
    return [result] if result is not None else []
