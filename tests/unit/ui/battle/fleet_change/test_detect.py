"""候选舰名、OCR 纠错和编队快照。"""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import numpy as np

from autowsgr.combat.fleet import FleetSlotRule, ShipSelector
from autowsgr.constants import ship_name_identity
from autowsgr.emulator import AndroidController
from autowsgr.types import ShipDamageState, ShipType
from autowsgr.ui.battle.fleet_change._detect import FleetSnapshot
from autowsgr.ui.battle.preparation import BattlePreparationPage
from autowsgr.vision import OCRResult
from autowsgr.vision.ocr_rules import set_user_ship_name_aliases

from tests.unit.ui.battle._helpers import _make_ctx, _snapshot


class TestContextShipNameMatch:
    def test_split_ship_name_keeps_all_six_slots(self):
        """#141 原日志的中心横坐标和置信度，框宽按文字长度估算。"""
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult('无敌', 0.975, (111, 4, 147, 24)),
            OCRResult('前卫', 0.996, (260, 3, 296, 23)),
            OCRResult('胜利', 0.029, (408, 2, 444, 22)),
            OCRResult('彼得', 0.993, (512, 3, 548, 23)),
            OCRResult('', 0, (548, 4, 554, 24)),
            OCRResult('施持拉塞尔', 0.594, (550, 3, 640, 23)),
            OCRResult('克劳塞维茨', 0.949, (679, 3, 769, 23)),
            OCRResult('宁海', 0.975, (856, 3, 892, 23)),
        ]
        page = BattlePreparationPage(_make_ctx(MagicMock(), ocr))

        names = page.detect_fleet(np.zeros((720, 1280, 3), dtype=np.uint8))

        assert names == ['无敌', '前卫', '胜利', '彼得·施特拉塞尔', '克劳塞维茨', '宁海']
        ocr.recognize.assert_called_once()

    def test_split_name_retry_uses_both_parts_before_confidence(self):
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult('施持拉塞尔', 0.594, (44, 2, 134, 22)),
            OCRResult('彼得', 0.993, (2, 3, 38, 23)),
        ]
        page = BattlePreparationPage(_make_ctx(MagicMock(), ocr))

        names = page._recognize_fleet_names_at_slots(np.zeros((720, 1280, 3), np.uint8), [3])

        assert names == {3: '彼得·施特拉塞尔'}
        ocr.recognize.assert_called_once()

    def test_split_name_never_joins_across_slot_boundary(self):
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult('彼得', 0.99, (180, 3, 216, 23)),
            OCRResult('施持拉塞尔', 0.8, (224, 3, 314, 23)),
        ]
        page = BattlePreparationPage(_make_ctx(MagicMock(), ocr))

        assert page.detect_fleet(np.zeros((720, 1280, 3), np.uint8)) == [None] * 6

    def test_unique_nearest_target_matches(self):
        expected = ['Z1', 'Z16', 'Z17', 'Z21', '克劳塞维茨', '契卡洛夫']
        assert BattlePreparationPage._match_context_ship_name('71', expected) == 'Z1'

    def test_equal_distance_targets_are_rejected(self):
        assert BattlePreparationPage._match_context_ship_name('71', ['K1', 'Z1']) is None

    def test_target_context_keeps_yaml_slot_positions(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult(text='可怖', confidence=0.8, bbox=(127, 3, 167, 23)),
            OCRResult(text='鳟盹', confidence=0.8, bbox=(273, 3, 313, 23)),
            OCRResult(text='霄风', confidence=0.8, bbox=(420, 3, 460, 23)),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))
        expected = [None, None, None, '晓', '可畏', '胡德']
        pool_matches = {
            '可怖': '可怖',
            '鳞鲀': '胡德',
            '霄风': '雪风',
        }

        with patch(
            'autowsgr.ui.battle.fleet_change._detect._fuzzy_match',
            side_effect=lambda text, *_args: pool_matches[text],
        ):
            detected = page.detect_fleet(
                np.zeros((720, 1280, 3), dtype=np.uint8),
                expected_names=expected,
            )

        assert detected == ['可怖', '胡德', '雪风', None, None, None]

    def test_clear_pool_match_is_not_overwritten_by_context_target(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        expected = ['峰风', 'Z16', 'Z17', 'Z21', '克劳塞维茨', '契卡洛夫']
        texts = ['蜂风', *expected[1:]]
        centers = [147, 293, 440, 587, 733, 880]
        ocr.recognize.return_value = [
            OCRResult(text=text, confidence=0.8, bbox=(x - 20, 2, x + 20, 24))
            for text, x in zip(texts, centers, strict=True)
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        detected = page.detect_fleet(
            np.zeros((720, 1280, 3), dtype=np.uint8),
            expected_names=expected,
        )

        assert detected[0:5] == ['峰风', 'Z16', 'Z17', 'Z21', '克劳塞维茨']
        assert detected[5] is not None
        assert detected[5] != expected[5]

    def test_swapped_close_names_keep_clear_pool_matches(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        centers = [147, 293]
        ocr.recognize.return_value = [
            OCRResult(text=text, confidence=0.95, bbox=(x - 20, 2, x + 20, 24))
            for text, x in zip(['峰风', '雪风'], centers, strict=True)
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        detected = page.detect_fleet(
            np.zeros((720, 1280, 3), dtype=np.uint8),
            expected_names=['雪风', '峰风', None, None, None, None],
        )

        assert detected[:2] == ['峰风', '雪风']

    def test_unrelated_ocr_does_not_force_slot_target(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult(text='71', confidence=0.14, bbox=(117, 3, 139, 21)),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        detected = page.detect_fleet(
            np.zeros((720, 1280, 3), dtype=np.uint8),
            expected_names=['U-47·狼群', 'U-81', 'U-1206'],
        )

        assert detected == [None] * 6

    def test_global_target_pool_only_rescues_unmatched_text(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult(text='雪凤', confidence=0.8, bbox=(127, 3, 167, 23)),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        with patch(
            'autowsgr.ui.battle.fleet_change._detect._fuzzy_match',
            side_effect=[None, '雪风'],
        ):
            detected = page.detect_fleet(
                np.zeros((720, 1280, 3), dtype=np.uint8),
                expected_pool=['雪风'],
            )

        assert detected == ['雪风', None, None, None, None, None]

    def test_global_target_pool_does_not_override_pool_match(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult(text='岛风', confidence=0.8, bbox=(127, 3, 167, 23)),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        with patch(
            'autowsgr.ui.battle.fleet_change._detect._fuzzy_match',
            return_value='岛风',
        ):
            detected = page.detect_fleet(
                np.zeros((720, 1280, 3), dtype=np.uint8),
                expected_pool=['雪风'],
            )

        assert detected == ['岛风', None, None, None, None, None]

    def test_single_slot_name_recognition_only_crops_requested_slot(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult(text='雪风', confidence=0.99),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)

        with patch(
            'autowsgr.ui.battle.fleet_change._detect._fuzzy_match',
            return_value='雪风',
        ):
            names = page._recognize_fleet_names_at_slots(screen, [1])

        assert names == {1: '雪风'}
        ocr.recognize.assert_called_once()
        cropped = ocr.recognize.call_args.args[0]
        assert cropped.shape[:2] == (27, 146)

    def test_single_slot_name_stores_postprocessed_result(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult(text='OCR原文', confidence=0.99),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)

        with (
            patch(
                'autowsgr.ui.battle.fleet_change._detect.apply_ship_patches',
                return_value='岛风',
            ) as apply_patches,
            patch(
                'autowsgr.ui.battle.fleet_change._detect._fuzzy_match',
                return_value='岛风',
            ),
        ):
            names = page._recognize_fleet_names_at_slots(screen, [0])

        assert names == {0: '岛风'}
        apply_patches.assert_called_once_with('OCR原文')

    def test_snapshot_uses_same_screen_for_names_and_occupancy(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctrl.screenshot.return_value = screen
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))
        names = ['岛风', None, None, None, None, None]
        damage = {
            0: ShipDamageState.NORMAL,
            **dict.fromkeys(range(1, 6), ShipDamageState.NO_SHIP),
        }

        with (
            patch.object(page, 'detect_fleet', return_value=names) as detect,
            patch(
                'autowsgr.ui.battle.fleet_change._detect.DetectionMixin.detect_ship_damage',
                return_value=damage,
            ) as detect_damage,
        ):
            snapshot = page.detect_fleet_snapshot(expected_pool=['岛风'])

        assert snapshot == _snapshot(names)
        assert detect.call_args.args[0] is screen
        assert detect.call_args.kwargs == {
            'expected_names': None,
            'expected_pool': ['岛风'],
        }
        assert detect_damage.call_args.args[0] is screen

    def test_snapshot_converts_detail_mappings_to_slot_value_lists(self):
        ctrl = MagicMock(spec=AndroidController)
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctrl.screenshot.return_value = screen
        page = BattlePreparationPage(_make_ctx(ctrl))

        with (
            patch.object(page, 'detect_fleet', return_value=['岛风', None, None, None, None, None]),
            patch(
                'autowsgr.ui.battle.fleet_change._detect.DetectionMixin.detect_ship_damage',
                return_value={
                    0: ShipDamageState.NORMAL,
                    **dict.fromkeys(range(1, 6), ShipDamageState.NO_SHIP),
                },
            ),
            patch.object(
                page,
                '_recognize_fleet_names_at_slots',
            ) as recognize_names,
            patch.object(
                page,
                '_recognize_fleet_ship_types',
                return_value={0: ShipType.DD, **dict.fromkeys(range(1, 6))},
            ) as recognize_types,
            patch.object(
                page,
                '_recognize_fleet_levels',
                return_value={0: 110, **dict.fromkeys(range(1, 6))},
            ) as recognize_levels,
        ):
            snapshot = page.detect_fleet_snapshot(recognize_ship_details=True)

        assert snapshot.ship_types == [ShipType.DD, None, None, None, None, None]
        assert snapshot.ship_levels == [110, None, None, None, None, None]
        recognize_names.assert_not_called()
        recognize_types.assert_called_once_with(screen, [0])
        recognize_levels.assert_called_once_with(screen, [0])

    def test_snapshot_level2_recognizes_only_unknown_name_slots(self):
        ctrl = MagicMock(spec=AndroidController)
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctrl.screenshot.return_value = screen
        page = BattlePreparationPage(_make_ctx(ctrl))
        names = ['岛风', None, None, None, None, None]
        damage = {
            0: ShipDamageState.NORMAL,
            1: ShipDamageState.NORMAL,
            **dict.fromkeys(range(2, 6), ShipDamageState.NO_SHIP),
        }

        with (
            patch.object(page, 'detect_fleet', return_value=names),
            patch(
                'autowsgr.ui.battle.fleet_change._detect.DetectionMixin.detect_ship_damage',
                return_value=damage,
            ),
            patch.object(
                page,
                '_recognize_fleet_names_at_slots',
                return_value={1: '雪风'},
            ) as recognize_names,
            patch.object(
                page,
                '_recognize_fleet_ship_types',
                return_value={0: ShipType.DD, 1: ShipType.DD},
            ) as recognize_types,
            patch.object(
                page,
                '_recognize_fleet_levels',
                return_value={0: 110, 1: 80},
            ) as recognize_levels,
        ):
            snapshot = page.detect_fleet_snapshot(
                expected_pool=['岛风', '雪风'],
                recognize_ship_details=True,
            )

        assert snapshot.names == ['岛风', '雪风', None, None, None, None]
        recognize_names.assert_called_once_with(
            screen,
            [1],
            expected_pool=['岛风', '雪风'],
        )
        recognize_types.assert_called_once_with(screen, [0, 1])
        recognize_levels.assert_called_once_with(screen, [0, 1])

    def test_recognized_name_keeps_slot_occupied_when_probe_misses(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ctrl.screenshot.return_value = np.zeros((720, 1280, 3), dtype=np.uint8)
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        with (
            patch.object(
                page,
                'detect_fleet',
                return_value=['岛风', None, None, None, None, None],
            ),
            patch(
                'autowsgr.ui.battle.fleet_change._detect.DetectionMixin.detect_ship_damage',
                return_value=dict.fromkeys(range(6), ShipDamageState.NO_SHIP),
            ),
        ):
            snapshot = page.detect_fleet_snapshot()

        assert snapshot.occupied == [True, False, False, False, False, False]

    def test_initial_snapshot_uses_four_independent_screens(self):
        ctrl = MagicMock(spec=AndroidController)
        screens = [np.full((720, 1280, 3), value, dtype=np.uint8) for value in range(4)]
        ctrl.screenshot.side_effect = screens
        page = BattlePreparationPage(_make_ctx(ctrl))
        rule = FleetSlotRule(
            primary=ShipSelector(
                name='岛风',
                ship_types=(ShipType.DD,),
                min_level=100,
            ),
        )
        selectors = [rule, None, None, None, None, None]

        with (
            patch.object(page, 'detect_fleet', return_value=[None] * 6) as detect_names,
            patch(
                'autowsgr.ui.battle.fleet_change._detect.DetectionMixin.detect_ship_damage',
                return_value={
                    0: ShipDamageState.NORMAL,
                    **dict.fromkeys(range(1, 6), ShipDamageState.NO_SHIP),
                },
            ),
            patch.object(
                page,
                '_recognize_fleet_names_at_slots',
                return_value={0: None},
            ) as recognize_names,
            patch.object(
                page,
                '_recognize_fleet_ship_types',
                return_value={0: None},
            ) as recognize_types,
            patch.object(
                page,
                '_recognize_fleet_levels',
                return_value={0: None},
            ) as recognize_levels,
        ):
            snapshot = page._detect_initial_snapshot(['岛风'], selectors)

        assert snapshot.names == [None] * 6
        assert ctrl.screenshot.call_count == 4
        detect_names.assert_called_once_with(
            screens[0],
            expected_names=None,
            expected_pool=['岛风'],
        )
        assert [item.args[0] for item in recognize_names.call_args_list] == screens[1:]
        assert [item.args[0] for item in recognize_types.call_args_list] == screens[1:3]
        assert [item.args[0] for item in recognize_levels.call_args_list] == screens[1:3]

    def test_initial_snapshot_runs_level3_once_before_level4(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        incomplete = FleetSnapshot(
            names=[None] * 6,
            occupied=[True, False, False, False, False, False],
            ship_types=[None] * 6,
            ship_levels=[None] * 6,
        )
        rule = FleetSlotRule(
            primary=ShipSelector(
                name='岛风',
                ship_types=(ShipType.DD,),
                min_level=100,
            ),
        )
        selectors = [rule, None, None, None, None, None]
        identity = ship_name_identity('岛风')
        assert identity is not None

        with (
            patch.object(page, 'detect_fleet_snapshot', return_value=incomplete),
            patch.object(
                page,
                'fill_missing_fleet_snapshot',
                return_value=incomplete,
            ) as fill_missing,
        ):
            snapshot = page._detect_initial_snapshot(['岛风'], selectors)

        assert snapshot is incomplete
        assert fill_missing.call_args_list == [
            call(incomplete, expected_pool=['岛风']),
            call(incomplete, expected_pool=['岛风']),
            call(
                incomplete,
                expected_pool=['岛风'],
                detail_requirements={identity: (True, True)},
            ),
        ]

    def test_initial_snapshot_retries_level_that_fails_strict_yaml(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        initial = FleetSnapshot(
            names=['U-96', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
        )
        wrong_level = FleetSnapshot(
            names=list(initial.names),
            occupied=list(initial.occupied),
            ship_types=[ShipType.SS, None, None, None, None, None],
            ship_levels=[11, None, None, None, None, None],
        )
        corrected = FleetSnapshot(
            names=list(initial.names),
            occupied=list(initial.occupied),
            ship_types=[ShipType.SS, None, None, None, None, None],
            ship_levels=[110, None, None, None, None, None],
        )
        rule = FleetSlotRule(
            candidates=(
                ShipSelector(
                    name='U-96',
                    ship_types=(ShipType.SS,),
                    min_level=100,
                ),
            ),
        )

        with (
            patch.object(page, 'detect_fleet_snapshot', return_value=initial),
            patch.object(
                page,
                'fill_missing_fleet_snapshot',
                side_effect=[wrong_level, corrected, corrected],
            ) as fill_missing,
        ):
            snapshot = page._detect_initial_snapshot(
                ['U-96'],
                [rule, None, None, None, None, None],
            )

        assert snapshot.ship_levels is not None
        assert snapshot.ship_levels[0] == 110
        assert fill_missing.call_count == 3
        assert fill_missing.call_args_list[1].args[0].ship_levels[0] is None
        assert fill_missing.call_args_list[2].args[0].ship_levels[0] == 110

    def test_invalid_strict_ship_type_is_retried(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        snapshot = FleetSnapshot(
            names=['U-96', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.DD, None, None, None, None, None],
            ship_levels=[110, None, None, None, None, None],
        )
        rule = FleetSlotRule(
            candidates=(
                ShipSelector(
                    name='U-96',
                    ship_types=(ShipType.SS,),
                    min_level=100,
                ),
            ),
        )

        retry_snapshot = page._retry_invalid_strict_details(
            snapshot,
            [rule, None, None, None, None, None],
            level='LEVEL2',
        )

        assert retry_snapshot.ship_types is not None
        assert retry_snapshot.ship_types[0] is None
        assert retry_snapshot.ship_levels is not None
        assert retry_snapshot.ship_levels[0] == 110

    def test_relaxed_details_are_not_retried_when_name_matches(self):
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController)))
        snapshot = FleetSnapshot(
            names=['U-96', None, None, None, None, None],
            occupied=[True, False, False, False, False, False],
            ship_types=[ShipType.DD, None, None, None, None, None],
            ship_levels=[11, None, None, None, None, None],
        )
        rule = FleetSlotRule(
            candidates=(
                ShipSelector(
                    name='U-96',
                    ship_types=(ShipType.SS,),
                    min_level=100,
                    relaxed_constraints=True,
                ),
            ),
        )

        retry_snapshot = page._retry_invalid_strict_details(
            snapshot,
            [rule, None, None, None, None, None],
            level='LEVEL2',
        )

        assert retry_snapshot is snapshot
        assert retry_snapshot.ship_types is not None
        assert retry_snapshot.ship_types[0] is ShipType.DD
        assert retry_snapshot.ship_levels is not None
        assert retry_snapshot.ship_levels[0] == 11

    def test_fill_missing_snapshot_only_recognizes_none_fields(self):
        ctrl = MagicMock(spec=AndroidController)
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctrl.screenshot.return_value = screen
        page = BattlePreparationPage(_make_ctx(ctrl))
        snapshot = FleetSnapshot(
            names=['岛风', None, '雪风', None, None, None],
            occupied=[True, True, True, False, False, False],
            ship_types=[ShipType.DD, ShipType.CL, None, None, None, None],
            ship_levels=[110, None, 80, None, None, None],
        )

        with (
            patch.object(
                page,
                '_recognize_fleet_names_at_slots',
                return_value={1: '密苏里'},
            ) as recognize_names,
            patch.object(
                page,
                '_recognize_fleet_ship_types',
                return_value={2: ShipType.CV},
            ) as recognize_types,
            patch.object(
                page,
                '_recognize_fleet_levels',
                return_value={1: 50},
            ) as recognize_levels,
        ):
            filled = page.fill_missing_fleet_snapshot(
                snapshot,
                expected_pool=['岛风', '密苏里', '雪风'],
            )

        assert filled.names == ['岛风', '密苏里', '雪风', None, None, None]
        assert filled.ship_types == [
            ShipType.DD,
            ShipType.CL,
            ShipType.CV,
            None,
            None,
            None,
        ]
        assert filled.ship_levels == [110, 50, 80, None, None, None]
        recognize_names.assert_called_once_with(
            screen,
            [1],
            expected_pool=['岛风', '密苏里', '雪风'],
        )
        recognize_types.assert_called_once_with(screen, [2])
        recognize_levels.assert_called_once_with(screen, [1])

    def test_level4_new_primary_name_reads_required_details_from_same_screen(self):
        ctrl = MagicMock(spec=AndroidController)
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctrl.screenshot.return_value = screen
        page = BattlePreparationPage(_make_ctx(ctrl))
        snapshot = FleetSnapshot(
            names=[None] * 6,
            occupied=[True, False, False, False, False, False],
            ship_types=[None] * 6,
            ship_levels=[None] * 6,
        )
        identity = ship_name_identity('岛风')
        assert identity is not None

        with (
            patch.object(
                page,
                '_recognize_fleet_names_at_slots',
                return_value={0: '岛风'},
            ),
            patch.object(
                page,
                '_recognize_fleet_ship_types',
                return_value={0: ShipType.DD},
            ) as recognize_types,
            patch.object(
                page,
                '_recognize_fleet_levels',
                return_value={0: 110},
            ) as recognize_levels,
        ):
            filled = page.fill_missing_fleet_snapshot(
                snapshot,
                expected_pool=['岛风'],
                detail_requirements={identity: (True, True)},
            )

        assert filled.names[0] == '岛风'
        assert filled.ship_types is not None
        assert filled.ship_types[0] is ShipType.DD
        assert filled.ship_levels is not None
        assert filled.ship_levels[0] == 110
        recognize_types.assert_called_once_with(screen, [0])
        recognize_levels.assert_called_once_with(screen, [0])

    def test_level4_new_candidate_name_skips_details_when_primary_exists(self):
        ctrl = MagicMock(spec=AndroidController)
        ctrl.screenshot.return_value = np.zeros((720, 1280, 3), dtype=np.uint8)
        page = BattlePreparationPage(_make_ctx(ctrl))
        snapshot = FleetSnapshot(
            names=[None] * 6,
            occupied=[True, False, False, False, False, False],
            ship_types=[None] * 6,
            ship_levels=[None] * 6,
        )
        rule = FleetSlotRule(
            primary=ShipSelector(
                name='岛风',
                ship_types=(ShipType.DD,),
                min_level=100,
            ),
            candidates=(
                ShipSelector(
                    name='雪风',
                    ship_types=(ShipType.DD,),
                    min_level=100,
                ),
            ),
        )

        with (
            patch.object(
                page,
                '_recognize_fleet_names_at_slots',
                return_value={0: '雪风'},
            ),
            patch.object(page, '_recognize_fleet_ship_types') as recognize_types,
            patch.object(page, '_recognize_fleet_levels') as recognize_levels,
        ):
            filled = page.fill_missing_fleet_snapshot(
                snapshot,
                expected_pool=['岛风', '雪风'],
                detail_requirements=page._level4_detail_requirements([rule]),
            )

        assert filled.names[0] == '雪风'
        assert filled.ship_types is not None
        assert filled.ship_types[0] is None
        assert filled.ship_levels is not None
        assert filled.ship_levels[0] is None
        recognize_types.assert_not_called()
        recognize_levels.assert_not_called()

    def test_level4_pure_candidate_reads_its_required_details(self):
        ctrl = MagicMock(spec=AndroidController)
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctrl.screenshot.return_value = screen
        page = BattlePreparationPage(_make_ctx(ctrl))
        snapshot = FleetSnapshot(
            names=[None] * 6,
            occupied=[True, False, False, False, False, False],
            ship_types=[None] * 6,
            ship_levels=[None] * 6,
        )
        rule = FleetSlotRule(
            candidates=(
                ShipSelector(
                    name='雪风',
                    ship_types=(ShipType.DD,),
                    min_level=100,
                ),
            ),
        )

        with (
            patch.object(
                page,
                '_recognize_fleet_names_at_slots',
                return_value={0: '雪风'},
            ),
            patch.object(
                page,
                '_recognize_fleet_ship_types',
                return_value={0: ShipType.DD},
            ) as recognize_types,
            patch.object(
                page,
                '_recognize_fleet_levels',
                return_value={0: 110},
            ) as recognize_levels,
        ):
            filled = page.fill_missing_fleet_snapshot(
                snapshot,
                expected_pool=['雪风'],
                detail_requirements=page._level4_detail_requirements([rule]),
            )

        assert filled.names[0] == '雪风'
        assert filled.ship_types is not None
        assert filled.ship_types[0] is ShipType.DD
        assert filled.ship_levels is not None
        assert filled.ship_levels[0] == 110
        recognize_types.assert_called_once_with(screen, [0])
        recognize_levels.assert_called_once_with(screen, [0])

    def test_recognize_fleet_ship_types_on_preparation_screen(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [OCRResult(text='轻巡(J国)', confidence=0.99)]
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        with patch(
            'autowsgr.ui.battle.fleet_change._detect.DetectionMixin.detect_ship_damage',
            return_value=dict.fromkeys(range(6), ShipDamageState.NORMAL),
        ):
            ship_types = page._recognize_fleet_ship_types(screen)

        assert ship_types[0] is ShipType.CL
        assert ocr.recognize.call_count == 6

    def test_recognize_fleet_ship_types_only_scans_requested_slots(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [OCRResult(text='轻巡', confidence=0.99)]
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))

        with patch.object(page, 'detect_ship_damage') as detect_damage:
            ship_types = page._recognize_fleet_ship_types(screen, [3])

        assert ship_types == {3: ShipType.CL}
        detect_damage.assert_not_called()
        ocr.recognize.assert_called_once()

    def test_best_ship_type_rejects_conflicting_results(self):
        assert (
            BattlePreparationPage._best_ship_type_from_results(
                [OCRResult(text='航母', confidence=0.99)],
            )
            is ShipType.CV
        )
        assert (
            BattlePreparationPage._best_ship_type_from_results(
                [
                    OCRResult(text='航母', confidence=0.99),
                    OCRResult(text='轻母', confidence=0.99),
                ],
            )
            is None
        )
        assert BattlePreparationPage._best_ship_type_from_results([]) is None

    def test_user_ship_name_alias_is_used_for_final_fleet_detection(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize.return_value = [
            OCRResult(text='契卡洛夫', confidence=0.99, bbox=(127, 2, 167, 24)),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))
        set_user_ship_name_aliases({'契卡洛夫': '85工程'})

        try:
            with patch(
                'autowsgr.ui.battle.fleet_change._detect._log.debug',
            ) as log_debug:
                detected = page.detect_fleet(
                    np.zeros((720, 1280, 3), dtype=np.uint8),
                    expected_names=['契卡洛夫'],
                )
        finally:
            set_user_ship_name_aliases({})

        assert detected == ['85工程', None, None, None, None, None]
        log_debug.assert_any_call(
            '[准备页] 舰名OCR原始及后处理: {}',
            [
                {
                    'physical_slot': 1,
                    'raw': '契卡洛夫',
                    'patched': '契卡洛夫',
                    'matched': '85工程',
                    'confidence': 0.99,
                    'bbox': (127, 2, 167, 24),
                }
            ],
        )
        log_debug.assert_any_call(
            '[准备页] 舰名OCR后处理编队: {}',
            ['85工程', None, None, None, None, None],
        )
