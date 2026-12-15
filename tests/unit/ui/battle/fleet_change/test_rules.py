"""编队槽位候选和约束。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from autowsgr.combat.fleet import FleetSlotRule, ShipSelector
from autowsgr.emulator import AndroidController
from autowsgr.types import ShipType
from autowsgr.ui.battle.fleet_change._change import _ShipSelection
from autowsgr.ui.battle.preparation import BattlePreparationPage

from tests.unit.ui.battle._helpers import _candidate_rule, _make_ctx, _rule, _snapshot


class TestFleetSlotRules:
    @pytest.mark.parametrize(
        ('raw', 'expected'),
        [
            (None, None),
            ('  岛风  ', '岛风'),
            ('岛风·改', '岛风'),
            ('飞龙（苍青幻影）', '飞龙'),
            ('', None),
        ],
    )
    def test_normalize_ship_name(self, raw: str | None, expected: str | None) -> None:
        options = BattlePreparationPage._slot_options(raw, selector=None)
        assert [option.name for option in options] == ([expected] if expected else [])

    def test_primary_and_candidates_keep_independent_rules(self):
        selector = _rule(
            {
                'name': '密苏里',
                'candidates': [
                    {
                        'name': '衣阿华',
                        'ship_type': ['BC'],
                        'min_level': 90,
                        'max_level': 105,
                    },
                    {
                        'name': '密苏里',
                        'ship_type': ['BB'],
                        'min_level': 80,
                        'max_level': 110,
                    },
                ],
                'ship_type': ['BB'],
                'min_level': 100,
                'max_level': 110,
            },
        )

        assert selector.primary == ShipSelector(
            name='密苏里',
            ship_types=(ShipType.BB,),
            min_level=100,
            max_level=110,
        )
        assert selector.candidates == (
            ShipSelector(
                name='衣阿华',
                ship_types=(ShipType.BC,),
                min_level=90,
                max_level=105,
            ),
            ShipSelector(
                name='密苏里',
                ship_types=(ShipType.BB,),
                min_level=80,
                max_level=110,
            ),
        )

    def test_candidate_only_rules_keep_order_and_relax_constraints(self):
        rule = _rule(
            {
                'candidates': [
                    {
                        'name': '胡德',
                        'ship_type': ['BC'],
                        'min_level': 90,
                    },
                    {
                        'name': '扶桑',
                        'ship_type': ['BB'],
                        'max_level': 110,
                    },
                ],
            },
        )

        assert rule.primary is None
        assert rule.candidates == (
            ShipSelector(
                name='胡德',
                ship_types=(ShipType.BC,),
                min_level=90,
            ),
            ShipSelector(
                name='扶桑',
                ship_types=(ShipType.BB,),
                max_level=110,
            ),
        )

    def test_existing_strict_primary_is_reselected_for_constraint_validation(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        rule = _rule(
            {
                'name': '密苏里',
                'ship_type': ['BB'],
                'min_level': 100,
                'max_level': 110,
            },
        )
        current = ['密苏里', None, None, None, None, None]
        option = rule.primary
        assert option is not None

        with (
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=[_snapshot(current) for _ in range(4)],
            ),
            patch.object(
                page,
                '_try_select_option',
                return_value=_ShipSelection('密苏里', option),
            ) as select_option,
            patch.object(page, '_change_single_ship') as change_ship,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert page.change_fleet(None, [rule])

        select_option.assert_called_once_with(
            0,
            ShipSelector(
                name='密苏里',
                ship_types=(ShipType.BB,),
                min_level=100,
                max_level=110,
            ),
        )
        change_ship.assert_not_called()

    def test_existing_candidate_only_ship_requires_its_constraints(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        rule = _rule(
            {
                'candidates': [
                    {
                        'name': '胡德',
                        'ship_type': ['BC'],
                        'min_level': 90,
                    },
                ],
            },
        )
        current = ['胡德', None, None, None, None, None]

        with (
            patch.object(
                page,
                'detect_fleet_snapshot',
                return_value=_snapshot(current),
            ),
            patch.object(
                page,
                '_try_select_option',
                return_value=_ShipSelection('胡德', rule.candidates[0]),
            ) as select_option,
            patch.object(page, '_change_single_ship') as change_ship,
        ):
            assert page.change_fleet(None, [rule])

        select_option.assert_called_once_with(0, rule.candidates[0])
        change_ship.assert_not_called()

    def test_existing_candidate_does_not_replace_available_strict_primary(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        rule = _rule(
            {
                'name': '密苏里',
                'ship_type': ['BB'],
                'min_level': 100,
                'candidates': [{'name': '衣阿华'}],
            },
        )
        current = ['衣阿华', None, None, None, None, None]
        target = ['密苏里', None, None, None, None, None]
        primary = rule.primary
        assert primary is not None

        with (
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=[
                    _snapshot(current),
                    _snapshot(target),
                    _snapshot(target),
                    _snapshot(target),
                ],
            ),
            patch.object(
                page,
                '_try_select_option',
                return_value=_ShipSelection('密苏里', primary),
            ) as select_option,
            patch.object(page, '_change_single_ship', return_value=None),
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert page.change_fleet(None, [rule])

        select_option.assert_called_once_with(1, primary)
        assert page.last_changed_fleet == target

    def test_strict_primary_failure_then_reuses_existing_candidate(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        rule = _rule(
            {
                'name': '密苏里',
                'ship_type': ['BB'],
                'min_level': 100,
                'candidates': [{'name': '衣阿华'}],
            },
        )
        current = ['衣阿华', None, None, None, None, None]
        primary = rule.primary
        assert primary is not None

        with (
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=[_snapshot(current) for _ in range(4)],
            ),
            patch.object(
                page,
                '_try_select_option',
                return_value=_ShipSelection(None, primary),
            ) as select_option,
            patch.object(page, '_change_single_ship') as change_ship,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert page.change_fleet(None, [rule])

        select_option.assert_called_once_with(1, primary)
        change_ship.assert_not_called()
        assert page.last_changed_fleet == current

    def test_primary_identity_is_reserved_from_candidate_only_slot(self):
        primary_rule = FleetSlotRule(primary=ShipSelector(name='A'))
        candidate_only = _candidate_rule('A', 'B')
        assigned = BattlePreparationPage._plan_target_options(
            [candidate_only, primary_rule, None, None, None, None],
            ['A', 'B', None, None, None, None],
        )

        assert BattlePreparationPage._target_names(assigned or []) == [
            'B',
            'A',
            None,
            None,
            None,
            None,
        ]

    def test_fallback_replans_all_unlocked_candidate_slots(self):
        selectors: list[FleetSlotRule | None] = [
            FleetSlotRule(
                primary=ShipSelector(name='A'),
                candidates=(ShipSelector(name='B', relaxed_constraints=True),),
            ),
            _candidate_rule('B', 'C'),
            None,
            None,
            None,
            None,
        ]
        assert selectors[0] is not None
        primary = selectors[0].primary
        assert primary is not None
        assigned = BattlePreparationPage._plan_target_options(
            selectors,
            ['B', 'C', None, None, None, None],
            {(0, primary)},
        )

        assert BattlePreparationPage._target_names(assigned or []) == [
            'B',
            'C',
            None,
            None,
            None,
            None,
        ]

    def test_same_name_fallback_keeps_exact_candidate_rule(self):
        rule = _rule(
            {
                'name': '密苏里',
                'ship_type': ['BB'],
                'min_level': 100,
                'candidates': [{'name': '密苏里'}],
            },
        )
        primary = rule.primary
        assert primary is not None
        assigned = BattlePreparationPage._plan_target_options(
            [rule, None, None, None, None, None],
            unavailable={(0, primary)},
        )

        assert assigned is not None
        assert assigned[0] is not None
        assert assigned[0] == ShipSelector(
            name='密苏里',
            relaxed_constraints=False,
        )

    def test_existing_members_are_matched_only_once(self):
        current = ['炽热', '絮弗伦', '岛风', '黑潮', None, None]
        desired: list[str | None] = ['岛风', '黑潮', '阳炎', '早春', '吹雪', '初夏']
        shared = ['岛风', '黑潮', '阳炎', '早春', '吹雪', '初夏']
        selectors: list[FleetSlotRule | None] = [
            _candidate_rule('岛风'),
            *[_candidate_rule(*shared) for _ in range(5)],
        ]

        ok, matched_slots = BattlePreparationPage._match_existing_members(
            current,
            desired,
            selectors,
        )

        assert matched_slots == {0, 1}
        assert ok == [False, False, True, True, False, False]

    def test_final_validation_rejects_duplicate_names(self):
        current = ['岛风', '岛风', None, None, None, None]

        assert not BattlePreparationPage._validate_with_selector(
            current,
            current,
            [None] * 6,
        )

    def test_strict_constraints_require_selection_verification(self):
        current = ['密苏里', None, None, None, None, None]
        selectors: list[FleetSlotRule | None] = [
            _rule(
                {
                    'name': '密苏里',
                    'ship_type': ['BB'],
                    'min_level': 100,
                },
            ),
            None,
            None,
            None,
            None,
            None,
        ]

        assert not BattlePreparationPage._validate_with_selector(
            current,
            current,
            selectors,
        )
        assert BattlePreparationPage._validate_with_selector(
            current,
            current,
            selectors,
            {0},
        )
