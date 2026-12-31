"""用真实计划和状态机验证阶段派发，仅替换屏幕操作。"""

from unittest.mock import ANY, MagicMock, patch

import pytest

from autowsgr.combat.engine import CombatEngine
from autowsgr.combat.history import EventType
from autowsgr.combat.plan import CombatMode, CombatPlan, NodeDecision
from autowsgr.combat.state import CombatPhase
from autowsgr.types import ConditionFlag, Formation, ShipDamageState


@pytest.fixture
def engine() -> CombatEngine:
    engine = CombatEngine(MagicMock())
    engine._plan = CombatPlan(name='test', mode=CombatMode.NORMAL)
    engine._node = 'A'
    return engine


def test_only_end_phase_emits_auto_return(engine: CombatEngine) -> None:
    assert engine._make_decision(CombatPhase.START_FIGHT) is ConditionFlag.FIGHT_CONTINUE
    assert not engine.history.events
    assert engine._make_decision(CombatPhase.MAP_PAGE) is ConditionFlag.FIGHT_END
    assert [event.event_type for event in engine.history.events] == [EventType.AUTO_RETURN]


def test_fight_condition_records_choice(engine: CombatEngine) -> None:
    with patch('autowsgr.combat.handlers.click_fight_condition') as click:
        assert engine._make_decision(CombatPhase.FIGHT_CONDITION) is ConditionFlag.FIGHT_CONTINUE
    click.assert_called_once_with(engine._device, engine._plan.fight_condition)
    assert engine._last_action == str(engine._plan.fight_condition.value)


def test_missing_detour_button_stops_without_recording_a_click(engine: CombatEngine) -> None:
    engine._plan.default_node.detour = True
    previous_action = engine._last_action
    with (
        patch.object(engine, '_collect_spot_evidence', return_value=({}, '', None)),
        patch('autowsgr.combat.handlers.image_exist', return_value=True),
        patch('autowsgr.combat.handlers.click_image', return_value=False) as attempt,
        patch('autowsgr.combat.handlers.wait_leave_page') as wait,
        patch.object(engine._device, 'click') as click,
        patch.object(engine, '_tracking_action') as track,
    ):
        assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) is ConditionFlag.SL

    attempt.assert_called_once()
    click.assert_not_called()
    wait.assert_not_called()
    track.assert_called_once_with('detour', clicked=False, page_left=None, timestamp=ANY)
    assert engine._last_action == previous_action
    assert not engine.history.events


@pytest.mark.parametrize(
    ('node', 'action', 'decision'),
    [
        ('B', 'fight', NodeDecision()),
        ('0', 'fight', NodeDecision()),
        ('A', 'detour', NodeDecision(SL_when_detour_fails=True)),
        ('A', '', NodeDecision(SL_when_spot_enemy_fails=True)),
    ],
)
def test_rejected_formation_never_clicks(
    engine: CombatEngine, node: str, action: str, decision: NodeDecision
) -> None:
    engine._node = node
    engine._last_action = action
    engine._plan.selected_nodes = ['A', '0']
    engine._plan.default_node = decision
    with patch('autowsgr.combat.handlers.click_formation') as click:
        assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.SL
    click.assert_not_called()
    assert engine.history.events[-1].action == 'SL'


@pytest.mark.parametrize(
    ('action', 'expected'), [('', Formation.wedge), ('fight', Formation.circular)]
)
def test_formation_from_fallback_or_rule(
    engine: CombatEngine, action: str, expected: Formation
) -> None:
    engine._last_action = action
    engine._plan.default_node.formation_when_spot_enemy_fails = Formation.wedge
    if action:
        engine._formation_by_rule = Formation.circular
    with patch('autowsgr.combat.handlers.click_formation') as click:
        assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.FIGHT_CONTINUE
    click.assert_called_once_with(engine._device, expected)
    assert engine._formation_by_rule is None


@pytest.mark.parametrize('stop', [True, False])
def test_fight_period_respects_node_decision(engine: CombatEngine, stop: bool) -> None:
    engine._plan.nodes['A'] = NodeDecision(SL_when_enter_fight=stop)
    result = engine._make_decision(CombatPhase.FIGHT_PERIOD)
    assert result is (ConditionFlag.SL if stop else ConditionFlag.FIGHT_CONTINUE)


@pytest.mark.parametrize('pursue', [True, False])
def test_night_prompt(engine: CombatEngine, pursue: bool) -> None:
    engine._plan.default_node.night = pursue
    with patch('autowsgr.combat.handlers.click_night_battle') as click:
        assert engine._make_decision(CombatPhase.NIGHT_PROMPT) is ConditionFlag.FIGHT_CONTINUE
    click.assert_called_once_with(engine._device, pursue=pursue)
    assert engine._last_action == ('yes' if pursue else 'no')


@pytest.mark.parametrize(
    ('proceed', 'damage', 'forward'),
    [
        (True, ShipDamageState.NORMAL, True),
        (False, ShipDamageState.NORMAL, False),
        (True, ShipDamageState.SEVERE, False),
    ],
)
def test_proceed_checks_plan_and_damage(
    engine: CombatEngine, proceed: bool, damage: ShipDamageState, forward: bool
) -> None:
    engine._plan.default_node.proceed = proceed
    engine._ship_stats[0] = damage
    with patch('autowsgr.combat.handlers.click_proceed') as click:
        result = engine._make_decision(CombatPhase.PROCEED)
    click.assert_called_once_with(engine._device, go_forward=forward)
    assert result is (ConditionFlag.FIGHT_CONTINUE if forward else ConditionFlag.FIGHT_END)
    assert engine._last_action == ('yes' if forward else 'no')
    assert engine._node_count == 1


def test_dock_full_is_distinct_from_normal_end(engine: CombatEngine) -> None:
    assert engine._make_decision(CombatPhase.DOCK_FULL) is ConditionFlag.DOCK_FULL
    assert engine.history.events[-1].action == '船坞已满'


@pytest.mark.parametrize(
    ('phase', 'click', 'expected'),
    [
        (CombatPhase.GARRISON, 'click_garrison_cancel', ConditionFlag.FIGHT_END),
        (CombatPhase.FLAGSHIP_SEVERE_DAMAGE, 'click_image', ConditionFlag.FIGHT_END),
        (
            CombatPhase.MISSILE_ANIMATION,
            'click_skip_missile_animation',
            ConditionFlag.FIGHT_CONTINUE,
        ),
    ],
)
def test_dispatch_page_action(
    engine: CombatEngine, phase: CombatPhase, click: str, expected: ConditionFlag
) -> None:
    with patch(f'autowsgr.combat.handlers.{click}') as action:
        assert engine._make_decision(phase) is expected
    action.assert_called_once()


@pytest.mark.parametrize('name', ['岛风', '', None])
def test_drop_page_closes_even_without_ocr(engine: CombatEngine, name: str | None) -> None:
    if name is None:
        engine._ocr = None
    with (
        patch('autowsgr.combat.handlers.get_ship_drop', return_value=name) as read,
        patch.object(engine, '_click_result_until_closed') as dismiss,
    ):
        assert engine._make_decision(CombatPhase.GET_SHIP) is ConditionFlag.FIGHT_CONTINUE
    assert read.called is (name is not None)
    assert engine.history.events[-1].result == (name or '')
    dismiss.assert_called_once_with(CombatPhase.GET_SHIP)
