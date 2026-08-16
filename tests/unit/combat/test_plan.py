"""计划解析、节点配置和战果条件。"""

from __future__ import annotations

from typing import Any

import pytest

from autowsgr.combat.plan import (
    MODE_END_PHASES,
    MODE_TRANSITIONS,
    CombatMode,
    CombatPlan,
    GradeCondition,
    NodeDecision,
    _parse_rule_item,
    parse_map_value,
)
from autowsgr.combat.rules import RuleResult
from autowsgr.combat.state import CombatPhase, resolve_successors
from autowsgr.types import Formation, RepairMode


class TestNodeDecision:
    """NodeDecision 测试。"""

    def test_default_values(self):
        nd = NodeDecision()
        assert nd.formation == Formation.double_column
        assert nd.night is False
        assert nd.proceed is True
        assert nd.proceed_stop == 2

    def test_from_dict(self):
        nd = NodeDecision.from_dict(
            {
                'formation': 1,
                'night': True,
                'proceed': False,
            }
        )
        assert nd.formation == Formation.single_column
        assert nd.night is True
        assert nd.proceed is False


class TestCombatPlan:
    """CombatPlan 测试。"""

    def test_from_dict_basic(self):
        plan = CombatPlan.from_dict(
            {
                'chapter': 5,
                'map': 4,
                'fleet_id': 1,
                'selected_nodes': ['A', 'B', 'C'],
                'node_defaults': {'formation': 2, 'night': False},
                'node_args': {
                    'C': {'formation': 1, 'night': True},
                },
            }
        )
        assert plan.chapter == 5
        assert plan.map_id == 4
        assert len(plan.selected_nodes) == 3
        assert plan.get_node_decision('A').formation == Formation.double_column
        assert plan.get_node_decision('C').formation == Formation.single_column
        assert plan.get_node_decision('C').night is True

    def test_is_selected_node(self):
        plan = CombatPlan(selected_nodes=['A', 'B'])
        assert plan.is_selected_node('A') is True
        assert plan.is_selected_node('C') is False

    def test_empty_selected_nodes_allows_all(self):
        plan = CombatPlan(selected_nodes=[])
        assert plan.is_selected_node('A') is True

    def test_mode_transitions(self):
        plan = CombatPlan(mode=CombatMode.NORMAL)
        assert CombatPhase.PROCEED in plan.transitions
        assert plan.end_phase == CombatPhase.MAP_PAGE

        plan = CombatPlan(mode=CombatMode.BATTLE)
        assert plan.end_phase == CombatPhase.RESULT

    def test_with_enemy_rules(self):
        plan = CombatPlan.from_dict(
            {
                'chapter': 1,
                'map': 1,
                'selected_nodes': ['A'],
                'node_args': {
                    'A': {
                        'enemy_rules': [
                            ['(BB >= 2) and (CV > 0)', 'retreat'],
                        ],
                    },
                },
            }
        )
        decision = plan.get_node_decision('A')
        assert decision.enemy_rules is not None
        result = decision.enemy_rules.evaluate({'BB': 3, 'CV': 1})
        assert result.result == RuleResult.RETREAT


class TestParseMapValue:
    """parse_map_value 测试 (map 字段 → map_id + entrance)。"""

    def test_int(self):
        assert parse_map_value(5) == (5, None)

    def test_str_int(self):
        assert parse_map_value('1') == (1, None)

    def test_entrance_a(self):
        assert parse_map_value('1a') == (1, 'a')

    def test_entrance_b_upper(self):
        assert parse_map_value('3B') == (3, 'b')

    def test_whitespace(self):
        assert parse_map_value('  2A  ') == (2, 'a')

    def test_invalid_letters(self):
        with pytest.raises(ValueError, match='无法解析'):
            parse_map_value('1c')

    def test_invalid_non_numeric(self):
        with pytest.raises(ValueError, match='无法解析'):
            parse_map_value('abc')


class TestCombatPlanEntrance:
    """CombatPlan.entrance 从 map 字段解析。"""

    def test_entrance_from_map(self):
        plan = CombatPlan.from_dict({'chapter': 'H', 'map': '1a'})
        assert plan.map_id == 1
        assert plan.entrance == 'a'

    def test_no_entrance_pure_int(self):
        plan = CombatPlan.from_dict({'chapter': 5, 'map': 4})
        assert plan.map_id == 4
        assert plan.entrance is None

    def test_default_map_is_none(self):
        plan = CombatPlan.from_dict({})
        assert plan.entrance is None


class TestGradeCondition:
    """GradeCondition 构造校验 (由 node_args 的 grade 派生的值对象)。"""

    def test_valid_normalizes_case(self):
        cond = GradeCondition(node='f', grade='s')
        assert cond.node == 'F'
        assert cond.grade == 'S'

    def test_invalid_node_rejected(self):
        with pytest.raises(ValueError, match='节点名'):
            GradeCondition(node='AB', grade='S')
        with pytest.raises(ValueError, match='节点名'):
            GradeCondition(node='1', grade='S')

    def test_invalid_grade_rejected(self):
        with pytest.raises(ValueError, match='战果要求'):
            GradeCondition(node='F', grade='X')


class TestCombatPlanConditions:
    """node_args 的 grade → CombatPlan.conditions 派生慢/快速路径。"""

    def test_node_args_grade_derives_conditions(self):
        plan = CombatPlan.from_dict({'node_args': {'F': {'grade': 'S'}}})
        assert plan.conditions == (GradeCondition('F', 'S'),)
        assert plan.collect_result_info is True  # 派生慢速采集

    def test_multiple_grades_collected(self):
        plan = CombatPlan.from_dict(
            {'node_args': {'F': {'grade': 'S'}, 'G': {'grade': 'A'}}},
        )
        assert plan.conditions == (GradeCondition('F', 'S'), GradeCondition('G', 'A'))

    def test_node_defaults_grade_spreads_to_selected(self):
        """grade 放 node_defaults → selected_nodes 的节点全部继承要求。"""
        plan = CombatPlan.from_dict(
            {'node_defaults': {'grade': 'S'}, 'selected_nodes': ['A', 'F']},
        )
        assert plan.conditions == (GradeCondition('A', 'S'), GradeCondition('F', 'S'))

    def test_no_grade_fast_path(self):
        plan = CombatPlan.from_dict({'node_args': {'F': {'night': True}}})
        assert plan.conditions == ()
        assert plan.collect_result_info is False

    def test_invalid_grade_rejected_at_node_decision(self):
        with pytest.raises(ValueError, match='node grade'):
            CombatPlan.from_dict({'node_args': {'F': {'grade': 'X'}}})

    def test_setter_forces_slow_without_conditions(self):
        """兼容 setter: 运行时赋值 (run_for_times_condition) 只置内部开关。"""
        plan = CombatPlan.from_dict({})
        plan.collect_result_info = True
        assert plan.conditions == ()
        assert plan.collect_result_info is True
        plan.collect_result_info = False
        assert plan.collect_result_info is False

    def test_conditions_plan_transitions_are_slow(self):
        """配置 grade → transitions 走慢速 (RESULT 后继含经验页)。"""
        plan = CombatPlan.from_dict({'node_args': {'F': {'grade': 'S'}}})
        successors = resolve_successors(plan.transitions, CombatPhase.RESULT, '')
        assert CombatPhase.EXP_SETTLEMENT in successors
        # 快速路径 (无 grade) 则穿行直达, 不经过经验页
        plain = CombatPlan.from_dict({})
        plain_successors = resolve_successors(plain.transitions, CombatPhase.RESULT, '')
        assert CombatPhase.EXP_SETTLEMENT not in plain_successors


def test_parse_rule_item_with_arrow() -> None:
    rule = '(BB >= 2) and (CV > 0) => retreat'
    assert _parse_rule_item(rule) == ['(BB >= 2) and (CV > 0)', 'retreat']


def test_parse_rule_item_bare_string() -> None:
    rule = '(BB >= 2) and (CV > 0)'
    assert _parse_rule_item(rule) == ['(BB >= 2) and (CV > 0)', 'retreat']


def test_parse_rule_item_list_format() -> None:
    rule = ['(BB >= 2) and (CV > 0)', 'retreat', 'extra']
    assert _parse_rule_item(rule) == ['(BB >= 2) and (CV > 0)', 'retreat']


def test_parse_rule_item_invalid() -> None:
    with pytest.raises(ValueError, match='无法解析规则'):
        _parse_rule_item(['only_one'])


def test_node_decision_from_dict_full() -> None:
    data: dict[str, Any] = {
        'formation': 1,
        'night': True,
        'proceed': False,
        'proceed_stop': 1,
        'enemy_rules': ['BB >= 2 => retreat'],
        'enemy_formation_rules': ['单纵阵 => retreat'],
        'detour': True,
        'long_missile_support': True,
        'SL_when_spot_enemy_fails': True,
        'SL_when_detour_fails': False,
        'SL_when_enter_fight': True,
        'formation_when_spot_enemy_fails': 3,
    }
    decision = NodeDecision.from_dict(data)
    assert decision.formation == Formation.single_column
    assert decision.night is True
    assert decision.proceed is False
    assert decision.proceed_stop == RepairMode.moderate_damage
    assert decision.enemy_rules is not None
    assert decision.formation_rules is not None
    assert decision.detour is True
    assert decision.long_missile_support is True
    assert decision.SL_when_spot_enemy_fails is True
    assert decision.SL_when_detour_fails is False
    assert decision.SL_when_enter_fight is True
    assert decision.formation_when_spot_enemy_fails == Formation.circular


def test_combat_plan_post_init_expands_repair_mode() -> None:
    plan = CombatPlan(repair_mode=RepairMode.moderate_damage)
    assert isinstance(plan.repair_mode, list)
    assert len(plan.repair_mode) == 6
    assert all(r == RepairMode.moderate_damage for r in plan.repair_mode)


def test_combat_plan_post_init_keeps_list() -> None:
    modes = [RepairMode.severe_damage] * 6
    plan = CombatPlan(repair_mode=modes)
    assert plan.repair_mode is modes


@pytest.mark.parametrize(
    'mode',
    [
        CombatMode.NORMAL,
        CombatMode.BATTLE,
        CombatMode.EXERCISE,
        CombatMode.DECISIVE,
        CombatMode.EVENT,
    ],
)
def test_combat_plan_transitions_and_end_phase(mode: str) -> None:
    plan = CombatPlan(mode=mode)
    assert plan.transitions == MODE_TRANSITIONS[mode]
    assert plan.end_phase == MODE_END_PHASES[mode]


def test_combat_plan_get_node_decision_existing() -> None:
    node_a = NodeDecision.from_dict({'night': True})
    default = NodeDecision.from_dict({'night': False})
    plan = CombatPlan(nodes={'A': node_a}, default_node=default)
    assert plan.get_node_decision('A').night is True


def test_combat_plan_get_node_decision_missing_returns_default() -> None:
    default = NodeDecision.from_dict({'night': False})
    plan = CombatPlan(default_node=default)
    assert plan.get_node_decision('B').night is False


def test_combat_plan_from_dict_node_defaults_merging() -> None:
    data: dict[str, Any] = {
        'node_defaults': {'night': True, 'formation': 1},
        'node_args': {
            'A': {'formation': 3},
        },
    }
    plan = CombatPlan.from_dict(data)
    decision = plan.get_node_decision('A')
    assert decision.night is True
    assert decision.formation == Formation.circular


def test_combat_plan_from_dict_selected_nodes_backfill() -> None:
    data: dict[str, Any] = {
        'node_defaults': {'night': True},
        'selected_nodes': ['A', 'B'],
    }
    plan = CombatPlan.from_dict(data)
    assert 'A' in plan.nodes
    assert 'B' in plan.nodes
    assert plan.get_node_decision('A').night is True
    assert plan.get_node_decision('B').night is True


def test_combat_plan_from_dict_event_name() -> None:
    data: dict[str, Any] = {'event': '20260212'}
    plan = CombatPlan.from_dict(data)
    assert plan.event_name == '20260212'


def test_combat_plan_from_yaml(monkeypatch: pytest.MonkeyPatch) -> None:
    data: dict[str, Any] = {'mode': 'battle', 'chapter': 5}
    monkeypatch.setattr('autowsgr.combat.plan.load_yaml', lambda _path: data)
    plan = CombatPlan.from_yaml('/fake/path/plan.yaml')
    assert plan.name == 'plan'
    assert plan.mode == CombatMode.BATTLE
    assert plan.chapter == 5
