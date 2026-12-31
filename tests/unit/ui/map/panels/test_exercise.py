"""演习列表每屏四人。详情可能显示「挑战」，也可能只有上次的挑战结果。"""

from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.emulator.controller import protocol, scrcpy
from autowsgr.emulator.frame import CapturedFrame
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


def _rivals(*slots: int, bottom: bool = False, width: int = 960, gap: int = 0) -> np.ndarray:
    """可见位置从 1 开始。模拟挑战按钮的蓝底和居中文字。"""
    scale = width / 960
    screen = map_screen(MapPanel.EXERCISE, width)
    # 官服 5.6.1 实测轮廓，先缩窄到单列检查低分辨率下的保真度。
    screen[int(42 * scale) :] = (25, 39, 52)
    x = int(933 * scale)
    sy = len(screen) / 720
    screen[round(68 * sy) : round(665 * sy), x] = (41, 65, 82)
    start, end = (177 - gap, 665 - gap) if bottom else (68 + gap, 555 + gap)
    screen[round(start * sy) : round(end * sy), x] = (253, 254, 255)
    # 720p 实测两端首行差 3 px；滑块移动 109 px，卡片移动 148 - 3 px。
    shift = round(gap * 145 / 109)
    first = 90 + shift if bottom else 87 - shift
    for slot in range(1, 5):
        y = first + (slot - 1) * 148
        screen[round(y * sy) : round((y + 124) * sy), int(52 * scale) : int(899 * scale)] = 236
        if slot not in slots:
            continue
        rows = slice(round((y + 38) * sy), round((y + 86) * sy))
        screen[rows, int(751 * scale) : int(871 * scale)] = (32, 130, 222)
        screen[rows, int(790 * scale) : int(831 * scale)] = 255
    return screen


@pytest.mark.parametrize('width', [960, 1280, 1366, 1920])
@pytest.mark.parametrize('bottom', [False, True])
def test_thin_scrollbar_with_offset_and_compression_gap(width: int, bottom: bool) -> None:
    screen = _rivals(width=width, bottom=bottom)
    x = int(933 * width / 960)
    screen[:, x - 2 : x + 3] = np.roll(screen[:, x - 2 : x + 3], 2 if bottom else -2, axis=1)
    screen[len(screen) // 2, x - 2 : x + 3] = 84
    assert exercise._scroll_position(screen) == ('bottom' if bottom else 'top')
    assert exercise._rows_aligned(screen)


@pytest.mark.parametrize(
    ('start', 'end', 'position'),
    [(68, 555, 'top'), (133, 621, 'middle'), (177, 665, 'bottom')],
)
def test_live_scrollbar_geometry(start: int, end: int, position: str) -> None:
    """复现 1280x720 实测的五列滑块、三列暗轨，及同一列表的四行间距。"""
    screen = _rivals(width=1280)
    screen[68:665, 1243:1246] = (41, 65, 82)
    screen[start:end, 1242:1247] = 255
    shift = {'top': 0, 'middle': -87, 'bottom': 3}[position]
    screen[74:659, 1182:1192] = 35
    for y in range(87 + shift, 659, 148):
        screen[max(y, 74) : min(y + 124, 659), 1182:1192] = 236
    assert exercise._scroll_position(screen) == position
    assert exercise._rows_aligned(screen) == (position != 'middle')


@pytest.mark.parametrize('gap', range(6))
def test_only_fifth_rival_near_bottom(panel_ctx: MagicMock, gap: int) -> None:
    top = _rivals(width=1280, gap=gap)
    bottom = _rivals(4, width=1280, bottom=True, gap=gap)
    for screen, start, end in ((top, 68 + gap, 555 + gap), (bottom, 177 - gap, 665 - gap)):
        screen[68:665, 1243:1246] = (41, 65, 82)
        screen[start:end, 1242:1247] = 255
    panel_ctx.ctrl.screenshot.side_effect = [top] * 3 + [bottom] * 4 + [_details(challenged=False)]
    page = MapPage(panel_ctx)
    assert page.get_exercise_rival_status().rivals == [False] * 4 + [True]
    assert page.select_exercise_rival(5)
    panel_ctx.ctrl.swipe.assert_called_once_with(*EXERCISE_SWIPE_TO_BOTTOM)
    panel_ctx.ctrl.click.assert_called_once()
    x, y = panel_ctx.ctrl.click.call_args.args
    assert tuple(bottom[int(y * 720), int(x * 1280)]) == (32, 130, 222)


def test_shorter_thumb_on_legacy_track() -> None:
    screen = _rivals(width=1280)
    screen[68:665, 1244] = 30
    screen[75:659, 1244] = (42, 59, 79)
    screen[75:545, 1244] = 255
    assert exercise._scroll_position(screen) == 'top'
    screen[75:659, 1244] = (42, 59, 79)
    screen[189:659, 1244] = 255
    assert exercise._scroll_position(screen) == 'bottom'


def _middle() -> np.ndarray:
    screen = _rivals(4)
    screen[51:499, 933] = (41, 65, 82)
    screen[100:466, 933] = 255
    screen[55:495, :900] = np.roll(screen[55:495, :900], 55, axis=0)
    return screen


@pytest.mark.parametrize('rival', [4, 5])
def test_mid_scroll_and_transient_endpoint_never_authorize_selection(
    panel_ctx: MagicMock, rival: int
) -> None:
    middle = _middle()
    assert exercise._scroll_position(middle) == 'middle'
    target = _rivals(4, bottom=rival == 5)
    panel_ctx.ctrl.screenshot.side_effect = [middle, target] + [middle] * 20
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='等待超时'),
    ):
        MapPage(panel_ctx).select_exercise_rival(rival)
    panel_ctx.ctrl.swipe.assert_called_once_with(
        *(EXERCISE_SWIPE_TO_BOTTOM if rival == 5 else EXERCISE_SWIPE_TO_TOP)
    )
    panel_ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize('new_stream', [False, True])
def test_post_swipe_confirmation_rejects_old_or_reconnected_frames(
    panel_ctx: MagicMock, new_stream: bool
) -> None:
    top, bottom = _rivals(4), _rivals(4, bottom=True)
    now = exercise.time.monotonic()
    panel_ctx.ctrl.swipe.side_effect = lambda *_: exercise.time.sleep(0.5)
    panel_ctx.ctrl.capture_frame.side_effect = [CapturedFrame(top, 1, now, 1)] + [
        CapturedFrame(bottom, i, now + 1, 2)
        if new_stream
        else CapturedFrame(bottom, i, now + 0.2, 1)
        for i in range(2, 20)
    ]
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='演习列表'),
    ):
        MapPage(panel_ctx).select_exercise_rival(5)
    panel_ctx.ctrl.swipe.assert_called_once()
    panel_ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize('age', [0, 20])
def test_scrcpy_needs_new_publications(
    panel_ctx: MagicMock, fake_clock: MagicMock, age: int
) -> None:
    ctrl = panel_ctx.ctrl = scrcpy.ScrcpyController(serial='frame-test')
    ctrl._ensure_stream_alive = MagicMock()
    ctrl._alive = True
    ctrl.swipe = MagicMock()
    ctrl.click = MagicMock()
    page = MapPage(panel_ctx)
    top = _rivals(4)
    with patch.object(scrcpy, 'time', fake_clock), patch('autowsgr.infra.logger.save_image'):
        ctrl._publish_frame(top, ctrl._stream_id)
        fake_clock.sleep(age)
        with pytest.raises(NavigationError, match='等待超时'):
            page.select_exercise_rival(5 if age else 4)
        ctrl.swipe.assert_not_called()
        ctrl.click.assert_not_called()

        def publish(seconds: float) -> None:
            fake_clock.sleep(seconds)
            ctrl._publish_frame(top.copy(), ctrl._stream_id)

        panel_ctx.stop_event.wait.side_effect = publish
        assert page._exercise_scroll_to(bottom=False).buttons[3]


def test_independent_static_screenshots_can_confirm(
    panel_ctx: MagicMock, fake_clock: MagicMock
) -> None:
    ctrl = panel_ctx.ctrl
    ctrl.screenshot.return_value = _rivals(4)
    ctrl.capture_frame.side_effect = lambda: protocol.AndroidController.capture_frame(ctrl)
    with patch.object(protocol, 'monotonic', fake_clock.monotonic):
        assert MapPage(panel_ctx)._exercise_scroll_to(bottom=False).buttons[3]
    assert ctrl.screenshot.call_count == 2


@pytest.mark.parametrize('rival', [4, 5])
def test_late_capture_cannot_authorize_input(panel_ctx: MagicMock, rival: int) -> None:
    def capture() -> np.ndarray:
        if rival == 5 or panel_ctx.ctrl.screenshot.call_count == 2:
            exercise.time.sleep(12)
        return _rivals(4)

    panel_ctx.ctrl.screenshot.side_effect = capture
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='等待超时'),
    ):
        MapPage(panel_ctx).select_exercise_rival(rival)
    panel_ctx.ctrl.swipe.assert_not_called()
    panel_ctx.ctrl.click.assert_not_called()


def test_ambiguous_scrollbars_are_not_endpoints() -> None:
    screen = _rivals()
    screen[200:240, 933] = 0
    assert exercise._scroll_position(screen) is None
    screen[51:499, 933] = 255
    assert exercise._scroll_position(screen) is None
    screen[51:499, 933] = 0
    screen[59, 933] = (177, 171, 176)
    assert exercise._scroll_position(screen) is None
    screen[489, 933] = (177, 171, 176)
    assert exercise._scroll_position(screen) is None
    screen[56:409, 933] = 255  # 亮线下无暗轨
    assert exercise._scroll_position(screen) is None
    screen = _rivals()
    screen[51:499, 931] = _rivals(bottom=True)[51:499, 933]
    assert exercise._scroll_position(screen) is None
    screen[56:409, 930:937] = 255
    assert exercise._scroll_position(screen) is None


@pytest.mark.parametrize('obstruction', ['stale', 'rows', 'dialog', 'details', 'missing'])
def test_unverified_list_is_not_read_as_all_challenged(
    panel_ctx: MagicMock, obstruction: str
) -> None:
    screen = _rivals()
    if obstruction == 'stale':
        panel_ctx.ctrl.capture_frame.side_effect = None
        panel_ctx.ctrl.capture_frame.return_value = CapturedFrame(screen, 1, -20)
    elif obstruction == 'rows':
        screen[:, :900] = _middle()[:, :900]
    elif obstruction == 'details':
        screen[118:422, 58:902] = _details(challenged=False)[118:422, 58:902]
    elif obstruction == 'missing':
        screen[51:499, 933] = 0
    panel_ctx.ctrl.screenshot.return_value = screen
    with (
        patch('autowsgr.infra.logger.save_image'),
        patch.object(exercise, 'has_blocking_dialog', return_value=obstruction == 'dialog'),
        patch.object(MapPage, '_check_challenge_at') as read_button,
        pytest.raises(NavigationError, match='演习列表'),
    ):
        MapPage(panel_ctx).get_exercise_rival_status()
    read_button.assert_not_called()
    panel_ctx.ctrl.swipe.assert_not_called()
    panel_ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize(
    'change', ['stream', 'first', 'third', 'overlap', 'last', 'partial', 'dim']
)
def test_uncertain_scan_is_not_exhaustion(panel_ctx: MagicMock, change: str) -> None:
    top, four, bottom = _rivals(), _rivals(4), _rivals(bottom=True)
    frames = [top, top, top, bottom, bottom]
    if change == 'first':
        frames[0] = four
    elif change in ('stream', 'third'):
        frames[2] = four
    elif change == 'overlap':
        frames[3:] = [_rivals(3, bottom=True)] * 2
    elif change == 'last':
        frames[3] = _rivals(4, bottom=True)
    elif change == 'partial':
        bottom[449:461, 750:870] = (32, 130, 222)
    elif change == 'dim':
        top[42:] = (four[42:] * 0.8).astype(np.uint8)
        frames = [top] * 15
    panel_ctx.ctrl.capture_frame.side_effect = [
        CapturedFrame(screen, i, i * 0.5, 2 if change == 'stream' and i >= 2 else 1)
        for i, screen in enumerate(frames)
    ]
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='视频流' if change == 'stream' else '演习列表'),
    ):
        MapPage(panel_ctx).get_exercise_rival_status()
    if change in ('first', 'third', 'stream', 'dim'):
        panel_ctx.ctrl.swipe.assert_not_called()
    panel_ctx.ctrl.click.assert_not_called()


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


@pytest.mark.parametrize(
    ('available', 'first'), [([], None), ([2, 5], 2), ([5], 5), ([4], 4), ([1, 2, 3, 4, 5], 1)]
)
@pytest.mark.parametrize('width', [960, 1280, 1366, 1920])
def test_rivals_across_two_positions(
    panel_ctx: MagicMock, available: list[int], first: int | None, width: int
) -> None:
    top = _rivals(*(i for i in available if i <= 4), width=width)
    bottom = _rivals(*(i - 1 for i in available if i >= 2), bottom=True, width=width)
    panel_ctx.ctrl.screenshot.side_effect = [top, top, top, bottom, bottom]
    status = MapPage(panel_ctx).get_exercise_rival_status()
    assert status.rivals == [i in available for i in range(1, 6)]
    assert status.challengeable_count == len(available)
    assert status.first_challengeable() == first
    panel_ctx.ctrl.swipe.assert_called_once_with(*EXERCISE_SWIPE_TO_BOTTOM)
    panel_ctx.ctrl.click.assert_not_called()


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
    bottom = _rivals(bottom=True)
    panel_ctx.ctrl.screenshot.side_effect = [_rivals(4), bottom, bottom]
    assert not MapPage(panel_ctx).challenge_rival(5)
    panel_ctx.ctrl.click.assert_not_called()


def test_result_dialog_is_closed_and_list_confirmed_before_skipping(panel_ctx: MagicMock) -> None:
    rivals = _rivals(2)
    result = _details(challenged=True)
    panel_ctx.ctrl.screenshot.side_effect = [rivals, rivals, result, result, rivals]
    assert not MapPage(panel_ctx).challenge_rival(2)
    assert panel_ctx.ctrl.screenshot.call_count == 5
    assert panel_ctx.ctrl.click.call_args_list == [
        call(*EXERCISE_CHALLENGE_PROBES[1]),
        call(879 / 960, 136 / 540),
    ]


@pytest.mark.parametrize('challenged', [False, True])
def test_late_details_do_not_trigger_start_or_close(panel_ctx: MagicMock, challenged: bool) -> None:
    def capture() -> np.ndarray:
        if panel_ctx.ctrl.click.called:
            exercise.time.sleep(12)
            return _details(challenged=challenged)
        return _rivals(2)

    panel_ctx.ctrl.screenshot.side_effect = capture
    with patch('autowsgr.infra.logger.save_image'), pytest.raises(NavigationError, match='对手'):
        MapPage(panel_ctx).challenge_rival(2)
    panel_ctx.ctrl.click.assert_called_once_with(*EXERCISE_CHALLENGE_PROBES[1])


def test_unexpected_screen_does_not_trigger_start_or_close(panel_ctx: MagicMock) -> None:
    unrelated = _details(challenged=False)
    unrelated[:155] = 0
    panel_ctx.ctrl.screenshot.side_effect = [_rivals(2)] * 2 + [unrelated] * 50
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
    panel_ctx.ctrl.screenshot.side_effect = [_rivals(2)] * 2 + [result] * 20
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


@pytest.mark.parametrize('during_confirmation', [True, False])
def test_stop_while_waiting_prevents_further_input(
    panel_ctx: MagicMock, during_confirmation: bool
) -> None:
    panel_ctx.ctrl.screenshot.return_value = _rivals(2)

    sleep = panel_ctx.stop_event.wait.side_effect

    def stop(seconds: float) -> None:
        sleep(seconds)
        if during_confirmation or panel_ctx.ctrl.click.called:
            panel_ctx.stop_event.is_set.return_value = True

    panel_ctx.stop_event.wait.side_effect = stop
    with pytest.raises(InterruptedError):
        MapPage(panel_ctx).challenge_rival(2)
    if during_confirmation:
        panel_ctx.ctrl.click.assert_not_called()
    else:
        panel_ctx.ctrl.click.assert_called_once_with(*EXERCISE_CHALLENGE_PROBES[1])


@pytest.mark.parametrize('rival', [0, 6])
def test_invalid_rival_leaves_the_device_untouched(panel_ctx: MagicMock, rival: int) -> None:
    with pytest.raises(ValueError, match='1-5'):
        MapPage(panel_ctx).select_exercise_rival(rival)
    assert not panel_ctx.ctrl.method_calls
