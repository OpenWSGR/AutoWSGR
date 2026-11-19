"""智能换船与结果核对。"""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.combat.fleet import FleetSlotRule, ShipSelector, exact_fleet_rules
from autowsgr.emulator import AndroidController
from autowsgr.types import ShipType
from autowsgr.ui.battle.fleet_change._change import _ShipSelection
from autowsgr.ui.battle.fleet_change._detect import FleetSnapshot
from autowsgr.ui.battle.preparation import BattlePreparationPage
from autowsgr.vision.ocr_rules import set_user_ship_name_aliases

from tests.unit.ui.battle._helpers import _candidate_rule, _make_ctx, _rule, _snapshot


class TestSmartFleetChange:
    def test_custom_name_search_accepts_standard_name_result(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        set_user_ship_name_aliases({'契卡洛夫': '85工程'})
        old_fleet = ['岛风', None, None, None, None, None]
        target_fleet = ['85工程', None, None, None, None, None]
        snapshots = [
            _snapshot(old_fleet),
            _snapshot(target_fleet),
            _snapshot(target_fleet),
            _snapshot(target_fleet),
        ]

        with (
            patch.object(page, 'get_selected_fleet', return_value=1),
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=snapshots,
            ),
            patch.object(
                page,
                '_try_select_option',
                side_effect=lambda _slot, option: _ShipSelection('85工程', option),
            ) as select_option,
            patch.object(page, '_change_single_ship', return_value=None) as change_ship,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert page.change_fleet(
                1,
                [_rule({'candidates': [{'name': '契卡洛夫'}]})],
            )

        assert select_option.call_args == call(
            1,
            ShipSelector(name='契卡洛夫'),
        )
        change_ship.assert_called_once_with(0, None, slot_occupied=True)

    def test_existing_group_variant_is_reordered_without_reselection(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        set_user_ship_name_aliases({'契卡洛夫': '85工程'})
        old_fleet = ['岛风', '85工程', '扶桑', '长春', None, None]
        target_fleet = ['85工程', '岛风', '长春', '扶桑', None, None]

        def move_ship(src: int, dst: int, current: list[str | None]) -> None:
            current.insert(dst, current.pop(src))

        with (
            patch.object(page, 'get_selected_fleet', return_value=1),
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=[
                    _snapshot(old_fleet),
                    _snapshot(target_fleet),
                ],
            ) as detect,
            patch.object(
                page,
                '_try_select_option',
                return_value=None,
            ) as select_option,
            patch.object(page, '_change_single_ship') as change_ship,
            patch.object(page, '_full_align') as full_align,
            patch.object(page, '_local_fix') as local_fix,
            patch.object(page, '_circular_move', side_effect=move_ship) as circular_move,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert page.change_fleet(
                1,
                [
                    _rule({'candidates': [{'name': '契卡洛夫'}]}),
                    *exact_fleet_rules(['岛风', '长春', '扶桑']),
                ],
            )

        select_option.assert_not_called()
        change_ship.assert_not_called()
        full_align.assert_not_called()
        local_fix.assert_not_called()
        assert detect.call_count == 2
        assert [item.args[:2] for item in circular_move.call_args_list] == [
            (1, 0),
            (3, 2),
        ]

    def test_final_ocr_keeps_confirmed_names_after_reorder(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        old_fleet = ['B', 'A', 'D', 'C', None, None]
        target_fleet = ['A', 'B', 'C', 'D', None, None]
        final_snapshot = _snapshot(
            [None, None, None, None, None, None],
            [True, True, True, True, False, False],
        )

        def move_ship(src: int, dst: int, current: list[str | None]) -> None:
            current.insert(dst, current.pop(src))

        with (
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=[
                    _snapshot(old_fleet),
                    final_snapshot,
                ],
            ) as detect,
            patch.object(page, '_full_align') as full_align,
            patch.object(page, '_local_fix') as local_fix,
            patch.object(page, '_circular_move', side_effect=move_ship) as circular_move,
        ):
            assert page.change_fleet(
                None, exact_fleet_rules([name for name in target_fleet[:4] if name is not None])
            )

        full_align.assert_not_called()
        local_fix.assert_not_called()
        assert detect.call_count == 2
        assert [item.args[:2] for item in circular_move.call_args_list] == [
            (1, 0),
            (3, 2),
        ]
        assert page.last_changed_fleet == target_fleet

    def test_position_snapshot_only_keeps_unknown_occupied_names(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        current = ['A', 'B', 'C', None, None, None]
        snapshot = _snapshot(
            [None, 'X', None, None, None, None],
            [True, True, False, False, False, False],
        )

        names, occupied = page._merge_position_snapshot(current, snapshot)

        assert names == ['A', 'X', None, None, None, None]
        assert occupied == [True, True, False, False, False, False]

    def test_candidate_only_reuses_existing_nonpreferred_candidate(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        old_fleet = ['岛风', '扶桑', None, None, None, None]
        target_fleet = ['扶桑', '岛风', None, None, None, None]

        def move_ship(src: int, dst: int, current: list[str | None]) -> None:
            current.insert(dst, current.pop(src))

        with (
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=[
                    _snapshot(old_fleet),
                    _snapshot(old_fleet),
                    _snapshot(old_fleet),
                    _snapshot(target_fleet),
                ],
            ),
            patch.object(page, '_try_select_option') as select_option,
            patch.object(page, '_change_single_ship') as change_ship,
            patch.object(page, '_circular_move', side_effect=move_ship) as circular_move,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert page.change_fleet(
                None,
                [
                    _candidate_rule('胡德', '扶桑'),
                    *exact_fleet_rules(['岛风']),
                ],
            )

        select_option.assert_not_called()
        change_ship.assert_not_called()
        assert circular_move.call_args.args[:2] == (1, 0)
        assert page.last_changed_fleet == target_fleet

    def test_first_fleet_replaces_before_removing_extra_ship(self):
        """1 队从 AB 改为 C 时，先补入 C，再删除 A/B。"""
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        fleet_a_b = ['A', 'B', None, None, None, None]
        fleet_c = ['C', None, None, None, None, None]
        actions: list[tuple[str, int, str | None]] = []

        def select_option(slot: int, option: ShipSelector) -> _ShipSelection:
            actions.append(('select', slot, option.name))
            return _ShipSelection(option.name, option)

        def change_ship(
            slot: int,
            name: str | None,
            *,
            slot_occupied: bool,
        ) -> None:
            assert slot_occupied
            actions.append(('remove', slot, name))

        with (
            patch.object(page, 'get_selected_fleet', return_value=1),
            patch.object(
                page,
                'detect_fleet_snapshot',
                side_effect=[
                    _snapshot(fleet_a_b),
                    _snapshot(fleet_c),
                ],
            ) as detect,
            patch.object(page, '_try_select_option', side_effect=select_option),
            patch.object(page, '_change_single_ship', side_effect=change_ship),
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert page.change_fleet(1, exact_fleet_rules(['C']))

        assert actions == [
            ('select', 2, 'C'),
            ('remove', 1, None),
            ('remove', 0, None),
        ]
        assert detect.call_args_list == [
            call(expected_pool=['C']),
            call(expected_names=fleet_c),
        ]

    def test_first_fleet_cannot_be_empty(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))

        with (
            patch.object(page, 'get_selected_fleet', return_value=1),
            patch.object(page, 'detect_fleet_snapshot') as detect,
            pytest.raises(ValueError, match='第 1 舰队必须指定旗舰'),
        ):
            page.change_fleet(1, ())

        detect.assert_not_called()

    def test_input_over_six_slots_is_truncated(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        target = ['A', 'B', 'C', 'D', 'E', 'F']

        with patch.object(
            page,
            'detect_fleet_snapshot',
            return_value=_snapshot(target),
        ) as detect:
            assert page.change_fleet(None, exact_fleet_rules([*target, 'G']))

        detect.assert_called_once_with(expected_pool=target)

    def test_duplicate_fixed_names_fail_before_ocr(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))

        with patch.object(page, 'detect_fleet_snapshot') as detect:
            assert not page.change_fleet(None, exact_fleet_rules(['A', 'A']))

        detect.assert_not_called()

    def test_failed_verification_uses_two_local_retries(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        wrong = ['X', None, None, None, None, None]

        with (
            patch.object(
                page,
                'detect_fleet_snapshot',
                return_value=_snapshot(wrong),
            ) as detect,
            patch.object(page, '_full_align') as full_align,
            patch.object(page, '_local_fix') as local_fix,
            patch.object(page, '_reorder'),
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            assert not page.change_fleet(None, exact_fleet_rules(['A']))

        assert full_align.call_count == 1
        assert local_fix.call_count == 2
        expected_names = ['A', None, None, None, None, None]
        assert detect.call_args_list == [
            call(expected_pool=['A']),
            call(expected_names=expected_names),
            call(expected_names=expected_names),
            call(expected_names=expected_names),
            call(expected_names=expected_names),
            call(expected_names=expected_names),
        ]

    def test_snapshot_marks_in_place_strict_slot_as_verified(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        option = ShipSelector(name='A', ship_types=(ShipType.DD,), min_level=100)
        snapshot = FleetSnapshot(
            names=['A', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.DD, None, None, None, None, None],
            ship_levels=[105, None, None, None, None, None],
        )
        verified: set[int] = set()

        page._mark_snapshot_verified_slots(
            snapshot,
            [option, None, None, None, None, None],
            verified,
        )

        assert verified == {0}

    def test_snapshot_rejects_wrong_ship_type(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        option = ShipSelector(name='A', ship_types=(ShipType.DD,), min_level=100)
        snapshot = FleetSnapshot(
            names=['A', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.CL, None, None, None, None, None],
            ship_levels=[105, None, None, None, None, None],
        )
        verified: set[int] = set()

        page._mark_snapshot_verified_slots(
            snapshot,
            [option, None, None, None, None, None],
            verified,
        )

        assert verified == set()

    def test_snapshot_rejects_level_below_min(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        option = ShipSelector(name='A', ship_types=(ShipType.DD,), min_level=100)
        snapshot = FleetSnapshot(
            names=['A', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.DD, None, None, None, None, None],
            ship_levels=[95, None, None, None, None, None],
        )
        verified: set[int] = set()

        page._mark_snapshot_verified_slots(
            snapshot,
            [option, None, None, None, None, None],
            verified,
        )

        assert verified == set()

    def test_snapshot_rejects_missing_level(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        option = ShipSelector(name='A', ship_types=(ShipType.DD,), min_level=100)
        snapshot = FleetSnapshot(
            names=['A', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.DD, None, None, None, None, None],
            ship_levels=[None, None, None, None, None, None],
        )
        verified: set[int] = set()

        page._mark_snapshot_verified_slots(
            snapshot,
            [option, None, None, None, None, None],
            verified,
        )

        assert verified == set()

    def test_snapshot_ignores_relaxed_rules(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        option = ShipSelector(
            name='A',
            ship_types=(ShipType.DD,),
            min_level=100,
            relaxed_constraints=True,
        )
        snapshot = FleetSnapshot(
            names=['A', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.DD, None, None, None, None, None],
            ship_levels=[105, None, None, None, None, None],
        )
        verified: set[int] = set()

        page._mark_snapshot_verified_slots(
            snapshot,
            [option, None, None, None, None, None],
            verified,
        )

        assert verified == set()

    def test_relaxed_assignment_only_requires_matching_name(self):
        option = ShipSelector(
            name='A',
            ship_types=(ShipType.DD,),
            min_level=100,
            relaxed_constraints=True,
        )

        assert BattlePreparationPage._validate_assignment(
            ['A', None, None, None, None, None],
            [True, False, False, False, False, False],
            [option, None, None, None, None, None],
        )
        assert not BattlePreparationPage._validate_assignment(
            [None] * 6,
            [True, False, False, False, False, False],
            [option, None, None, None, None, None],
        )

    def test_strict_assignment_requires_constraint_verification(self):
        option = ShipSelector(
            name='A',
            ship_types=(ShipType.DD,),
            min_level=100,
        )
        current = ['A', None, None, None, None, None]
        occupied = [True, False, False, False, False, False]
        assigned = [option, None, None, None, None, None]

        assert not BattlePreparationPage._validate_assignment(
            current,
            occupied,
            assigned,
        )
        assert BattlePreparationPage._validate_assignment(
            current,
            occupied,
            assigned,
            {0},
        )

    def test_member_set_satisfied_ignores_order_but_rejects_extra_member(self):
        assigned: list[ShipSelector | None] = [
            ShipSelector(name='A'),
            ShipSelector(name='B'),
            None,
            None,
            None,
            None,
        ]
        current = ['B', 'A', None, None, None, None]
        occupied = [True, True, False, False, False, False]

        assert BattlePreparationPage._member_set_satisfied(
            current,
            occupied,
            assigned,
            set(),
        )
        assert not BattlePreparationPage._member_set_satisfied(
            ['B', 'A', 'X', None, None, None],
            [True, True, True, False, False, False],
            assigned,
            set(),
        )

    def test_member_set_satisfied_requires_strict_verification(self):
        assigned: list[ShipSelector | None] = [
            ShipSelector(name='A', ship_types=(ShipType.DD,), min_level=100),
            None,
            None,
            None,
            None,
            None,
        ]
        current = ['A', None, None, None, None, None]
        occupied = [True, False, False, False, False, False]

        assert not BattlePreparationPage._member_set_satisfied(
            current,
            occupied,
            assigned,
            set(),
        )
        assert BattlePreparationPage._member_set_satisfied(
            current,
            occupied,
            assigned,
            {0},
        )

    def test_snapshot_marks_mispositioned_target_as_verified(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        option = ShipSelector(name='A', ship_types=(ShipType.DD,), min_level=100)
        snapshot = FleetSnapshot(
            names=[None, None, 'A', None, None, None],
            occupied=[False, False, True, False, False, False],
            ship_types=[None, None, ShipType.DD, None, None, None],
            ship_levels=[None, None, 105, None, None, None],
        )
        verified: set[int] = set()

        page._mark_snapshot_verified_slots(
            snapshot,
            [option, None, None, None, None, None],
            verified,
        )

        assert verified == {0}

    def test_snapshot_reverifies_in_place_candidate_after_replan(self):
        """主选不在船池时重规划到已就位的备选，直接用首次快照标记为已验证。"""
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        rule = FleetSlotRule(
            primary=ShipSelector(name='A', ship_types=(ShipType.DD,), min_level=100),
            candidates=(ShipSelector(name='B', ship_types=(ShipType.DD,), min_level=100),),
        )
        selectors: list[FleetSlotRule | None] = [rule, None, None, None, None, None]
        current = ['B', None, None, None, None, None]
        occupied = [True, False, False, False, False, False]
        # 首次快照确认槽位 0 的 B 已就位且满足 DD/100 约束。
        page._initial_snapshot = FleetSnapshot(
            names=['B', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.DD, None, None, None, None, None],
            ship_levels=[100, None, None, None, None, None],
        )
        assigned = BattlePreparationPage._plan_target_options(selectors)
        assert assigned is not None
        assert assigned[0] is not None
        assert assigned[0].name == 'A'
        verified: set[int] = set()
        selected: list[str] = []

        def select_option(_slot: int, option: ShipSelector) -> _ShipSelection:
            selected.append(option.name)
            # 主选 A 不在船池，选择失败；已就位的备选 B 不应再被尝试。
            return _ShipSelection(None, option)

        with (
            patch.object(page, '_try_select_option', side_effect=select_option),
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._align_member_set(
                current,
                occupied,
                assigned,
                selectors,
                verified,
                set(),
                {},
            )

        # 主选失败后改派已就位备选 B，且直接用首次快照标记为已验证。
        assert selected == ['A']
        assert assigned[0] is not None
        assert assigned[0].name == 'B'
        assert 0 in verified

    def test_unknown_primary_slot_is_deferred_when_candidate_exists(self):
        primary = ShipSelector(name='A')
        candidate = ShipSelector(name='B')
        rule = FleetSlotRule(primary=primary, candidates=(candidate,))
        snapshot = FleetSnapshot(
            names=[None, 'C', None, None, None, None],
            occupied=[True, True, False, False, False, False],
        )

        assert BattlePreparationPage._deferred_primary_slots(
            snapshot,
            [rule, None, None, None, None, None],
            [primary, None, None, None, None, None],
        ) == {0}

    def test_unknown_primary_only_slot_is_selected_once(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        primary = ShipSelector(name='A', ship_types=(ShipType.DD,))
        rule = FleetSlotRule(primary=primary)
        selectors: list[FleetSlotRule | None] = [rule, None, None, None, None, None]
        assigned: list[ShipSelector | None] = [primary, None, None, None, None, None]
        current = [None, None, None, None, None, None]
        occupied = [True, False, False, False, False, False]
        verified: set[int] = set()
        locked: dict[int, ShipSelector] = {}
        deferred = BattlePreparationPage._deferred_primary_slots(
            FleetSnapshot(names=current, occupied=occupied),
            selectors,
            assigned,
        )

        with (
            patch.object(
                page,
                '_try_select_option',
                return_value=_ShipSelection('A', primary),
            ) as select_option,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._resolve_deferred_primaries(
                current,
                occupied,
                assigned,
                selectors,
                verified,
                set(),
                locked,
                deferred_primary_slots=deferred,
            )

        select_option.assert_called_once_with(0, primary)
        assert current[0] == 'A'
        assert verified == {0}
        assert locked == {0: primary}
        assert deferred == set()

    def test_unknown_primary_only_slot_stops_when_search_is_empty(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        primary = ShipSelector(name='A')
        rule = FleetSlotRule(primary=primary)
        snapshot = FleetSnapshot(
            names=[None, None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
        )

        with (
            patch.object(page, '_detect_initial_snapshot', return_value=snapshot),
            patch.object(
                page,
                '_try_select_option',
                return_value=_ShipSelection(None, primary),
            ) as select_option,
            patch.object(page, 'detect_fleet_snapshot') as detect,
            patch('autowsgr.ui.battle.fleet_change._change._log.error') as log_error,
        ):
            assert not page.change_fleet(None, [rule])

        select_option.assert_called_once_with(0, primary)
        detect.assert_not_called()
        errors = [str(item.args[1]) for item in log_error.call_args_list]
        selection_error = next(error for error in errors if "槽位 1 的主选 'A' 选择失败" in error)
        assert '主选 OCR 识别失败' in selection_error
        assert '账号不存在该舰船' in selection_error
        assert "槽位1舰名未识别，目标为'A'" in errors

    def test_unknown_slot_uses_candidate_then_rechecks_primary(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        primary = ShipSelector(name='A', ship_types=(ShipType.DD,))
        candidate = ShipSelector(name='B')
        rule = FleetSlotRule(primary=primary, candidates=(candidate,))
        selectors: list[FleetSlotRule | None] = [rule, None, None, None, None, None]
        assigned: list[ShipSelector | None] = [primary, None, None, None, None, None]
        current = [None, None, None, None, None, None]
        occupied = [True, False, False, False, False, False]
        verified: set[int] = set()
        unavailable: set[tuple[int, ShipSelector]] = set()
        locked: dict[int, ShipSelector] = {}
        deferred = {0}

        with (
            patch.object(
                page,
                '_try_select_option',
                side_effect=[
                    _ShipSelection('B', candidate),
                    _ShipSelection('A', primary),
                ],
            ) as select_option,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._align_member_set(
                current,
                occupied,
                assigned,
                selectors,
                verified,
                unavailable,
                locked,
                deferred_primary_slots=deferred,
            )

        assert select_option.call_args_list == [
            call(0, candidate),
            call(0, primary),
        ]
        assert current[0] == 'A'
        assert assigned[0] is not None
        assert assigned[0] == primary
        assert verified == {0}
        assert locked == {0: primary}
        assert unavailable == set()
        assert deferred == set()

    def test_unknown_slot_keeps_candidate_when_primary_recheck_fails(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        primary = ShipSelector(name='A', ship_types=(ShipType.DD,))
        candidate = ShipSelector(name='B', ship_types=(ShipType.DD,))
        rule = FleetSlotRule(primary=primary, candidates=(candidate,))
        selectors: list[FleetSlotRule | None] = [rule, None, None, None, None, None]
        assigned: list[ShipSelector | None] = [primary, None, None, None, None, None]
        current = [None, None, None, None, None, None]
        occupied = [True, False, False, False, False, False]
        verified: set[int] = set()
        unavailable: set[tuple[int, ShipSelector]] = set()
        locked: dict[int, ShipSelector] = {}

        with (
            patch.object(
                page,
                '_try_select_option',
                side_effect=[
                    _ShipSelection('B', candidate),
                    _ShipSelection(None, primary),
                ],
            ) as select_option,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._align_member_set(
                current,
                occupied,
                assigned,
                selectors,
                verified,
                unavailable,
                locked,
                deferred_primary_slots={0},
            )

        assert select_option.call_args_list == [
            call(0, candidate),
            call(0, primary),
        ]
        assert current[0] == 'B'
        assert assigned[0] is not None
        assert assigned[0] == candidate
        assert verified == {0}
        assert locked == {0: candidate}
        assert unavailable == {(0, primary)}

    def test_deferred_primary_skips_candidate_reserved_by_another_slot(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        primary_a = ShipSelector(name='A')
        reserved_b = ShipSelector(name='B')
        fallback_c = ShipSelector(name='C')
        rule_a = FleetSlotRule(
            primary=primary_a,
            candidates=(reserved_b, fallback_c),
        )
        rule_b = FleetSlotRule(primary=reserved_b)
        selectors: list[FleetSlotRule | None] = [
            rule_a,
            rule_b,
            None,
            None,
            None,
            None,
        ]
        assigned: list[ShipSelector | None] = [
            primary_a,
            reserved_b,
            None,
            None,
            None,
            None,
        ]
        current = [None, None, None, None, None, None]
        occupied = [True, False, False, False, False, False]

        with (
            patch.object(
                page,
                '_try_select_option',
                side_effect=[
                    _ShipSelection('C', fallback_c),
                    _ShipSelection('A', primary_a),
                ],
            ) as select_option,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._resolve_deferred_primaries(
                current,
                occupied,
                assigned,
                selectors,
                set(),
                set(),
                {},
                deferred_primary_slots={0},
            )

        assert select_option.call_args_list == [
            call(0, fallback_c),
            call(0, primary_a),
        ]
        assert current[0] == 'A'

    def test_deferred_primary_tries_candidates_in_yaml_order(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        primary = ShipSelector(name='A')
        candidate_b = ShipSelector(name='B')
        candidate_c = ShipSelector(name='C')
        rule = FleetSlotRule(
            primary=primary,
            candidates=(candidate_b, candidate_c),
        )
        selectors: list[FleetSlotRule | None] = [rule, None, None, None, None, None]
        assigned: list[ShipSelector | None] = [primary, None, None, None, None, None]
        current = [None, None, None, None, None, None]
        occupied = [True, False, False, False, False, False]
        unavailable: set[tuple[int, ShipSelector]] = set()

        with (
            patch.object(
                page,
                '_try_select_option',
                side_effect=[
                    _ShipSelection(None, candidate_b),
                    _ShipSelection('C', candidate_c),
                    _ShipSelection('A', primary),
                ],
            ) as select_option,
            patch('autowsgr.ui.battle.fleet_change._change.time.sleep'),
        ):
            page._resolve_deferred_primaries(
                current,
                occupied,
                assigned,
                selectors,
                set(),
                unavailable,
                {},
                deferred_primary_slots={0},
            )

        assert select_option.call_args_list == [
            call(0, candidate_b),
            call(0, candidate_c),
            call(0, primary),
        ]
        assert unavailable == {(0, candidate_b)}
        assert current[0] == 'A'
