"""演习列表只有四个可见位置，第五个对手需要滚动。"""

from unittest.mock import MagicMock, call

import numpy as np
import pytest

from autowsgr.ui.map.data import (
    EXERCISE_CHALLENGE_PROBES,
    EXERCISE_SWIPE_TO_BOTTOM,
    EXERCISE_SWIPE_TO_TOP,
)
from autowsgr.ui.map.page import MapPage


@pytest.mark.parametrize(('available', 'first'), [([], None), ([2, 5], 2), ([5], 5)])
def test_rivals_across_two_frames(
    panel_ctx: MagicMock, available: list[int], first: int | None
) -> None:
    top = np.zeros((540, 960, 3), dtype=np.uint8)
    bottom = top.copy()
    top[59, 933] = (177, 171, 176)
    for rival in available:
        frame = bottom if rival == 5 else top
        frame[min(rival, 4) * 110 - 10, 770] = (33, 132, 226)
    panel_ctx.ctrl.screenshot.side_effect = [top, bottom]
    status = MapPage(panel_ctx).get_exercise_rival_status()
    assert status.rivals == [i in available for i in range(1, 6)]
    assert status.challengeable_count == len(available)
    assert status.first_challengeable() == first
    panel_ctx.ctrl.swipe.assert_called_once_with(*EXERCISE_SWIPE_TO_BOTTOM)


@pytest.mark.parametrize(
    ('rival', 'scroll'), [(4, EXERCISE_SWIPE_TO_TOP), (5, EXERCISE_SWIPE_TO_BOTTOM)]
)
def test_last_slot_depends_on_scroll_position(
    panel_ctx: MagicMock, rival: int, scroll: tuple[float, ...]
) -> None:
    MapPage(panel_ctx).select_exercise_rival(rival)
    assert panel_ctx.ctrl.method_calls[-2:] == [
        call.swipe(*scroll),
        call.click(*EXERCISE_CHALLENGE_PROBES[3]),
    ]


@pytest.mark.parametrize('rival', [0, 6])
def test_invalid_rival_leaves_the_device_untouched(panel_ctx: MagicMock, rival: int) -> None:
    with pytest.raises(ValueError, match='1-5'):
        MapPage(panel_ctx).select_exercise_rival(rival)
    assert not panel_ctx.ctrl.method_calls
