"""战斗循环与单次出征的追踪会话。"""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.combat.engine import CombatEngine, run_combat
from autowsgr.combat.node_fusion.integration import TrackingSession
from autowsgr.combat.plan import CombatMode, CombatPlan
from autowsgr.combat.recognizer import CombatRecognitionTimeoutError, CombatStopRequestedError
from autowsgr.combat.state import CombatPhase
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.types import ConditionFlag, Formation, ShipDamageState


@pytest.fixture
def engine() -> CombatEngine:
    ctx = MagicMock()
    ctx.config.log.node_fusion_replay = False
    return CombatEngine(ctx)


def test_reset_discards_previous_sortie(engine: CombatEngine) -> None:
    engine._node = 'C'
    engine._node_count = 3
    engine._formation_by_rule = Formation.wedge
    engine._tracking = TrackingSession()
    engine._reset()
    assert engine.current_node == '0'
    assert engine._node_count == 0
    assert engine._formation_by_rule is None
    assert engine._tracking is None
    assert engine._phase is CombatPhase.START_FIGHT
    assert engine._last_action == ''


@pytest.mark.parametrize(
    ('mode', 'phase', 'action', 'accelerate', 'track'),
    [
        (CombatMode.NORMAL, CombatPhase.START_FIGHT, '', True, True),
        (CombatMode.NORMAL, CombatPhase.PROCEED, 'yes', True, True),
        (CombatMode.EVENT, CombatPhase.FIGHT_CONDITION, '', True, True),
        (CombatMode.EVENT, CombatPhase.RESULT, 'detour', True, True),
        (CombatMode.NORMAL, CombatPhase.FORMATION, 'fight', False, False),
        (CombatMode.EXERCISE, CombatPhase.START_FIGHT, '', True, False),
    ],
)
def test_poll_routes_only_current_frame(
    engine: CombatEngine,
    mode: str,
    phase: CombatPhase,
    action: str,
    accelerate: bool,
    track: bool,
) -> None:
    engine._plan = CombatPlan(name='test', mode=mode)
    engine._phase = phase
    engine._last_action = action
    engine._node = 'A'
    tracking = MagicMock(spec=TrackingSession)
    engine._tracking = tracking
    frame = CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), 7, 1.0)
    engine._recognizer = MagicMock(last_frame=frame)
    poll = engine._get_poll_action(phase)
    if not accelerate:
        assert poll is None
        return
    assert poll is not None
    with (
        patch('autowsgr.combat.engine.click_speed_up') as speed_up,
        patch('autowsgr.combat.engine.dismiss_resource_confirm') as dismiss,
    ):
        poll(frame.image.copy())
        tracking.motion.assert_not_called()
        poll(frame.image)
    assert speed_up.call_count == 2
    if track:
        tracking.motion.assert_called_once_with(frame, 'A')
        dismiss.assert_called_with(engine._device, frame.image)
    else:
        tracking.motion.assert_not_called()
        dismiss.assert_not_called()


def test_fight_period_throttles_polling(engine: CombatEngine) -> None:
    engine._phase = CombatPhase.FIGHT_PERIOD
    poll = engine._get_poll_action(engine._phase)
    assert poll is not None
    with patch('autowsgr.combat.engine.time.sleep') as sleep:
        poll(np.zeros((2, 2, 3), dtype=np.uint8))
    sleep.assert_called_once_with(0.5)


@pytest.mark.parametrize(
    'plan',
    [
        CombatPlan(name='regular', mode=CombatMode.NORMAL, chapter=7, map_id=1),
        CombatPlan(
            name='event', mode=CombatMode.EVENT, event_name='20260930', chapter='H', map_id=1
        ),
    ],
)
def test_fight_closes_own_session(engine: CombatEngine, plan: CombatPlan) -> None:
    session = MagicMock(spec=TrackingSession)
    stats = [ShipDamageState.SEVERE, ShipDamageState.NORMAL] * 3
    with (
        patch.object(TrackingSession, 'start', return_value=session) as start,
        patch.object(
            engine, '_step', side_effect=[ConditionFlag.FIGHT_CONTINUE, ConditionFlag.FIGHT_END]
        ),
    ):
        result = engine.fight(plan, stats)
    start.assert_called_once_with(plan, engine._ctx.config.log.dir, record_replay=False)
    session.action.assert_called_once()
    assert session.action.call_args.args[0] == 'end'
    assert result.flag is ConditionFlag.OPERATION_SUCCESS
    assert result.ship_stats == stats
    assert result.ship_stats is not stats


def test_missing_map_does_not_publish_a_node(engine: CombatEngine) -> None:
    plan = CombatPlan(name='missing', mode=CombatMode.NORMAL, chapter=99, map_id=99)
    with patch.object(engine, '_step', return_value=ConditionFlag.DOCK_FULL):
        result = engine.fight(plan, None)
    assert result.flag is ConditionFlag.DOCK_FULL
    assert engine._tracking is not None
    assert engine._tracking.tracker is None
    assert engine.current_node == '0'


@pytest.mark.parametrize('recovered', [True, False])
def test_timeout_continues_only_after_recovery(engine: CombatEngine, recovered: bool) -> None:
    plan = CombatPlan(name='battle', mode=CombatMode.DECISIVE)
    frame = CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), 4, 1.0)
    phase = CombatPhase.SPOT_ENEMY_SUCCESS if recovered else None
    with (
        patch.object(engine._ctx.stop_event, 'wait', return_value=False),
        patch.object(
            engine, '_update_state', side_effect=CombatRecognitionTimeoutError()
        ) as update,
        patch.object(engine, '_make_decision', return_value=ConditionFlag.FIGHT_END) as decide,
        patch('autowsgr.combat.recognizer.CombatRecognizer.capture_frame', return_value=frame),
        patch(
            'autowsgr.combat.recognizer.CombatRecognizer.identify_current', return_value=phase
        ) as identify,
    ):
        result = engine.fight(plan, None)
    assert result.flag is (ConditionFlag.OPERATION_SUCCESS if recovered else ConditionFlag.SL)
    update.assert_called_once()
    assert identify.call_args.args[0] is frame.image
    assert CombatPhase.SPOT_ENEMY_SUCCESS in identify.call_args.args[1]
    if recovered:
        decide.assert_called_once_with(CombatPhase.SPOT_ENEMY_SUCCESS)
        assert engine._recognizer.last_match is frame
        assert engine._phase is CombatPhase.SPOT_ENEMY_SUCCESS
    else:
        decide.assert_not_called()
    assert engine._tracking is None


def test_stop_during_recovery_does_not_act_on_late_frame(engine: CombatEngine) -> None:
    with (
        patch.object(engine._ctx.stop_event, 'wait', return_value=True),
        patch.object(engine, '_update_state', side_effect=CombatRecognitionTimeoutError()),
        patch.object(engine, '_make_decision') as decide,
    ):
        result = engine.fight(CombatPlan(name='battle', mode=CombatMode.BATTLE), None)
    assert result.flag is ConditionFlag.FIGHT_END
    decide.assert_not_called()


def test_run_combat_respects_stop_request() -> None:
    with patch.object(CombatEngine, '_step', side_effect=CombatStopRequestedError()):
        result = run_combat(
            MagicMock(), CombatPlan(name='test', mode=CombatMode.BATTLE), ship_stats=[]
        )
    assert result.flag is ConditionFlag.FIGHT_END
    assert result.node_count == 0
