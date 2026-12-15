"""决战换船的兼容流程与开关。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from autowsgr.combat.fleet import exact_fleet_rules
from autowsgr.emulator import AndroidController
from autowsgr.infra import DecisiveConfig
from autowsgr.ui.battle.preparation import BattlePreparationPage
from autowsgr.ui.decisive.legacy_fleet_change import change_fleet_legacy
from autowsgr.ui.decisive.preparation import DecisiveBattlePreparationPage

from tests.unit.ui.battle._helpers import _make_ctx


class TestDecisiveFleetChangeFeatureGate:
    def test_original_flow_uses_pool_ocr_without_target_context(self):
        page = MagicMock()
        page.detect_fleet.return_value = ['A', None, None, None, None, None]
        page._validate_with_selector.return_value = True

        assert change_fleet_legacy(page, None, ['A'])

        page.detect_fleet.assert_called_once_with()

    def test_original_flow_changes_ship_and_verifies_result(self):
        page = MagicMock()
        empty_fleet = [None] * 6
        target_fleet = ['A', None, None, None, None, None]
        page.get_selected_fleet.return_value = 3
        page.detect_fleet.side_effect = [empty_fleet, target_fleet, target_fleet]
        page._validate_with_selector.side_effect = [False, True]
        page._match_existing_members.return_value = ([False] * 6, set())
        page._change_single_ship.return_value = 'A'

        with patch('autowsgr.ui.decisive.legacy_fleet_change.time.sleep'):
            assert change_fleet_legacy(page, 2, [' A '])

        page.select_fleet.assert_called_once_with(2)
        page._change_single_ship.assert_called_once_with(
            0,
            'A',
            selector=None,
            slot_occupied=False,
        )
        page._reorder.assert_called_once_with(target_fleet, target_fleet)

    def test_original_flow_changes_first_fleet_before_removing_extra_ship(self):
        page = MagicMock()
        fleet_a_b = ['A', 'B', None, None, None, None]
        fleet_c = ['C', None, None, None, None, None]
        page.get_selected_fleet.return_value = 1
        page.detect_fleet.side_effect = [fleet_a_b, fleet_c, fleet_c]
        page._validate_with_selector.side_effect = [False, True]
        page._match_existing_members.return_value = ([False] * 6, set())
        page._change_single_ship.side_effect = ['C', None]

        with patch('autowsgr.ui.decisive.legacy_fleet_change.time.sleep'):
            assert change_fleet_legacy(page, 1, ['C'])

        actions = [
            (item.args[0], item.args[1], item.kwargs['slot_occupied'])
            for item in page._change_single_ship.call_args_list
        ]
        assert actions == [(0, 'C', True), (1, None, True)]

    def test_original_flow_rejects_empty_first_fleet(self):
        page = MagicMock()

        with pytest.raises(ValueError, match='1 队槽位 0 不能为空'):
            change_fleet_legacy(page, 1, [])

        page.detect_fleet.assert_not_called()
        page.select_fleet.assert_not_called()

    def test_decisive_uses_original_flow_by_default(self):
        page = DecisiveBattlePreparationPage(
            _make_ctx(MagicMock(spec=AndroidController), ocr=MagicMock()),
            DecisiveConfig(),
        )

        with patch(
            'autowsgr.ui.decisive.preparation.change_fleet_legacy',
            return_value=True,
        ) as legacy_change:
            assert page.change_fleet(None, ['A'])

        legacy_change.assert_called_once_with(page, None, ['A'])

    def test_decisive_uses_new_flow_when_enabled(self):
        page = DecisiveBattlePreparationPage(
            _make_ctx(MagicMock(spec=AndroidController), ocr=MagicMock()),
            DecisiveConfig(use_new_fleet_change_algorithm=True),
        )

        with patch.object(
            BattlePreparationPage,
            'change_fleet',
            return_value=True,
        ) as new_change:
            assert page.change_fleet(None, ['A'])

        new_change.assert_called_once_with(None, exact_fleet_rules(['A']))
