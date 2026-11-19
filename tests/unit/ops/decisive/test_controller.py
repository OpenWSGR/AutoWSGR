"""决战停止、恢复与连续执行的边界。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from autowsgr.ops.decisive.controller import DecisiveResult
from autowsgr.types import DecisivePhase


if TYPE_CHECKING:
    from autowsgr.ops.decisive.controller import DecisiveController


def test_stop_before_entry_preserves_progress(decisive: DecisiveController) -> None:
    decisive.state.stage = 2
    decisive._ctx.stop_event.set()
    with patch.object(decisive, '_prepare_entry_state') as enter:
        assert decisive.run() is DecisiveResult.STOPPED
    enter.assert_not_called()
    assert decisive.state.stage == 2


@pytest.mark.parametrize('stop', [True, False])
def test_failure_releases_tracking(decisive: DecisiveController, stop: bool) -> None:
    session = MagicMock()

    def fail() -> None:
        decisive._tracking = session
        if stop:
            decisive._ctx.stop_event.set()
        raise RuntimeError('interrupted')

    with (
        patch.object(decisive, '_resume_interrupted_sortie', return_value=False),
        patch.object(decisive, '_prepare_entry_state'),
        patch.object(decisive, '_pause_before_retry', return_value=False),
        patch.object(decisive, '_recover_phase'),
        patch.object(decisive, '_handle_enter_map', side_effect=fail),
    ):
        result = decisive.run()
    assert result is (DecisiveResult.STOPPED if stop else DecisiveResult.ERROR)
    session.finish.assert_called_once_with()
    assert decisive._tracking is None


@pytest.mark.parametrize('outcome', list(DecisiveResult))
def test_next_round_requires_clear(decisive: DecisiveController, outcome: DecisiveResult) -> None:
    cleared = DecisiveResult.CHAPTER_CLEAR
    rounds = [cleared, outcome, cleared]
    with patch.object(decisive, 'run', side_effect=rounds) as run:
        results = decisive.run_for_times(3)
    assert results == (rounds if outcome is cleared else rounds[:2])
    assert run.call_count == len(results)


@pytest.mark.parametrize(
    ('phase', 'expected'),
    [
        (DecisivePhase.LEAVE, DecisiveResult.LEAVE),
        (DecisivePhase.CHAPTER_CLEAR, DecisiveResult.CHAPTER_CLEAR),
        (DecisivePhase.FINISHED, DecisiveResult.ERROR),
    ],
)
def test_terminal_phases(
    decisive: DecisiveController, phase: DecisivePhase, expected: DecisiveResult
) -> None:
    decisive.state.phase = phase
    with patch.object(decisive, '_execute_leave') as leave:
        assert decisive._main_loop() is expected
    assert leave.called is (phase is DecisivePhase.LEAVE)
    assert decisive.state.phase is DecisivePhase.FINISHED


def test_retreat_restarts_same_chapter(decisive: DecisiveController) -> None:
    decisive.state.phase = DecisivePhase.RETREAT
    decisive.state.ships.add('A')

    def enter() -> None:
        assert decisive.state.chapter == 2
        assert decisive.state.phase is DecisivePhase.ENTER_MAP
        assert not decisive.state.ships
        decisive.state.phase = DecisivePhase.CHAPTER_CLEAR

    with (
        patch.object(decisive, '_execute_retreat') as retreat,
        patch.object(decisive, '_handle_enter_map', side_effect=enter),
    ):
        assert decisive._main_loop() is DecisiveResult.CHAPTER_CLEAR
    retreat.assert_called_once_with()
