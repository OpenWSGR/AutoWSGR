"""决战状态同步和战备弹窗重试。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.types import FleetSelection, ShipDamageState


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
