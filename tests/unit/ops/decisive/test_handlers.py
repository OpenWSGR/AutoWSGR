"""决战状态同步和战备弹窗重试。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.combat.history import CombatResult
from autowsgr.types import ConditionFlag, DecisivePhase, FleetSelection, ShipDamageState


if TYPE_CHECKING:
    from autowsgr.ops.decisive.controller import DecisiveController


def test_damage_sync_skips_empty_names_and_missing_slots(decisive: DecisiveController) -> None:
    decisive.state.fleet = ['', 'A', '', 'C', 'D']
    decisive.state.ship_stats = [
        ShipDamageState.MODERATE,
        ShipDamageState.NORMAL,
        ShipDamageState.NO_SHIP,
        ShipDamageState.SEVERE,
        ShipDamageState.NORMAL,
    ]
    with patch.object(decisive._ctx, 'update_ship_damage') as update:
        decisive._sync_ship_states()
    assert update.call_args_list == [
        call('A', ShipDamageState.MODERATE),
        call('D', ShipDamageState.SEVERE),
    ]


@pytest.mark.parametrize('empty_reads', [0, 1, 3])
def test_retry_keeps_latest_score_and_frame(decisive: DecisiveController, empty_reads: int) -> None:
    frames = [np.full((2, 2, 3), value, dtype=np.uint8) for value in range(3)]
    options = {'A': FleetSelection('A', 3, (0.25, 0.5))}
    calls = min(empty_reads + 1, 3)
    with patch.object(decisive, '_map', new_callable=MagicMock) as ui:
        ui.wait_for_fleet_overlay_stable.side_effect = frames
        ui.is_fleet_overlay_open.return_value = True
        ui.recognize_fleet_options.side_effect = [(0, {})] * empty_reads + [(5, options)]
        screen, score, selections = decisive._recognize_fleet_options_with_retry(10)
    assert screen is frames[calls - 1]
    assert (score, selections) == ((0, {}) if empty_reads == 3 else (5, options))
    assert ui.recognize_fleet_options.call_args_list == [
        call(frames[i], fallback_score=10 if i == 0 else 0) for i in range(calls)
    ]


def test_closed_overlay_aborts_retry(decisive: DecisiveController) -> None:
    with patch.object(decisive, '_map') as ui:
        ui.recognize_fleet_options.return_value = (0, {})
        ui.is_fleet_overlay_open.return_value = False
        with pytest.raises(RuntimeError, match='界面已关闭'):
            decisive._recognize_fleet_options_with_retry(None)
    ui.wait_for_fleet_overlay_stable.assert_called_once_with()


@pytest.mark.parametrize(
    ('flag', 'stop', 'expected'),
    [
        (ConditionFlag.SL, False, DecisivePhase.FINISHED),
        (ConditionFlag.DOCK_FULL, False, DecisivePhase.DOCK_FULL),
        (ConditionFlag.OPERATION_SUCCESS, True, DecisivePhase.FINISHED),
    ],
)
def test_incomplete_combat_does_not_overwrite_damage(
    decisive: DecisiveController,
    flag: ConditionFlag,
    stop: bool,
    expected: DecisivePhase,
) -> None:
    decisive.state.stage = 1
    decisive.state.fleet = ['', '甲', '', '', '', '', '']
    decisive.state.ship_stats = [ShipDamageState.MODERATE] * 6
    if stop:
        decisive._ctx.stop_event.set()
    result = CombatResult(flag=flag, ship_stats=[ShipDamageState.NORMAL] * 6)
    with (
        patch.object(decisive, '_run_combat', return_value=result),
        patch.object(decisive, '_sync_ship_states') as sync,
    ):
        decisive._handle_combat()
    assert decisive.state.phase is expected
    assert decisive.state.ship_stats == [ShipDamageState.MODERATE] * 6
    sync.assert_not_called()


def test_final_settlement_does_not_invent_a_fourth_stage(decisive: DecisiveController) -> None:
    decisive.state.stage, decisive.state.node = 3, 'J'
    with (
        patch.object(decisive._map, 'confirm_stage_clear', return_value=[]),
        patch.object(decisive._repairs, 'park_after_settlement', return_value=False),
    ):
        decisive._handle_stage_clear()
    assert decisive.state.phase is DecisivePhase.CHAPTER_CLEAR
    assert decisive.state.expected_stage is decisive._known_start_stage is None
    assert decisive.state.node == 'J'
