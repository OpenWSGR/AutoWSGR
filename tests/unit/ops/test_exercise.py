"""演习中指定对手、整批挑战和单次调度的不同语义。"""

from unittest.mock import MagicMock, call

import pytest

from autowsgr.combat import CombatMode, CombatResult
from autowsgr.ops import exercise
from autowsgr.types import ConditionFlag, ShipDamageState
from autowsgr.ui import MapPanel


@pytest.fixture
def arena(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    io = MagicMock()
    monkeypatch.setattr(exercise, 'time', io.time)
    monkeypatch.setattr(exercise, 'goto_page', io.goto)
    monkeypatch.setattr(exercise, 'MapPage', lambda _: io.map_page)
    monkeypatch.setattr(exercise, 'BattlePreparationPage', lambda _: io.prep)
    monkeypatch.setattr(exercise, 'run_combat', io.fight)
    io.prep.detect_ship_damage.return_value = {5: ShipDamageState.MODERATE}
    io.map_page.get_exercise_rival_status.return_value.rivals = [False, True, False, False, True]
    io.fight.return_value = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    return io


def test_specific_rival_uses_selected_fleet_and_passes_slot_damage(arena: MagicMock) -> None:
    results = exercise.run_exercise(arena.ctx, fleet_id=3, rival=4)
    assert results == [arena.fight.return_value]
    arena.map_page.get_exercise_rival_status.assert_not_called()
    arena.map_page.switch_panel.assert_called_once_with(MapPanel.EXERCISE)
    arena.map_page.select_exercise_rival.assert_called_once_with(4)
    arena.prep.select_fleet.assert_called_once_with(3)
    arena.prep.start_battle.assert_called_once_with()
    assert arena.fight.call_args.args[1].mode == CombatMode.EXERCISE
    assert arena.fight.call_args.kwargs['ship_stats'] == [
        *([ShipDamageState.NORMAL] * 5),
        ShipDamageState.MODERATE,
    ]


@pytest.mark.parametrize('rival', [0, 6])
def test_out_of_range_rival_never_starts_battle(arena: MagicMock, rival: int) -> None:
    with pytest.raises(ValueError, match='无效的对手索引'):
        exercise.run_exercise(arena.ctx, rival=rival)
    arena.map_page.select_exercise_rival.assert_not_called()
    arena.prep.start_battle.assert_not_called()


def test_batch_challenges_only_available_rivals_in_slot_order(arena: MagicMock) -> None:
    results = [CombatResult(), CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)]
    arena.fight.side_effect = results
    assert exercise.run_exercise(arena.ctx, rival=None) == results
    assert arena.map_page.select_exercise_rival.call_args_list == [call(2), call(5)]
    assert arena.prep.select_fleet.call_args_list == [call(1), call(1)]


def test_scheduled_run_challenges_one_rival_then_reports_no_opponents(arena: MagicMock) -> None:
    runner = exercise.ExerciseOnceRunner(arena.ctx)
    assert runner.run() is arena.fight.return_value
    arena.map_page.get_exercise_rival_status.return_value.rivals = [False] * 5
    assert runner.run().flag == ConditionFlag.SKIP_FIGHT
    arena.map_page.select_exercise_rival.assert_called_once_with(2)
    arena.fight.assert_called_once()
