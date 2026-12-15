"""单场结果、历史记录与战果条件判定。"""

from __future__ import annotations

import pytest

from autowsgr.combat.history import (
    CombatEvent,
    CombatHistory,
    CombatResult,
    EventType,
    FightResult,
    grade_condition_met,
)
from autowsgr.combat.plan import GradeCondition
from autowsgr.types import ConditionFlag


class TestFightResult:
    """FightResult 比较测试。"""

    def test_comparison(self):
        s = FightResult(grade='S')
        a = FightResult(grade='A')
        b = FightResult(grade='B')

        assert a < s
        assert b < a
        assert s > a
        assert s >= 'S'
        assert a < 'S'

    def test_str(self):
        fr = FightResult(mvp=3, grade='S')
        assert 'MVP=3' in str(fr)
        assert 'S' in str(fr)

    def test_str_with_data(self) -> None:
        fr = FightResult(mvp=2, grade='S', dropped_ship='岛风')
        s = str(fr)
        assert 'MVP=2' in s
        assert '掉落=岛风' in s
        assert '评价=S' in s

    def test_grade_comparison_with_str(self) -> None:
        s = FightResult(grade='S')
        assert s > 'A'
        assert s >= 'S'
        assert s < 'SS'

    def test_grade_comparison_not_implemented(self) -> None:
        s = FightResult(grade='S')
        with pytest.raises(TypeError):
            _ = s < 123


class TestCombatHistory:
    """CombatHistory 测试。"""

    def test_add_and_reset(self):
        h = CombatHistory()
        h.add(CombatEvent(EventType.SPOT_ENEMY, node='A', action='战斗'))
        assert len(h) == 1
        h.reset()
        assert len(h) == 0

    def test_last_node(self):
        h = CombatHistory()
        h.add(CombatEvent(EventType.SPOT_ENEMY, node='A'))
        h.add(CombatEvent(EventType.RESULT, node='B'))
        assert h.last_node == 'B'

    def test_get_fight_results(self):
        h = CombatHistory()
        h.add(CombatEvent(EventType.RESULT, node='A', result='S'))
        h.add(CombatEvent(EventType.RESULT, node='B', result='A'))
        results = h.get_fight_results()
        assert isinstance(results, dict)
        assert 'A' in results
        assert 'B' in results

    def test_str(self):
        h = CombatHistory()
        h.add(CombatEvent(EventType.SPOT_ENEMY, node='A', action='战斗'))
        text = str(h)
        assert 'SPOT_ENEMY' in text
        assert 'A' in text

    def test_get_fight_results_empty(self) -> None:
        h = CombatHistory()
        # 空结果时返回空 dict（因为 results_list or results_dict）
        assert h.get_fight_results() == {}

    def test_get_fight_results_with_ship_drop(self) -> None:
        h = CombatHistory()
        h.add(CombatEvent(EventType.RESULT, node='A', result='S'))
        h.add(CombatEvent(EventType.GET_SHIP, result='岛风'))
        results = h.get_fight_results_list()
        assert len(results) == 1
        assert results[0].grade == 'S'
        assert results[0].dropped_ship == '岛风'

    def test_get_fight_results_dict_format(self) -> None:
        h = CombatHistory()
        h.add(CombatEvent(EventType.RESULT, node='A', result='S'))
        h.add(CombatEvent(EventType.RESULT, node='B', result='A'))
        results = h.get_fight_results()
        assert isinstance(results, dict)
        assert results['A'].grade == 'S'
        assert results['B'].grade == 'A'

    def test_str_repr(self) -> None:
        h = CombatHistory()
        h.add(CombatEvent(EventType.SL))
        assert repr(h) == 'CombatHistory(1 events)'
        assert 'SL' in str(h)

    def test_empty_history_has_no_last_node(self) -> None:
        assert CombatHistory().last_node == ''


def _result_with_grades(*pairs: tuple[str, str]) -> CombatResult:
    """构造带 RESULT 事件的 CombatResult (pairs: (node, grade))。"""
    result = CombatResult()
    for node, grade in pairs:
        result.history.add(
            CombatEvent(event_type=EventType.RESULT, node=node, result=grade),
        )
    return result


class TestGradeConditionMet:
    """grade_condition_met 谓词: 指定节点最后一次结算 >= 条件等级。"""

    cond = GradeCondition(node='F', grade='S')

    def test_met_when_grade_reached(self):
        assert grade_condition_met(self.cond, _result_with_grades(('F', 'S'))) is True
        assert grade_condition_met(self.cond, _result_with_grades(('F', 'SS'))) is True

    def test_not_met_when_grade_below(self):
        assert grade_condition_met(self.cond, _result_with_grades(('F', 'A'))) is False

    def test_not_met_when_node_absent(self):
        assert grade_condition_met(self.cond, _result_with_grades(('A', 'SS'))) is False

    def test_not_met_when_no_fight_results(self):
        assert grade_condition_met(self.cond, CombatResult()) is False

    def test_multiple_visits_use_last(self):
        """同一节点多次结算 (多次经过) 取最后一次。"""
        result = _result_with_grades(('F', 'S'), ('F', 'A'))
        assert grade_condition_met(self.cond, result) is False


class TestCombatEvent:
    """CombatEvent 测试。"""

    def test_str_basic(self) -> None:
        event = CombatEvent(event_type=EventType.RESULT, node='A', result='S')
        assert '[RESULT]' in str(event)
        assert '节点=A' in str(event)
        assert '结果=S' in str(event)

    def test_str_minimal(self) -> None:
        event = CombatEvent(event_type=EventType.SL)
        assert str(event) == '[SL]'

    def test_defaults(self) -> None:
        event = CombatEvent(event_type=EventType.FORMATION)
        assert event.node == ''
        assert event.action == ''
        assert event.enemies is None
        assert event.extra == {}


class TestCombatResult:
    """CombatResult 测试。"""

    def test_defaults(self) -> None:
        result = CombatResult()
        assert result.flag == ConditionFlag.FIGHT_END
        assert result.node_count == 0
        assert result.ship_full is False

    def test_fight_results_property(self) -> None:
        result = CombatResult()
        result.history.add(CombatEvent(EventType.RESULT, result='S'))
        frs = result.fight_results
        assert len(frs) == 1
        assert frs[0].grade == 'S'
