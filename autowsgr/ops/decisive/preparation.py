"""决战准备阶段的库存核对、编队、维修与进度交接。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from autowsgr.constants import ship_name_identity
from autowsgr.infra import ActionFailedError
from autowsgr.ops.decisive.base import DecisiveBase
from autowsgr.ops.decisive.repair import RepairOutcome, RepairStatus
from autowsgr.types import DecisivePhase, ShipDamageState


if TYPE_CHECKING:
    from autowsgr.ui.decisive.preparation import DecisiveBattlePreparationPage, RepairSnapshot


class DecisivePreparationOps(DecisiveBase):
    """在同一小关内校验编队，与维修协调器共享已确认的舰船身份。"""

    def _sync_ship_states(self) -> None:
        """将 ship_stats 同步到 ctx.ship_registry。"""
        for i, stat in enumerate(self._state.ship_stats):
            idx = i + 1
            if idx < len(self._state.fleet):
                name = self._state.fleet[idx]
                if name and stat != ShipDamageState.NO_SHIP:
                    self._ctx.update_ship_damage(name, stat)

    def _refresh_inventory(self) -> None:
        """返回地图后更新当前编队及选船列表首屏读到的舰船。"""
        self._inventory_refresh_required = True
        if self._ctx.stop_event.is_set():
            raise InterruptedError('核实决战库存前收到停止请求')

        def observe_repairing(name: str) -> None:
            # 扫描库存可能耗时，从首次读到在修标记起计时；到期复核使用准备页新帧。
            if ship_name_identity(name) not in self._repairs.due_identities:
                self._repairs.observe_inventory(
                    [name],
                    chapter=self._state.chapter,
                    stage=self._state.stage,
                    damage={name: ShipDamageState.REPAIRING},
                )

        fleet, damage, all_ships = self._map.check_fleet(observe_repairing)
        if len(fleet) != 6 or any(
            name is not None and (not isinstance(name, str) or not name) for name in fleet
        ):
            raise ValueError('未能识别当前编队的全部舰船名称')
        ships = set(all_ships)
        if any(not isinstance(name, str) or not name for name in ships) or not {
            name for name in fleet if name
        }.issubset(ships):
            raise ValueError('可选舰船记录与当前编队不一致')
        if any(
            name and damage.get(slot) in (None, ShipDamageState.NO_SHIP)
            for slot, name in enumerate(fleet)
        ):
            raise ValueError('未能确认当前编队中全部舰船的损伤状态')
        # 首屏可能看不到上次确认的候补；本小关已实见的舰船仍可参与编队。
        ships.update(self._repairs.acquired)
        new_fleet = [''] + [name or '' for name in fleet]
        stats = [
            damage[slot] if name else ShipDamageState.NO_SHIP for slot, name in enumerate(fleet)
        ]
        if self._ctx.stop_event.is_set():
            raise InterruptedError('核对已获得的决战舰船时收到停止请求，保留上次的编队和舰船记录')
        previous = self._state.ships, self._state.fleet, self._state.ship_stats
        self._state.ships, self._state.fleet, self._state.ship_stats = ships, new_fleet, stats
        try:
            self._sync_ship_states()
            self._repairs.observe_inventory(
                ships,
                chapter=self._state.chapter,
                stage=self._state.stage,
                damage={
                    name: stats[i]
                    for i, name in enumerate(fleet)
                    if name and ship_name_identity(name) not in self._repairs.due_identities
                },
            )
        except Exception:
            self._state.ships, self._state.fleet, self._state.ship_stats = previous
            raise
        # 购舰已由本次扫描确认入库，判重不再需要待确认记录。
        self._state.pending_purchases.clear()
        self._inventory_refresh_required = False

    def _verify_prepared_fleet(
        self, page: DecisiveBattlePreparationPage, target: list[str], *, force_change: bool = False
    ) -> RepairSnapshot:
        """换船后从新画面核对整队舰名、顺序和血量。"""
        self._inventory_refresh_required = True
        if self._ctx.stop_event.is_set():
            raise InterruptedError('更换决战编队前收到停止请求')
        changed = force_change or self._state.fleet != target
        if changed and not page.change_fleet(None, target[1:]):
            raise RuntimeError('决战编队更换未成功，停止并保留现场')
        snapshot = self._repairs.read_complete_snapshot(page, fresh=True)
        names, _ = snapshot
        if list(map(ship_name_identity, names)) != list(map(ship_name_identity, target[1:])):
            raise RuntimeError('换船后未能确认实际编队中的舰船名称和顺序')
        if self._ctx.stop_event.is_set():
            raise InterruptedError('核实决战编队时收到停止请求')
        self._state.fleet = [''] + [name or '' for name in names]
        self._inventory_refresh_required = False
        return snapshot

    def _prepare_available_fleet(self, page: DecisiveBattlePreparationPage) -> bool:
        """检查主力和候补舰的伤情，选出本小关出征所需的舰船。"""
        snapshot = self._observe_repairs(page)
        snapshot = self._review_due_reserves(page, snapshot)

        # 替补也可能正在维修。换入后重读健康状态，必要时再选下一艘。
        tried = set()
        while True:
            if self._repairs.needs_dispatch:
                self._leave_for_repairs(page)
                return False
            best_fleet = self._logic.get_best_fleet(
                self._repairs.blocked_identities, self._repairs.damaged_identities
            )
            if sum(bool(name) for name in best_fleet) < self._repairs.target_size:
                if self._prepare_repairs(page, snapshot):
                    raise RuntimeError(f'可选舰船不足 {self._repairs.target_size} 艘，无法出征')
                return False
            key = tuple(map(ship_name_identity, best_fleet[1:]))
            if key == tuple(map(ship_name_identity, snapshot[0])):
                return self._prepare_repairs(page, snapshot)
            if key in tried:
                raise RuntimeError('决战编队反复变化，保留现场')
            tried.add(key)
            snapshot = self._verify_prepared_fleet(page, best_fleet)
            self._observe_repairs(page, snapshot)

    def _review_due_reserves(
        self, page: DecisiveBattlePreparationPage, snapshot: RepairSnapshot
    ) -> RepairSnapshot:
        """到了复查时间，把候补舰临时换入编队，核对它的舰名和伤情。"""
        due = self._repairs.due_identities
        for name in sorted(self._state.ships):
            identity = ship_name_identity(name)
            if identity not in due or identity in {
                ship_name_identity(n) for n in self._state.fleet
            }:
                continue
            target = self._state.fleet.copy()
            slot = next((i for i in range(1, 7) if not target[i]), 6)
            target[slot] = name
            snapshot = self._verify_prepared_fleet(page, target)
            self._observe_repairs(page, snapshot)
        return snapshot

    def _repair_snapshot(
        self, page: DecisiveBattlePreparationPage, *, fresh: bool = False
    ) -> RepairSnapshot:
        target = self._state.fleet.copy()
        return self._repairs.read_complete_snapshot(
            page,
            expected=target[1:],
            fresh=fresh,
            recheck_fleet=lambda: self._verify_prepared_fleet(page, target, force_change=True),
        )

    def _observe_repairs(
        self, page: DecisiveBattlePreparationPage, snapshot: RepairSnapshot | None = None
    ) -> RepairSnapshot:
        if snapshot is None:
            snapshot = self._repairs.read_complete_snapshot(
                page, fresh=bool(self._repairs.due_identities)
            )
        names, damage = snapshot
        self._repairs.observe_inventory(
            self._state.ships,
            chapter=self._state.chapter,
            stage=self._state.stage,
            damage={name: damage[i] for i, name in enumerate(names) if name},
        )
        self._state.fleet = [''] + [name or '' for name in names]
        self._state.ship_stats = [damage[i] for i in range(6)]
        return names, damage

    def _leave_for_repairs(self, page: DecisiveBattlePreparationPage | None) -> None:
        self._repairs.save_progress(page, self._map)
        self._state.expected_stage = self._state.stage
        self._state.at_node_boundary = False
        self._state.node_completed = False
        self._route_repair(RepairOutcome(RepairStatus.NEEDS_BATH))

    def _prepare_repairs(
        self, page: DecisiveBattlePreparationPage, snapshot: RepairSnapshot | None = None
    ) -> bool:
        names, damage = snapshot if snapshot is not None else self._repair_snapshot(page)
        target = self._state.fleet.copy()
        result = self._repairs.prepare(
            page,
            fleet=names,
            damage=damage,
            acquired=self._state.ships,
            chapter=self._state.chapter,
            stage=self._state.stage,
            recheck_fleet=lambda: self._verify_prepared_fleet(page, target, force_change=True),
        )
        if result.status is RepairStatus.READY:
            if result.snapshot is not None:
                names, damage = result.snapshot
            if any(
                i not in damage
                or (damage[i] is ShipDamageState.NO_SHIP) != (not name)
                or damage[i] >= self._config.repair_level
                for i, name in enumerate(names)
            ):
                raise RuntimeError('决战出征前未确认全部舰位可用')
            self._state.ship_stats = [
                damage[i] if name else ShipDamageState.NO_SHIP for i, name in enumerate(names)
            ]
            self._sync_ship_states()
            return True
        if result.status is RepairStatus.NEEDS_BATH:
            self._leave_for_repairs(page)
        else:
            self._route_repair(result)
        return False

    def _route_repair(self, result: RepairOutcome) -> None:
        if result.status is RepairStatus.STOPPED or self._ctx.stop_event.is_set():
            self._state.phase = DecisivePhase.FINISHED
        elif result.status is RepairStatus.REENTER:
            if self._after_settlement is not None:
                phase = self._after_settlement
                self._repairs.reset_stage()
                self._after_settlement = None
                self._state.phase = phase
            else:
                self._state.phase = DecisivePhase.ENTER_MAP
                self._state.expected_stage = self._state.stage
            self._state.navigate_to_entry = self._state.phase is DecisivePhase.ENTER_MAP
            self._inventory_refresh_required = True
        elif result.status in (RepairStatus.WAITING, RepairStatus.NEEDS_BATH):
            self._scheduled_repair = replace(
                result, resume_immediately=self._repairs.can_continue_without_pending
            )
            self._state.phase = DecisivePhase.WAITING_FOR_REPAIR
        else:
            ships = '、'.join(result.targets)
            action = f'复核待修舰船（{ships}）' if ships else '复核决战编队'
            raise ActionFailedError(action, result.detail)
