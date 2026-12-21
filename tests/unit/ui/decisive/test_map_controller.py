"""决战地图、战备弹窗和前进点的页面确认。"""

from itertools import count
from threading import Event
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.emulator.frame import CapturedFrame
from autowsgr.ui.decisive import map_controller
from autowsgr.ui.decisive.map_controller import (
    DecisiveMapController,
    DecisiveOverlay,
    DecisivePhase,
)
from autowsgr.ui.decisive.overlay import CLICK_FLEET_CLOSE
from autowsgr.ui.utils.navigation import NavigationError


@pytest.mark.parametrize(
    ('second_overlay', 'still_on_map', 'expected'),
    [
        (DecisiveOverlay.FLEET_ACQUISITION, True, DecisivePhase.CHOOSE_FLEET),
        (DecisiveOverlay.ADVANCE_CHOICE, True, DecisivePhase.ADVANCE_CHOICE),
        (None, True, DecisivePhase.PREPARE_COMBAT),
        (None, False, None),
    ],
)
def test_late_overlay_takes_priority_over_map(
    fake_clock: MagicMock,
    second_overlay: DecisiveOverlay | None,
    still_on_map: bool,
    expected: DecisivePhase | None,
) -> None:
    ctx = MagicMock()
    ctx.stop_event.is_set.return_value = False
    first = np.zeros((540, 960, 3), dtype=np.uint8)
    second = np.ones_like(first)
    ctx.ctrl.screenshot.return_value = second
    controller = DecisiveMapController(ctx, MagicMock())
    with (
        patch.object(map_controller, 'time', fake_clock),
        patch.object(controller, '_has_stage_clear_choices', return_value=False),
        patch.object(controller, '_has_reward_drop', return_value=False),
        patch.object(controller, '_find_use_last', return_value=None),
        patch.object(map_controller.ImageChecker, 'template_exists', return_value=False),
        patch.object(
            map_controller, 'detect_decisive_overlay', side_effect=[None, second_overlay]
        ) as detect,
        patch.object(map_controller, 'is_decisive_map_page', side_effect=[True, still_on_map]),
    ):
        assert controller.detect_decisive_phase(first) is DecisivePhase.PREPARE_COMBAT
        assert controller.detect_decisive_phase(second) is expected
    assert detect.call_args.args[0] is second
    ctx.ctrl.screenshot.assert_not_called()
    ctx.ctrl.capture_frame.assert_not_called()


@pytest.mark.parametrize('following', [DecisivePhase.PREPARE_COMBAT, DecisivePhase.ADVANCE_CHOICE])
def test_fleet_wait_ignores_cached_frames_and_transient_exits(following: DecisivePhase) -> None:
    ctx = MagicMock(stop_event=Event())
    page = DecisiveMapController(ctx, MagicMock())
    frames = [CapturedFrame(np.full((2, 2, 3), i, np.uint8), i, float(i)) for i in range(5)]
    ctx.ctrl.capture_frame.side_effect = [frames[0], frames[0], *frames[1:]]
    phases = [following, None, DecisivePhase.CHOOSE_FLEET, following, following]
    with (
        patch.object(ctx.stop_event, 'wait', return_value=False),
        patch.object(page, '_phase_on_screen', side_effect=phases) as classify,
    ):
        phase, screen = page.wait_for_fleet_page()
    assert phase is following
    assert screen is frames[-1].image
    assert classify.call_count == len(frames)
    ctx.ctrl.click.assert_not_called()


def test_direct_ocr_waits_for_cards_even_if_the_map_is_visible() -> None:
    ctx = MagicMock(stop_event=Event())
    page = DecisiveMapController(ctx, MagicMock())
    frames = [CapturedFrame(np.full((2, 2, 3), i, np.uint8), None, i * 0.3) for i in range(4)]
    ctx.ctrl.capture_frame.side_effect = frames
    phases = [DecisivePhase.PREPARE_COMBAT] * 2 + [DecisivePhase.CHOOSE_FLEET] * 2
    with (
        patch.object(ctx.stop_event, 'wait', return_value=False),
        patch.object(page, '_phase_on_screen', side_effect=phases),
        patch.object(map_controller._fleet_ocr, 'recognize_fleet_options') as read,
    ):
        page.recognize_fleet_options()
    read.assert_called_once_with(ctx.ocr, frames[-1].image, fallback_score=None)


@pytest.mark.parametrize('phase', [None, DecisivePhase.CHOOSE_FLEET, DecisivePhase.DOCK_FULL])
def test_fleet_close_never_clicks_on_unknown_or_frozen_frames(
    fake_clock: MagicMock, phase: DecisivePhase | None
) -> None:
    ctx = MagicMock(stop_event=Event())
    page = DecisiveMapController(ctx, MagicMock())
    image = np.zeros((2, 2, 3), np.uint8)
    ctx.ctrl.capture_frame.side_effect = (
        CapturedFrame(image, 1 if phase is DecisivePhase.CHOOSE_FLEET else i, i * 0.3)
        for i in count()
    )
    with (
        patch.object(map_controller, 'time', fake_clock),
        patch.object(ctx.stop_event, 'wait', fake_clock.sleep),
        patch.object(page, '_phase_on_screen', return_value=phase),
        patch('autowsgr.infra.logger.save_image') as save,
        pytest.raises(TimeoutError, match='战备舰队') as exc,
    ):
        page.close_fleet_overlay()

    assert isinstance(exc.value.__cause__, NavigationError)
    save.assert_called_once_with(image, tag='NavError')
    assert 3.0 <= fake_clock.monotonic() < 3.4
    ctx.ctrl.click.assert_not_called()


def test_fleet_wait_can_stop_before_confirming_the_next_frame() -> None:
    ctx = MagicMock(stop_event=Event())
    page = DecisiveMapController(ctx, MagicMock())
    ctx.ctrl.capture_frame.return_value = CapturedFrame(np.zeros((2, 2, 3), np.uint8), 1, 0.0)
    with (
        patch.object(ctx.stop_event, 'wait', side_effect=lambda _: ctx.stop_event.set()),
        patch.object(page, '_phase_on_screen', return_value=DecisivePhase.CHOOSE_FLEET),
        pytest.raises(InterruptedError),
    ):
        page.close_fleet_overlay()
    ctx.ctrl.capture_frame.assert_called_once()
    ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize('needed', [0, 1, 3, 4])
def test_fleet_close_only_retries_while_the_overlay_is_confirmed(needed: int) -> None:
    ctx = MagicMock(stop_event=Event())
    page = DecisiveMapController(ctx, MagicMock())
    image = np.zeros((2, 2, 3), np.uint8)
    phases = [DecisivePhase.CHOOSE_FLEET] * needed + [DecisivePhase.ADVANCE_CHOICE]
    with (
        patch.object(ctx.stop_event, 'wait', return_value=False),
        patch.object(page, 'wait_for_fleet_page', side_effect=[(p, image) for p in phases]),
    ):
        assert page.close_fleet_overlay() is (needed <= 3)
    assert ctx.ctrl.click.call_args_list == [call(*CLICK_FLEET_CLOSE)] * min(needed, 3)
