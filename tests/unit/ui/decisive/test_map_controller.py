"""决战地图刚出现时要复查延迟弹出的选项。"""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.ui.decisive import map_controller
from autowsgr.ui.decisive.map_controller import (
    DecisiveMapController,
    DecisiveOverlay,
    DecisivePhase,
)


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
