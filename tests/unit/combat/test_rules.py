"""条件解析、规则优先级和动作转换。"""

from __future__ import annotations

import pytest

from autowsgr.combat.rules import (
    Condition,
    Rule,
    RuleAction,
    RuleEngine,
    RuleResult,
    _parse_action_value,
    _parse_legacy_condition,
)
from autowsgr.types import Formation


class TestCondition:
    """Condition 评估测试。"""

    def test_greater(self):
        c = Condition(field='BB', op='>=', value=2)
        assert c.evaluate({'BB': 2})
        assert c.evaluate({'BB': 3})
        assert not c.evaluate({'BB': 1})

    def test_less_than(self):
        c = Condition(field='CV', op='<', value=2)
        assert c.evaluate({'CV': 1})
        assert not c.evaluate({'CV': 2})

    def test_missing_field(self):
        c = Condition(field='SS', op='>', value=0)
        assert not c.evaluate({'BB': 1})  # SS defaults to 0

    def test_invalid_op(self):
        with pytest.raises(ValueError, match='不支持'):
            Condition(field='BB', op='~=', value=1)


class TestRule:
    """Rule 评估测试。"""

    def test_all_conditions_must_match(self):
        rule = Rule(
            conditions=[
                Condition('BB', '>=', 2),
                Condition('CV', '>', 0),
            ],
            action=RuleAction.retreat(),
        )
        assert rule.evaluate({'BB': 3, 'CV': 1})
        assert not rule.evaluate({'BB': 3, 'CV': 0})
        assert not rule.evaluate({'BB': 1, 'CV': 1})


class TestRuleEngine:
    """RuleEngine 测试。"""

    def test_first_match_wins(self):
        engine = RuleEngine(
            rules=[
                Rule([Condition('BB', '>=', 3)], RuleAction.retreat()),
                Rule([Condition('CV', '>', 0)], RuleAction.detour()),
            ]
        )
        # BB=3 matches first rule
        result = engine.evaluate({'BB': 3, 'CV': 1})
        assert result.result == RuleResult.RETREAT

        # BB=1, CV=1 matches second rule
        result = engine.evaluate({'BB': 1, 'CV': 1})
        assert result.result == RuleResult.DETOUR

    def test_default_action(self):
        engine = RuleEngine(rules=[Rule([Condition('BB', '>=', 10)], RuleAction.retreat())])
        result = engine.evaluate({'BB': 1})
        assert result.result == RuleResult.NO_ACTION

    def test_from_legacy_rules(self):
        engine = RuleEngine.from_legacy_rules(
            [
                ['(BB >= 2) and (CV > 0)', 'retreat'],
                ['(SS >= 3)', 4],
            ]
        )
        assert len(engine.rules) == 2

        result = engine.evaluate({'BB': 3, 'CV': 1})
        assert result.result == RuleResult.RETREAT

        result = engine.evaluate({'SS': 3})
        assert result.result == RuleResult.FORMATION
        assert result.formation == Formation.wedge

    def test_from_formation_rules(self):
        engine = RuleEngine.from_formation_rules(
            [
                ['单纵阵', 'retreat'],
                ['复纵阵', 4],
            ]
        )
        result = engine.evaluate_formation('单纵阵')
        assert result.result == RuleResult.RETREAT

        result = engine.evaluate_formation('复纵阵')
        assert result.result == RuleResult.FORMATION
        assert result.formation == Formation.wedge

        result = engine.evaluate_formation('轮型阵')
        assert result.result == RuleResult.NO_ACTION


class TestParseLegacyCondition:
    """旧格式条件解析测试。"""

    def test_simple(self):
        conditions = _parse_legacy_condition('(BB >= 2)')
        assert len(conditions) == 1
        assert conditions[0].field == 'BB'
        assert conditions[0].op == '>='
        assert conditions[0].value == 2

    def test_compound_and(self):
        conditions = _parse_legacy_condition('(BB >= 2) and (CV > 0)')
        assert len(conditions) == 2
        assert conditions[0].field == 'BB'
        assert conditions[1].field == 'CV'

    def test_complex(self):
        conditions = _parse_legacy_condition('(SS >= 2) and (DD <= 3)')
        assert len(conditions) == 2
        assert conditions[0].field == 'SS'
        assert conditions[0].op == '>='
        assert conditions[1].field == 'DD'
        assert conditions[1].op == '<='

    def test_sum_expression(self):
        conditions = _parse_legacy_condition('(CL + DD >= 1)')
        assert len(conditions) == 1
        assert conditions[0].field == 'CL+DD'
        assert conditions[0].op == '>='
        assert conditions[0].value == 1

    def test_sum_expression_triple(self):
        conditions = _parse_legacy_condition('(CL + DD + CA >= 3)')
        assert len(conditions) == 1
        assert conditions[0].field == 'CL+DD+CA'
        assert conditions[0].op == '>='
        assert conditions[0].value == 3

    def test_sum_compound_and(self):
        conditions = _parse_legacy_condition('(CL + DD >= 1) and (BB >= 2)')
        assert len(conditions) == 2
        assert conditions[0].field == 'CL+DD'
        assert conditions[1].field == 'BB'

    def test_invalid_raises(self):
        with pytest.raises(ValueError, match='无法解析'):
            _parse_legacy_condition('hello world')

    @pytest.mark.parametrize(
        'condition',
        [
            'BB > 0 trailing garbage',
            'BB > 0 or CV > 0',
            '',
            '   ',
            'BB > 0 and',
        ],
    )
    def test_rejects_unsupported_or_trailing_tokens(self, condition: str):
        with pytest.raises(ValueError, match='无法解析'):
            _parse_legacy_condition(condition)

    def test_rejects_or_instead_of_changing_to_and(self):
        with pytest.raises(ValueError, match='无法解析'):
            RuleEngine.from_legacy_rules([['BB > 0 or CV > 0', 'retreat']])

    @pytest.mark.parametrize('condition', ['SAP != 1', 'ZZ > 0'])
    def test_rejects_unknown_ship_type_codes(self, condition: str):
        with pytest.raises(ValueError, match='未知舰种代码'):
            _parse_legacy_condition(condition)

    def test_accepts_total_ship_count_code(self):
        assert _parse_legacy_condition('ALL == 6') == [
            Condition(field='ALL', op='==', value=6),
        ]

    @pytest.mark.parametrize(
        'condition',
        [
            '(BB > 0',
            'BB > 0)',
            'BB > 0) and (CV > 0',
            '(BB > 0 and (CV > 0)',
            'BB > 0 and CV > 0)',
        ],
    )
    def test_rejects_unbalanced_parentheses(self, condition: str):
        with pytest.raises(ValueError, match='无法解析'):
            _parse_legacy_condition(condition)

    @pytest.mark.parametrize('code', ['CBG', 'BBG', 'BG', 'AP'])
    def test_wiki_codes_are_independent(self, code: str) -> None:
        rule = RuleEngine.from_legacy_rules([[f'{code} > 0', 'retreat']])
        for other in ('CBG', 'BBG', 'BG', 'AP'):
            action = RuleResult.RETREAT if code == other else RuleResult.NO_ACTION
            assert rule.evaluate({other: 1}).result is action

    def test_sum_keeps_distinct_codes(self) -> None:
        rule = RuleEngine.from_legacy_rules([['CBG + BG + BBG >= 3', 'retreat']])
        assert rule.evaluate({'CBG': 1, 'BG': 1, 'BBG': 1}).result is RuleResult.RETREAT
        assert rule.evaluate({'BG': 2}).result is RuleResult.NO_ACTION

    @pytest.mark.parametrize('code', ['NAP', 'AABG'])
    def test_unknown_codes_are_rejected(self, code: str) -> None:
        with pytest.raises(ValueError, match='未知舰种代码'):
            _parse_legacy_condition(f'{code} > 0')

    def test_rejects_boolean_formation_action(self):
        with pytest.raises(ValueError, match='无法识别的动作值'):
            RuleEngine.from_legacy_rules([['BB > 0', True]])

    def test_action_strings_ignore_surrounding_whitespace(self):
        engine = RuleEngine.from_legacy_rules([['BB > 0', ' retreat ']])

        assert engine.evaluate({'BB': 1}).result is RuleResult.RETREAT


class TestConditionSumEvaluation:
    """Condition '+' sum evaluation tests."""

    def test_sum_basic(self):
        c = Condition(field='CL+DD', op='>=', value=2)
        assert c.evaluate({'CL': 1, 'DD': 1})
        assert c.evaluate({'CL': 2, 'DD': 0})
        assert not c.evaluate({'CL': 0, 'DD': 1})

    def test_sum_missing_fields(self):
        c = Condition(field='CL+DD', op='>=', value=1)
        assert c.evaluate({'CL': 1})
        assert not c.evaluate({'BB': 5})

    def test_sum_legacy_roundtrip(self):
        engine = RuleEngine.from_legacy_rules([['(CL + DD >= 2) and (BB > 0)', 'retreat']])
        assert engine.evaluate({'CL': 1, 'DD': 1, 'BB': 1}).result == RuleResult.RETREAT
        assert engine.evaluate({'CL': 0, 'DD': 0, 'BB': 3}).result == RuleResult.NO_ACTION


def test_rule_action_no_action() -> None:
    action = RuleAction.no_action()
    assert action.result == RuleResult.NO_ACTION
    assert action.formation is None


@pytest.mark.parametrize(
    ('op', 'value', 'context', 'expected'),
    [
        ('>', 2, {'BB': 3}, True),
        ('>', 2, {'BB': 1}, False),
        ('>=', 2, {'BB': 2}, True),
        ('>=', 2, {'BB': 1}, False),
        ('<', 2, {'BB': 1}, True),
        ('<', 2, {'BB': 3}, False),
        ('<=', 2, {'BB': 2}, True),
        ('<=', 2, {'BB': 3}, False),
        ('==', 2, {'BB': 2}, True),
        ('==', 2, {'BB': 3}, False),
        ('!=', 2, {'BB': 3}, True),
        ('!=', 2, {'BB': 2}, False),
    ],
)
def test_condition_operators(op: str, value: int, context: dict[str, int], expected: bool) -> None:
    cond = Condition(field='BB', op=op, value=value)
    assert cond.evaluate(context) == expected


def test_condition_missing_field_defaults_to_zero() -> None:
    cond = Condition(field='CV', op='==', value=0)
    assert cond.evaluate({'BB': 2}) is True


def test_parse_action_value_retreat() -> None:
    assert _parse_action_value('retreat') == RuleAction.retreat()


def test_parse_action_value_detour() -> None:
    assert _parse_action_value('detour') == RuleAction.detour()


def test_parse_action_value_int_formation() -> None:
    action = _parse_action_value(4)
    assert action == RuleAction.set_formation(Formation.wedge)


def test_parse_action_value_string_number_fallback() -> None:
    action = _parse_action_value('4')
    assert action == RuleAction.set_formation(Formation.wedge)


def test_parse_action_value_invalid_raises() -> None:
    with pytest.raises(ValueError, match='无法识别的动作值'):
        _parse_action_value('flyaway')


def test_evaluate_formation_matching() -> None:
    engine = RuleEngine.from_formation_rules(
        [
            ['梯形阵', 'detour'],
        ]
    )
    assert engine.evaluate_formation('梯形阵') == RuleAction.detour()


def test_evaluate_formation_non_matching() -> None:
    engine = RuleEngine.from_formation_rules(
        [
            ['梯形阵', 'detour'],
        ]
    )
    assert engine.evaluate_formation('单横阵') == RuleAction.no_action()
