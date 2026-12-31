"""战斗循环与单次出征的追踪会话。"""

from dataclasses import replace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.combat.engine import CombatEngine, run_combat
from autowsgr.combat.node_fusion.enemy import EnemyObservation
from autowsgr.combat.node_fusion.integration import TrackingSession
from autowsgr.combat.plan import CombatMode, CombatPlan
from autowsgr.combat.recognizer import (
    CombatRecognitionTimeoutError,
    CombatRecognizer,
    CombatStopRequestedError,
    PhaseSignature,
)
from autowsgr.combat.state import CombatPhase
from autowsgr.contracts.vessel_types import ENEMY_VESSEL_LABELS
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.infra.config import AccountConfig
from autowsgr.ops.normal_fight import get_normal_fight_plan
from autowsgr.types import ConditionFlag, Formation, GameAPP, ShipDamageState


@pytest.fixture
def engine() -> CombatEngine:
    ctx = MagicMock()
    ctx.config.log.node_fusion_replay = False
    ctx.stop_event.is_set.return_value = False
    return CombatEngine(ctx)


def test_reset_discards_previous_sortie(engine: CombatEngine) -> None:
    engine._node = 'C'
    engine._node_count = 3
    engine._formation_by_rule = Formation.wedge
    engine._tracking = TrackingSession()
    engine._detour_clicked_at = 1.0
    engine._reset()
    assert engine.current_node == '0'
    assert engine._node_count == 0
    assert engine._formation_by_rule is None
    assert engine._tracking is None
    assert engine._detour_clicked_at is None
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
    poll = engine._movement_poll(phase)
    if not accelerate:
        assert poll is None
        return
    assert poll is not None
    with patch('autowsgr.combat.polling.find_resource_confirm', return_value=None) as confirm:
        poll.observe(replace(frame, image=frame.image.copy()), None)
        tracking.motion.assert_not_called()
        poll.observe(frame, None)
        poll.unmatched(frame)
    if track:
        tracking.motion.assert_called_once_with(frame, 'A')
        confirm.assert_called_once_with(frame.image)
    else:
        tracking.motion.assert_not_called()
        confirm.assert_not_called()


def test_fight_period_throttles_polling(engine: CombatEngine) -> None:
    engine._phase = CombatPhase.FIGHT_PERIOD
    engine._recognizer = CombatRecognizer(engine._ctx)
    frame = CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), 7, 1.0)
    actions = []
    with (
        patch.object(engine._ctx.stop_event, 'wait', side_effect=actions.append),
        patch.object(
            engine._device, 'capture_frame', side_effect=lambda: actions.append('read') or frame
        ),
        patch.object(engine._recognizer, '_match_phase', side_effect=[False, True]),
    ):
        assert engine._update_state() is CombatPhase.RESULT
    assert actions == [0.5, 'read']
    assert engine._recognizer.last_match is frame


def _enemy(codes: str, *, detour: bool | None) -> EnemyObservation:
    slots = tuple(codes.split())
    return EnemyObservation(
        raw_slots=slots,
        ships=tuple(map(ENEMY_VESSEL_LABELS.get, slots)),
        formation=2 if detour else None,
        formation_text='',
        formation_confidence=None,
        detour=detour,
        detour_score=None,
    )


@pytest.mark.parametrize(
    ('account', 'package'),
    [
        (AccountConfig(), 'com.huanmeng.zhanjian2'),
        (AccountConfig(game_app=GameAPP.xiaomi), 'com.hoolai.zjsnr.mi'),
        (AccountConfig(game_app=GameAPP.tencent), 'com.tencent.tmgp.zhanjian2'),
    ],
)
def test_9_2_missing_detour_restarts_configured_app(
    engine: CombatEngine, account: AccountConfig, package: str
) -> None:
    """A 点索敌时可迂回，但实际查找按钮超时；走完整 SL 停止和启动路径。"""
    plan = get_normal_fight_plan('9-2ADGHM')
    frame = CapturedFrame(np.zeros((540, 960, 3), dtype=np.uint8), 1, 18.843)
    spot = CombatRecognizer.get_signature(CombatPhase.SPOT_ENEMY_SUCCESS)
    with (
        patch.object(engine._ctx.config, 'account', account),
        patch.object(engine._device, 'capture_frame', side_effect=[frame]),
        patch.object(CombatRecognizer, '_match_phase', side_effect=lambda _, sig: sig is spot),
        patch('autowsgr.combat.polling.click_speed_up'),
        patch('autowsgr.combat.polling.find_resource_confirm', return_value=None),
        patch(
            'autowsgr.combat.node_fusion.integration.observe_enemy',
            return_value=_enemy('BB BB CVL CA CL DD', detour=True),
        ),
        patch('autowsgr.combat.actions.ImageChecker.find_any', return_value=None),
        patch('autowsgr.combat.actions.time') as clock,
        patch('autowsgr.ops.startup.time'),
        patch('autowsgr.ops.startup._wait_for_login'),
        patch.object(engine._device, 'click') as click,
        patch.object(engine._device, 'stop_app') as stop,
        patch.object(engine._device, 'start_app') as start,
    ):
        clock.time.side_effect = [0, 0, 2.5]
        result = engine.fight(plan, None)

    assert result.flag is ConditionFlag.SL
    assert engine.current_node == 'A'
    assert engine._detour_clicked_at is None
    assert not result.history.events
    click.assert_not_called()
    stop.assert_called_once_with(package)
    start.assert_called_once_with(package)


@pytest.mark.parametrize('next_phase', [CombatPhase.SPOT_ENEMY_SUCCESS, CombatPhase.FORMATION])
def test_9_2_detour_does_not_reapply_rules_to_fading_spot_page(
    engine: CombatEngine, next_phase: CombatPhase
) -> None:
    """#354 的 A 点在点击后 456 ms 再次命中索敌模板，只剩两个轻巡槽位。"""
    engine._reset()
    engine._plan = get_normal_fight_plan('9-2ADGHM')
    engine._recognizer = CombatRecognizer(engine._ctx)
    engine._start_tracking()
    first, fading, following = (np.zeros((540, 960, 3), dtype=np.uint8) for _ in range(3))
    success = next_phase is CombatPhase.SPOT_ENEMY_SUCCESS
    frames = [
        CapturedFrame(first, 1, 18.843),
        CapturedFrame(fading, 2, 20.816),
        CapturedFrame(following, 3, 21.6 if success else 20.95),
    ]
    observations = {
        id(first): _enemy('BB BB CVL CA CL DD', detour=True),
        id(fading): _enemy('NO NO CL NO CL NO', detour=None),
        id(following): _enemy('BB BC BC DD DD DD', detour=True),
    }

    def matches(screen: np.ndarray, signature: PhaseSignature) -> bool:
        phase = next_phase if screen is following else CombatPhase.SPOT_ENEMY_SUCCESS
        return signature is CombatRecognizer.get_signature(phase)

    with (
        patch.object(engine._device, 'capture_frame', side_effect=frames),
        patch.object(engine._recognizer, '_match_phase', side_effect=matches),
        patch('autowsgr.combat.polling.click_speed_up'),
        patch('autowsgr.combat.polling.find_resource_confirm', return_value=None),
        patch(
            'autowsgr.combat.node_fusion.integration.observe_enemy',
            side_effect=lambda screen, *_a, **_k: observations[id(screen)],
        ) as observe,
        patch.object(
            engine, '_click_detour_with_timestamp', side_effect=[(True, 20.36), (True, 22.5)]
        ) as click,
        # 离页检查短暂未命中模板，随后又读到同一索敌页的残影。
        patch('autowsgr.combat.handlers.wait_leave_page', return_value=first.copy()),
    ):
        assert engine._step() is ConditionFlag.FIGHT_CONTINUE
        assert engine.current_node == 'A'
        assert engine._step() is (ConditionFlag.FIGHT_CONTINUE if success else ConditionFlag.SL)
    assert engine._recognizer.last_match is frames[-1]
    assert engine.current_node == ('D' if success else 'A')
    assert observe.call_count == click.call_count == (2 if success else 1)
    assert [e.node for e in engine.history.events if e.action == '迂回'] == (
        ['A', 'D'] if success else ['A']
    )


@pytest.mark.parametrize(
    ('mode', 'clicked', 'elapsed', 'allow_spot'),
    [
        (CombatMode.NORMAL, True, 0.949, False),
        (CombatMode.NORMAL, True, 0.95, True),
        (CombatMode.NORMAL, False, 0.2, True),
        (CombatMode.EVENT, True, 0.2, True),
    ],
)
def test_recovery_filters_only_early_spot_frames_after_real_normal_detour(
    engine: CombatEngine, mode: str, clicked: bool, elapsed: float, allow_spot: bool
) -> None:
    engine._plan = (
        CombatPlan(mode=mode, chapter=9, map_id=2)
        if mode == CombatMode.NORMAL
        else CombatPlan(mode=mode, event_name='20260930', chapter='H', map_id=1)
    )
    engine._start_tracking()
    assert engine._tracking is not None
    assert engine._tracking.tracker is not None
    engine._phase = CombatPhase.SPOT_ENEMY_SUCCESS
    engine._last_action = 'detour'
    engine._tracking_action('detour', clicked=clicked, timestamp=2.0)
    engine._recognizer = CombatRecognizer(engine._ctx)
    frame = CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), 1, 2.0 + elapsed)
    with (
        patch.object(engine._ctx.stop_event, 'wait', return_value=False),
        patch.object(engine._recognizer, 'capture_frame', return_value=frame),
        patch.object(engine._recognizer, 'identify_current', return_value=None) as identify,
    ):
        assert not engine._try_recovery()
    candidates = identify.call_args.args[1]
    assert (CombatPhase.SPOT_ENEMY_SUCCESS in candidates) is allow_spot
    assert CombatPhase.FORMATION in candidates
    assert CombatPhase.FIGHT_PERIOD in candidates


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


def test_stalled_battle_result_is_recorded_once_and_aborts(engine: CombatEngine) -> None:
    from autowsgr.infra import ActionFailedError

    frame = CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), 8, 2.0)
    engine._plan = CombatPlan(name='battle', mode=CombatMode.BATTLE)
    engine._plan.collect_result_info = True
    engine._recognizer = CombatRecognizer(engine._ctx)
    engine._recognizer.last_match = frame
    with (
        patch.object(engine._device, 'capture_frame', return_value=frame),
        patch.object(engine._ctx.stop_event, 'wait', return_value=False),
        patch.object(engine, '_update_state', return_value=CombatPhase.RESULT),
        patch.object(engine, '_try_recovery') as recover,
        patch('autowsgr.combat.handlers.detect_ship_stats', return_value=[]),
        patch('autowsgr.combat.handlers.detect_result_grade', return_value='S'),
        patch('autowsgr.combat.handlers.detect_mvp', return_value='MVP'),
        patch('autowsgr.combat.handlers.click_result') as click,
        pytest.raises(ActionFailedError, match='战役结算'),
    ):
        engine._step()
    click.assert_called_once()
    recover.assert_not_called()
    assert len(engine.history.events) == 1
    assert engine.history.events[0].result == 'S'
