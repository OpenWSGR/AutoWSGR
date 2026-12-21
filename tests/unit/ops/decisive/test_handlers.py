"""决战状态同步和战备弹窗重试。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.combat.history import CombatResult
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.image_resources import Templates
from autowsgr.ops.decisive.controller import DecisiveResult
from autowsgr.types import ConditionFlag, DecisivePhase, FleetSelection, ShipDamageState
from autowsgr.ui.decisive.overlay import CLICK_FLEET_CLOSE
from autowsgr.vision import OCRResult


if TYPE_CHECKING:
    from autowsgr.ops.decisive.controller import DecisiveController


def test_damage_sync_skips_empty_names_and_missing_slots(decisive: DecisiveController) -> None:
    decisive.state.fleet = ['', 'A', '', 'C', 'D']
    decisive.state.ship_stats = [
        ShipDamageState.MODERATE,
        ShipDamageState.NORMAL,
        ShipDamageState.NO_SHIP,
        ShipDamageState.SEVERE,
        ShipDamageState.NORMAL,
    ]
    with patch.object(decisive._ctx, 'update_ship_damage') as update:
        decisive._sync_ship_states()
    assert update.call_args_list == [
        call('A', ShipDamageState.MODERATE),
        call('D', ShipDamageState.SEVERE),
    ]


def test_zero_ocr_attempts_rejected_before_reading_page(decisive: DecisiveController) -> None:
    with (
        patch.object(decisive, '_map') as ui,
        pytest.raises(ValueError, match='尝试次数必须为正数'),
    ):
        decisive._recognize_fleet_options_with_retry(10, attempts=0)
    ui.wait_for_fleet_page.assert_not_called()


@pytest.mark.parametrize('empty_reads', [0, 1, 3])
def test_retry_keeps_latest_score_and_frame(decisive: DecisiveController, empty_reads: int) -> None:
    frames = [np.full((2, 2, 3), value, dtype=np.uint8) for value in range(3)]
    options = {'A': FleetSelection('A', 3, (0.25, 0.5))}
    calls = min(empty_reads + 1, 3)
    with patch.object(decisive, '_map', new_callable=MagicMock) as ui:
        ui.wait_for_fleet_page.side_effect = [(DecisivePhase.CHOOSE_FLEET, f) for f in frames]
        ui.recognize_fleet_options.side_effect = [(0, {})] * empty_reads + [(5, options)]
        result = decisive._recognize_fleet_options_with_retry(10)
    assert result is not None
    screen, score, selections = result
    assert screen is frames[calls - 1]
    assert (score, selections) == ((0, {}) if empty_reads == 3 else (5, options))
    assert ui.recognize_fleet_options.call_args_list == [
        call(frames[i], fallback_score=10 if i == 0 else 0) for i in range(calls)
    ]


def test_empty_costs_and_one_missing_frame_retry_on_the_fleet_page(
    decisive: DecisiveController, decisive_ctx: MagicMock
) -> None:
    # 复现 #417 的分数和费用读数。用仓库模板构造战备页，过场帧不含任何可用控件。
    blank = np.full((720, 1280, 3), 40, dtype=np.uint8)
    fleet = blank.copy()
    button = Templates.Decisive.FLEET_ACQUISITION.image
    height, width = button.shape[:2]
    fleet[630 : 630 + height, 395 : 395 + width] = button
    decisive.state.stage = 2
    decisive.state.node = 'A'
    decisive.state.phase = DecisivePhase.CHOOSE_FLEET
    decisive_ctx.ocr.recognize_number.side_effect = [5, None]
    decisive_ctx.ocr.recognize.side_effect = [[], [OCRResult('x5', 1.0, (180, 0, 240, 30))]]
    decisive_ctx.ocr.recognize_ship_name.return_value = 'U-96'
    decisive_ctx.ctrl.capture_frame.side_effect = [
        CapturedFrame(image, i, i * 0.3)
        for i, image in enumerate([fleet, fleet, blank, fleet, fleet])
    ]
    decisive_ctx.ctrl.screenshot.side_effect = lambda: decisive_ctx.ctrl.capture_frame().image
    with patch.object(decisive_ctx.stop_event, 'wait', return_value=False):
        result = decisive._recognize_fleet_options_with_retry(10)

    assert result is not None
    screen, score, selections = result
    assert screen is fleet
    assert score == 5
    assert selections == {'U-96': FleetSelection('U-96', 5, (0.25, 0.5))}
    assert decisive_ctx.ocr.recognize.call_count == 2
    decisive_ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize('following', [DecisivePhase.PREPARE_COMBAT, DecisivePhase.ADVANCE_CHOICE])
@pytest.mark.parametrize('when', ['retry', 'refresh', 'fallback'])
def test_confirmed_exit_skips_further_fleet_actions(
    decisive: DecisiveController, following: DecisivePhase, when: str
) -> None:
    decisive.state.phase = DecisivePhase.CHOOSE_FLEET
    decisive.state.stage = 2
    decisive._inventory_refresh_required = False
    decisive._fallback_leaves = 1
    screen = np.zeros((2, 2, 3), np.uint8)
    options = {'其他舰船': FleetSelection('其他舰船', 1, (0.25, 0.5))} if when == 'refresh' else {}
    reads = 3 if when == 'fallback' else 1
    with patch.object(decisive, '_map') as ui:
        ui.wait_for_fleet_page.side_effect = [
            *[(DecisivePhase.CHOOSE_FLEET, screen)] * reads,
            (following, screen),
        ]
        ui.recognize_fleet_options.return_value = (5, options)
        ui.close_fleet_overlay.return_value = False
        decisive._handle_choose_fleet()

    assert decisive.state.phase is following
    assert decisive.state.score == 5
    assert decisive._inventory_refresh_required
    assert decisive._fallback_leaves == 0
    assert ui.recognize_fleet_options.call_count == reads
    assert ui.refresh_fleet.call_count == int(when == 'refresh')
    assert ui.close_fleet_overlay.call_count == int(when == 'fallback')
    ui.buy_fleet_option.assert_not_called()
    ui.leave_to_overview.assert_not_called()


def test_repeated_gaps_after_empty_ocr_do_not_exhaust_node_retries(
    decisive: DecisiveController, decisive_ctx: MagicMock
) -> None:
    decisive.state.phase = DecisivePhase.CHOOSE_FLEET
    decisive.state.node_completed = True
    fleet = np.ones((2, 2, 3), np.uint8)
    unknown = np.zeros_like(fleet)
    after_close = np.full_like(fleet, 2)
    images = [fleet, fleet, unknown] * 3 + [fleet, fleet, after_close, after_close]
    decisive_ctx.ctrl.capture_frame.side_effect = [
        CapturedFrame(image, i, i * 0.3) for i, image in enumerate(images)
    ]
    phases = [None, DecisivePhase.CHOOSE_FLEET, DecisivePhase.PREPARE_COMBAT]
    with (
        patch.object(decisive_ctx.stop_event, 'wait', return_value=False),
        patch.object(decisive._map, '_phase_on_screen', side_effect=lambda s: phases[s[0, 0, 0]]),
        patch.object(decisive._map, 'recognize_fleet_options', return_value=(5, {})) as recognize,
        patch.object(decisive, '_prepare_map_tracking', return_value=True),
    ):
        assert decisive._advance_node() is DecisiveResult.NODE_COMPLETE

    assert recognize.call_count == 3
    assert decisive.state.score == 5
    assert decisive.state.at_node_boundary
    decisive_ctx.ctrl.click.assert_called_once_with(*CLICK_FLEET_CLOSE)


@pytest.mark.parametrize(
    ('flag', 'stop', 'expected'),
    [
        (ConditionFlag.SL, False, DecisivePhase.FINISHED),
        (ConditionFlag.DOCK_FULL, False, DecisivePhase.DOCK_FULL),
        (ConditionFlag.OPERATION_SUCCESS, True, DecisivePhase.FINISHED),
    ],
)
def test_incomplete_combat_does_not_overwrite_damage(
    decisive: DecisiveController,
    flag: ConditionFlag,
    stop: bool,
    expected: DecisivePhase,
) -> None:
    decisive.state.stage = 1
    decisive.state.fleet = ['', '甲', '', '', '', '', '']
    decisive.state.ship_stats = [ShipDamageState.MODERATE] * 6
    if stop:
        decisive._ctx.stop_event.set()
    result = CombatResult(flag=flag, ship_stats=[ShipDamageState.NORMAL] * 6)
    with (
        patch.object(decisive, '_run_combat', return_value=result),
        patch.object(decisive, '_sync_ship_states') as sync,
    ):
        decisive._handle_combat()
    assert decisive.state.phase is expected
    assert decisive.state.ship_stats == [ShipDamageState.MODERATE] * 6
    sync.assert_not_called()


def test_unknown_post_combat_page_never_falls_back_to_formation(
    decisive: DecisiveController, decisive_ctx: MagicMock
) -> None:
    decisive.state.phase = DecisivePhase.NODE_RESULT
    session = MagicMock()
    decisive_ctx.ctrl.capture_frame.return_value = CapturedFrame(
        np.zeros((2, 2, 3), np.uint8), 1, 0
    )
    with (
        patch('autowsgr.ops.decisive.handlers.time') as clock,
        patch.object(decisive, '_map') as ui,
        patch.object(decisive, '_ensure_tracking', return_value=session),
        patch.object(decisive, '_complete_battle_encounter'),
        patch.object(decisive, '_pause_before_retry', return_value=False),
        patch.object(decisive, '_log_failure_screen'),
    ):
        clock.monotonic.side_effect = [0.0, 0.0, 16.0]
        ui.is_stage_clear.return_value = False
        ui.detect_decisive_phase.return_value = None
        assert decisive._advance_node() is DecisiveResult.RETRY

    assert decisive.state.phase is DecisivePhase.NODE_RESULT
    session.request_node_sample.assert_called_once_with('战后页面超时')
    ui.enter_formation.assert_not_called()
    ui.check_fleet.assert_not_called()


def test_final_settlement_does_not_invent_a_fourth_stage(decisive: DecisiveController) -> None:
    decisive.state.stage, decisive.state.node = 3, 'J'
    with (
        patch.object(decisive._map, 'confirm_stage_clear', return_value=[]),
        patch.object(decisive._repairs, 'park_after_settlement', return_value=False),
    ):
        decisive._handle_stage_clear()
    assert decisive.state.phase is DecisivePhase.CHAPTER_CLEAR
    assert decisive.state.expected_stage is decisive._known_start_stage is None
    assert decisive.state.node == 'J'
