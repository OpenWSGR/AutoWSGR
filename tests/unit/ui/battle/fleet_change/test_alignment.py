"""编队位置对齐。"""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.combat.fleet import FleetSlotRule, ShipSelector, exact_fleet_rules
from autowsgr.emulator import AndroidController
from autowsgr.ui.battle.fleet_change._change import _ShipSelection
from autowsgr.ui.battle.preparation import BattlePreparationPage

from tests.unit.ui.battle._helpers import _candidate_rule, _make_ctx


class TestFleetAlignment:
    def test_fleet_change_tries_candidates_in_rule_order(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        primary = ShipSelector(name='U-47')
        candidate = ShipSelector(name='U-96', relaxed_constraints=True)

        with (
            patch.object(page, 'click_ship_slot'),
            patch('autowsgr.ui.utils.wait_for_page'),
            patch(
                'autowsgr.ui.choose_ship_page.ChooseShipPage.change_single_ship',
                side_effect=[None, 'U-96'],
            ) as change_single_ship,
        ):
            selected = page._change_single_ship(
                0,
                'U-47',
                selector=(primary, candidate),
            )

        assert selected == 'U-96'
        assert change_single_ship.call_args_list == [
            call(primary, use_search=True),
            call(candidate, use_search=True),
        ]

    def test_slot_failure_does_not_borrow_another_slot_candidates(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        current = [None] * 6
        occupied = [False] * 6
        selectors: list[FleetSlotRule | None] = [
            _candidate_rule('契卡洛夫', min_level=100),
            _candidate_rule('岛风', '黑潮', min_level=100),
            None,
            None,
            None,
            None,
        ]
        assigned = BattlePreparationPage._plan_target_options(selectors)
        assert assigned is not None

        with (
            patch.object(
                page,
                '_try_select_option',
                side_effect=RuntimeError('未找到契卡洛夫'),
            ) as select_option,
            pytest.raises(RuntimeError, match='契卡洛夫'),
        ):
            page._align_member_set(
                current,
                occupied,
                assigned,
                selectors,
                set(),
                set(),
                {},
            )

        select_option.assert_called_once_with(
            0,
            ShipSelector(
                name='契卡洛夫',
                min_level=100,
                relaxed_constraints=True,
            ),
        )

    def test_existing_primary_members_are_kept_until_final_reorder(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        current: list[str | None] = ['X', 'A', 'C', 'E', 'Y', 'Z']
        occupied = [True] * 6
        selectors: list[FleetSlotRule | None] = list(
            exact_fleet_rules(['A', 'B', 'C', 'D', 'E', 'F']),
        )
        assigned = BattlePreparationPage._plan_target_options(selectors, current)
        assert assigned is not None
        selected: list[tuple[int, str]] = []

        def select_option(slot: int, option: ShipSelector) -> _ShipSelection:
            selected.append((slot, option.name))
            return _ShipSelection(option.name, option)

        with (
            patch.object(page, '_try_select_option', side_effect=select_option),
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._align_member_set(
                current,
                occupied,
                assigned,
                selectors,
                set(),
                set(),
                {},
            )

        assert selected == [(0, 'B'), (4, 'D'), (5, 'F')]
        assert current == ['B', 'A', 'C', 'E', 'D', 'F']

        with patch('autowsgr.ui.battle.fleet_change._change.time.sleep'):
            page._reorder(current, ['A', 'B', 'C', 'D', 'E', 'F'])

        assert current == ['A', 'B', 'C', 'D', 'E', 'F']

    def test_technical_selection_error_does_not_enable_fallback(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        rule = FleetSlotRule(
            primary=ShipSelector(name='A'),
            candidates=(ShipSelector(name='B', relaxed_constraints=True),),
        )
        selectors: list[FleetSlotRule | None] = [rule, None, None, None, None, None]
        assigned = BattlePreparationPage._plan_target_options(selectors)
        assert assigned is not None
        unavailable: set[tuple[int, ShipSelector]] = set()

        with (
            patch.object(
                page,
                '_try_select_option',
                side_effect=RuntimeError('控制器断开'),
            ),
            pytest.raises(RuntimeError, match='控制器断开'),
        ):
            page._align_member_set(
                [None] * 6,
                [False] * 6,
                assigned,
                selectors,
                set(),
                unavailable,
                {},
            )

        assert unavailable == set()
        assert assigned[0] is not None
        assert assigned[0] == rule.primary

    def test_local_fix_replaces_before_removing(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        current = ['A', 'X', 'C', 'D', None, None]
        occupied = [True, True, True, True, False, False]
        selectors: list[FleetSlotRule | None] = [
            *exact_fleet_rules(['A', 'B', 'C']),
            None,
            None,
            None,
        ]
        assigned = BattlePreparationPage._plan_target_options(selectors)
        assert assigned is not None
        actions: list[str] = []

        with (
            patch.object(
                page,
                '_try_select_option',
                side_effect=lambda _slot, option: (
                    actions.append('replace') or _ShipSelection(option.name, option)
                ),
            ),
            patch.object(
                page,
                '_change_single_ship',
                side_effect=lambda *_args, **_kwargs: actions.append('remove'),
            ),
            patch.object(
                page,
                'detect_fleet_snapshot',
            ) as detect,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._local_fix(
                current,
                occupied,
                assigned,
                selectors,
                set(),
                set(),
                {},
            )

        assert actions[0] == 'replace'
        assert actions[1:] == ['remove', 'remove']
        assert current == ['A', 'C', 'B', None, None, None]
        assert occupied == [True, True, True, False, False, False]
        detect.assert_not_called()

    def test_unknown_occupied_slot_is_not_treated_as_empty(self):
        option = ShipSelector(name='A')
        current = [None, None, None, None, None, None]
        occupied = [True, False, False, False, False, False]

        assert (
            BattlePreparationPage._replacement_slot(
                current,
                occupied,
                option,
                set(),
                None,
                set(),
                0,
            )
            == 1
        )

    def test_unknown_slot_is_used_after_normal_selection_failed(self):
        option = ShipSelector(name='A')
        current = [None, 'X', None, None, None, None]
        occupied = [True, True, False, False, False, False]
        attempted = {(0, option, 2)}

        assert (
            BattlePreparationPage._replacement_slot(
                current,
                occupied,
                option,
                set(),
                None,
                attempted,
                0,
            )
            == 0
        )

    def test_reorder_moves_existing_ship(self):
        ctrl = MagicMock(spec=AndroidController)
        page = BattlePreparationPage(_make_ctx(ctrl))
        current = ['B', 'A', None, None, None, None]

        with patch('autowsgr.ui.battle.fleet_change._change.time.sleep'):
            page._reorder(current, ['A', 'B', None, None, None, None])

        assert current == ['A', 'B', None, None, None, None]
        ctrl.swipe.assert_called_once()
