"""演习中指定对手、整批挑战和单次调度的不同语义。"""

from unittest.mock import MagicMock, call

import pytest

from autowsgr.combat import CombatMode, CombatResult
from autowsgr.ops import exercise
from autowsgr.types import ConditionFlag, ShipDamageState
from autowsgr.ui import MapPanel, NavigationError
from autowsgr.ui.map.panels.exercise import ExerciseSelectionTimeoutError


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
    io.map_page.challenge_rival.return_value = True
    io.fight.return_value = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    return io


def test_specific_rival_uses_selected_fleet_and_passes_slot_damage(arena: MagicMock) -> None:
    results = exercise.run_exercise(arena.ctx, fleet_id=3, rival=4)
    assert results == [arena.fight.return_value]
    arena.map_page.get_exercise_rival_status.assert_not_called()
    arena.map_page.switch_panel.assert_called_once_with(MapPanel.EXERCISE)
    arena.map_page.challenge_rival.assert_called_once_with(4)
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
    arena.map_page.challenge_rival.assert_not_called()
    arena.prep.start_battle.assert_not_called()


def test_batch_challenges_only_available_rivals_in_slot_order(arena: MagicMock) -> None:
    results = [CombatResult(), CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)]
    arena.fight.side_effect = results
    assert exercise.run_exercise(arena.ctx, rival=None) == results
    assert arena.map_page.challenge_rival.call_args_list == [call(2), call(5)]
    assert arena.prep.select_fleet.call_args_list == [call(1), call(1)]


def test_scheduled_run_challenges_one_rival_then_reports_no_opponents(arena: MagicMock) -> None:
    runner = exercise.ExerciseOnceRunner(arena.ctx)
    assert runner.run() is arena.fight.return_value
    arena.map_page.get_exercise_rival_status.return_value.rivals = [False] * 5
    assert runner.run().flag == ConditionFlag.SKIP_FIGHT
    arena.map_page.challenge_rival.assert_called_once_with(2)
    arena.fight.assert_called_once()


@pytest.mark.parametrize('scheduled', [False, True])
def test_stale_rival_is_skipped_without_counting_a_battle(
    arena: MagicMock, scheduled: bool
) -> None:
    arena.map_page.challenge_rival.side_effect = [False, True]
    if scheduled:
        assert exercise.ExerciseOnceRunner(arena.ctx).run() is arena.fight.return_value
    else:
        assert exercise.run_exercise(arena.ctx, rival=None) == [arena.fight.return_value]
    assert arena.map_page.challenge_rival.call_args_list == [call(2), call(5)]
    arena.prep.start_battle.assert_called_once_with()
    arena.fight.assert_called_once()


def test_specific_rival_does_not_fall_back_to_another_opponent(arena: MagicMock) -> None:
    arena.map_page.challenge_rival.return_value = False
    assert exercise.run_exercise(arena.ctx, rival=2) == []
    arena.map_page.challenge_rival.assert_called_once_with(2)
    arena.prep.select_fleet.assert_not_called()
    arena.fight.assert_not_called()


def test_scheduled_run_exhausts_only_after_checking_all_candidates(arena: MagicMock) -> None:
    arena.map_page.challenge_rival.return_value = False
    assert exercise.ExerciseOnceRunner(arena.ctx).run().flag == ConditionFlag.SKIP_FIGHT
    assert arena.map_page.challenge_rival.call_args_list == [call(2), call(5)]
    arena.fight.assert_not_called()


def test_unresponsive_rival_allows_later_candidate(arena: MagicMock) -> None:
    arena.map_page.challenge_rival.side_effect = [ExerciseSelectionTimeoutError(), True]
    assert exercise.run_exercise(arena.ctx, rival=None) == [arena.fight.return_value]
    assert arena.map_page.challenge_rival.call_args_list == [call(2), call(5)]
    arena.fight.assert_called_once()


def test_unresponsive_rival_does_not_exhaust_scheduled_slot(arena: MagicMock) -> None:
    arena.map_page.challenge_rival.side_effect = [ExerciseSelectionTimeoutError(), False]
    assert exercise.ExerciseOnceRunner(arena.ctx).run().flag == ConditionFlag.ACTION_FAILED
    arena.fight.assert_not_called()


def test_unresponsive_batch_reports_failure_when_no_battle_started(arena: MagicMock) -> None:
    arena.map_page.challenge_rival.side_effect = [False, ExerciseSelectionTimeoutError('对手 5')]
    with pytest.raises(ExerciseSelectionTimeoutError, match='对手 5'):
        exercise.run_exercise(arena.ctx, rival=None)
    arena.fight.assert_not_called()


def test_real_navigation_errors_abort_without_selecting_another_rival(arena: MagicMock) -> None:
    arena.map_page.challenge_rival.side_effect = NavigationError('未到达出征准备')
    with pytest.raises(NavigationError, match='未到达出征准备'):
        exercise.run_exercise(arena.ctx, rival=None)
    arena.map_page.challenge_rival.assert_called_once_with(2)
    arena.fight.assert_not_called()
