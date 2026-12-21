"""演习列表每屏四人。详情可能显示「挑战」，也可能只有上次的挑战结果。"""

from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.ui import BattlePreparationPage
from autowsgr.ui.map.data import (
    EXERCISE_CHALLENGE_PROBES,
    EXERCISE_CLICK_START_BATTLE,
    EXERCISE_SWIPE_TO_BOTTOM,
    EXERCISE_SWIPE_TO_TOP,
    MapPanel,
)
from autowsgr.ui.map.page import MapPage
from autowsgr.ui.map.panels import exercise
from autowsgr.ui.utils import NavigationError

from ._helpers import map_screen


def _rivals(*slots: int, bottom: bool = False, width: int = 960) -> np.ndarray:
    """可见位置从 1 开始。模拟挑战按钮的蓝底和居中文字。"""
    scale = width / 960
    screen = map_screen(MapPanel.EXERCISE, width)
    screen[int((489 if bottom else 59) * scale), int(933 * scale)] = (177, 171, 176)
    for slot in slots:
        y = slot * 110
        rows = slice(int((y - 18) * scale), int((y + 18) * scale))
        screen[rows, int(751 * scale) : int(871 * scale)] = (32, 130, 222)
        screen[rows, int(790 * scale) : int(831 * scale)] = 255
    return screen


def _details(*, challenged: bool) -> np.ndarray:
    """只保留 #424 和 #378 中的标题栏、关闭按钮、底部结果栏或挑战按钮。"""
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    screen[118:154, 58:902] = (5, 91, 167)
    screen[134:139, 877:882] = 223
    screen[155:422, 58:902] = 236
    if challenged:
        screen[379:414, 270:884] = 213
        screen[388:408, 745:834] = 94
        screen[388:408, 840:875] = (8, 157, 237)  # 蓝色 SS 评级不能当成挑战按钮
    else:
        screen[382:415, 750:884] = (22, 137, 247)
    return screen


@pytest.mark.parametrize(('available', 'first'), [([], None), ([2, 5], 2), ([5], 5)])
def test_rivals_across_two_frames(
    panel_ctx: MagicMock, available: list[int], first: int | None
) -> None:
    top = _rivals(*(i for i in available if i <= 4))
    bottom = _rivals(4, bottom=True) if 5 in available else _rivals(bottom=True)
    panel_ctx.ctrl.screenshot.side_effect = [top, bottom]
    status = MapPage(panel_ctx).get_exercise_rival_status()
    assert status.rivals == [i in available for i in range(1, 6)]
    assert status.challengeable_count == len(available)
    assert status.first_challengeable() == first
    panel_ctx.ctrl.swipe.assert_called_once_with(*EXERCISE_SWIPE_TO_BOTTOM)


@pytest.mark.parametrize('width', [960, 1280, 1920])
def test_challenge_requires_blue_on_both_sides_of_the_label(
    panel_ctx: MagicMock, width: int
) -> None:
    page = MapPage(panel_ctx)
    screen = _rivals(1, 4, width=width)
    h, w = screen.shape[:2]
    for slot in (0, 1):
        x, y = EXERCISE_CHALLENGE_PROBES[slot]
        # 第一行的原探测点失真，第二行只有该点呈蓝色。
        screen[int(h * y), int(w * x)] = 213 if slot == 0 else (33, 132, 226)
    screen[int(h * 0.56) : int(h * 0.63), int(w * 0.79) : int(w * 0.83)] = (8, 157, 237)
    assert [page._check_challenge_at(screen, i) for i in range(4)] == [True, False, False, True]


@pytest.mark.parametrize(
    ('rival', 'scroll'), [(4, EXERCISE_SWIPE_TO_TOP), (5, EXERCISE_SWIPE_TO_BOTTOM)]
)
def test_last_slot_depends_on_scroll_position(
    panel_ctx: MagicMock, rival: int, scroll: tuple[float, ...]
) -> None:
    before = _rivals(bottom=rival == 4)
    after = _rivals(4, bottom=rival == 5)
    detail = _details(challenged=False)
    loading = detail.copy()
    loading[379:415] = 236
    prep = np.zeros_like(detail)
    panel_ctx.ctrl.screenshot.side_effect = [
        before,
        after,
        after,
        loading,
        detail,
        detail,
        detail,
        prep,
    ]
    with patch.object(BattlePreparationPage, 'is_current_page', return_value=True) as arrived:
        assert MapPage(panel_ctx).challenge_rival(rival)
    panel_ctx.ctrl.swipe.assert_called_once_with(*scroll)
    assert panel_ctx.ctrl.click.call_args_list == [
        call(*EXERCISE_CHALLENGE_PROBES[3]),
        call(*EXERCISE_CLICK_START_BATTLE),
    ]
    arrived.assert_called_once_with(prep)


def test_recheck_after_scroll_does_not_click_a_stale_rival(panel_ctx: MagicMock) -> None:
    panel_ctx.ctrl.screenshot.side_effect = [_rivals(4), _rivals(bottom=True)]
    assert not MapPage(panel_ctx).challenge_rival(5)
    panel_ctx.ctrl.click.assert_not_called()


def test_result_dialog_is_closed_and_list_confirmed_before_skipping(panel_ctx: MagicMock) -> None:
    rivals = _rivals(2)
    result = _details(challenged=True)
    panel_ctx.ctrl.screenshot.side_effect = [rivals, result, result, rivals]
    assert not MapPage(panel_ctx).challenge_rival(2)
    assert panel_ctx.ctrl.screenshot.call_count == 4
    assert panel_ctx.ctrl.click.call_args_list == [
        call(*EXERCISE_CHALLENGE_PROBES[1]),
        call(879 / 960, 136 / 540),
    ]


def test_unexpected_screen_does_not_trigger_start_or_close(panel_ctx: MagicMock) -> None:
    unrelated = _details(challenged=False)
    unrelated[:155] = 0
    panel_ctx.ctrl.screenshot.side_effect = [_rivals(2)] + [unrelated] * 50
    with patch('autowsgr.infra.logger.save_image'), pytest.raises(NavigationError, match='对手'):
        MapPage(panel_ctx).challenge_rival(2)
    panel_ctx.ctrl.click.assert_called_once_with(*EXERCISE_CHALLENGE_PROBES[1])


def test_unresponsive_rival_stays_on_list_with_no_second_click(panel_ctx: MagicMock) -> None:
    panel_ctx.ctrl.screenshot.return_value = _rivals(2)
    with pytest.raises(exercise.ExerciseSelectionTimeoutError):
        MapPage(panel_ctx).challenge_rival(2)
    panel_ctx.ctrl.click.assert_called_once_with(*EXERCISE_CHALLENGE_PROBES[1])


def test_unknown_panel_cannot_be_treated_as_the_rival_list(panel_ctx: MagicMock) -> None:
    screen = _rivals(2)
    screen[:50] = 0
    panel_ctx.ctrl.screenshot.return_value = screen
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='演习列表'),
    ):
        MapPage(panel_ctx).challenge_rival(2)
    panel_ctx.ctrl.swipe.assert_not_called()
    panel_ctx.ctrl.click.assert_not_called()


def test_unconfirmed_scroll_never_selects_the_wrong_last_slot(panel_ctx: MagicMock) -> None:
    panel_ctx.ctrl.screenshot.return_value = _rivals(4)
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='列表底部'),
    ):
        MapPage(panel_ctx).challenge_rival(5)
    panel_ctx.ctrl.click.assert_not_called()


def test_cannot_skip_until_result_dialog_is_closed(panel_ctx: MagicMock) -> None:
    result = _details(challenged=True)
    panel_ctx.ctrl.screenshot.side_effect = [_rivals(2)] + [result] * 20
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='演习列表'),
    ):
        MapPage(panel_ctx).challenge_rival(2)
    assert panel_ctx.ctrl.click.call_args_list == [
        call(*EXERCISE_CHALLENGE_PROBES[1]),
        call(879 / 960, 136 / 540),
    ]


def test_direct_entry_rejects_result_dialog(panel_ctx: MagicMock) -> None:
    panel_ctx.ctrl.screenshot.return_value = _details(challenged=True)
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='挑战按钮'),
    ):
        MapPage(panel_ctx).enter_exercise_battle()
    panel_ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize('challenged', [False, True])
def test_retry_challenge_only_if_button_is_still_present(
    panel_ctx: MagicMock, challenged: bool
) -> None:
    detail = _details(challenged=False)
    final = _details(challenged=challenged)
    ctrl = panel_ctx.ctrl
    ctrl.screenshot.side_effect = lambda: final if ctrl.capture_frame.call_count > 1 else detail
    with (
        patch('autowsgr.ui.page.get_current_page', return_value=None),
        patch('autowsgr.infra.logger.save_image'),
        patch.object(
            BattlePreparationPage,
            'is_current_page',
            side_effect=lambda _: ctrl.click.call_count == 2,
        ),
    ):
        if challenged:
            with pytest.raises(NavigationError):
                MapPage(panel_ctx).enter_exercise_battle()
        else:
            MapPage(panel_ctx).enter_exercise_battle()
    assert ctrl.click.call_args_list == [call(*EXERCISE_CLICK_START_BATTLE)] * (
        1 if challenged else 2
    )


def test_stop_while_waiting_prevents_further_input(panel_ctx: MagicMock) -> None:
    panel_ctx.ctrl.screenshot.return_value = _rivals(2)

    def stop(_seconds: float) -> None:
        panel_ctx.stop_event.is_set.return_value = True

    panel_ctx.stop_event.wait.side_effect = stop
    with pytest.raises(InterruptedError):
        MapPage(panel_ctx).challenge_rival(2)
    panel_ctx.ctrl.click.assert_called_once_with(*EXERCISE_CHALLENGE_PROBES[1])


@pytest.mark.parametrize('rival', [0, 6])
def test_invalid_rival_leaves_the_device_untouched(panel_ctx: MagicMock, rival: int) -> None:
    with pytest.raises(ValueError, match='1-5'):
        MapPage(panel_ctx).select_exercise_rival(rival)
    assert not panel_ctx.ctrl.method_calls
