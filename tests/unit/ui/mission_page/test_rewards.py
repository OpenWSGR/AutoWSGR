"""用真实按钮模板和合成画面回放任务领奖。无确认框的画面仅模拟交互。"""

from itertools import chain, repeat
from unittest.mock import MagicMock, call

import cv2
import numpy as np
import pytest

from autowsgr.image_resources import Templates
from autowsgr.ui.mission_page import MissionPage, page
from autowsgr.ui.utils import NavigationError

from tests.images import FIXTURES, read_rgb
from tests.unit.vision._helpers import embed_template_in_screen


@pytest.fixture
def ctx(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    ctx = MagicMock()
    ctx.stop_event.is_set.return_value = False
    clock = MagicMock()
    clock.monotonic.return_value = 0.0

    def advance(seconds: float) -> None:
        clock.monotonic.return_value += seconds

    ctx.stop_event.wait.side_effect = advance
    monkeypatch.setattr(page, 'time', clock)
    return ctx


@pytest.fixture
def mission() -> np.ndarray:
    labels = read_rgb(FIXTURES / 'mission' / 'tab-labels.png')[:, :, 0] > 0
    screen = np.full((720, 1280, 3), (20, 34, 56), dtype=np.uint8)
    screen[15:54, 164:303] = (15, 132, 228)
    screen[:54, :806][labels] = 144
    return cv2.resize(screen, (960, 540))


@pytest.fixture
def ready(mission: np.ndarray) -> np.ndarray:
    return embed_template_in_screen(mission, Templates.GameUI.REWARD_COLLECT, 807, 166)


@pytest.fixture
def splash() -> np.ndarray:
    return np.random.default_rng(134).integers(256, size=(540, 960, 3), dtype=np.uint8)


@pytest.mark.parametrize('collect_all', [False, True])
@pytest.mark.parametrize('steps', ['splash', 'confirm', 'splash confirm', 'confirm splash', ''])
def test_collect_and_return_to_mission(
    ctx: MagicMock,
    mission: np.ndarray,
    ready: np.ndarray,
    splash: np.ndarray,
    collect_all: bool,
    steps: str,
) -> None:
    expected = [(0.905, 0.348)]
    if collect_all:
        ready = embed_template_in_screen(ready, Templates.GameUI.REWARD_COLLECT_ALL, 770, 482)
        expected = [(0.877, 0.930)]

    frames = [ready]
    for step in steps.split():
        if step == 'splash':
            frames.append(splash)
            expected.append((0.5, 0.5))
        else:
            button = Templates.Confirm.CONFIRM_1
            frames.append(embed_template_in_screen(mission // 3, button, 415, 335))
            expected.append((0.5, 0.668))
    frames.append(mission)

    # 只有点击当前画面上的目标，才会推进到下一页。仅返回 True 不算完成。
    ctx.ctrl.screenshot.side_effect = lambda: frames[0]

    def click(x: float, y: float) -> None:
        assert (x, y) == pytest.approx(expected.pop(0), abs=0.005)
        frames.pop(0)

    ctx.ctrl.click.side_effect = click
    assert MissionPage(ctx).collect_rewards() is True
    assert frames[0] is mission
    assert ctx.ctrl.mock_calls[-1] == call.screenshot()
    assert page.time.monotonic() < 5


def test_no_reward(ctx: MagicMock, mission: np.ndarray) -> None:
    ctx.ctrl.screenshot.return_value = mission
    assert MissionPage(ctx).collect_rewards() is False
    ctx.ctrl.click.assert_not_called()


def test_claim_button_outside_mission_is_not_clicked(ctx: MagicMock, splash: np.ndarray) -> None:
    ctx.ctrl.screenshot.return_value = embed_template_in_screen(
        splash, Templates.GameUI.REWARD_COLLECT, 807, 166
    )
    with pytest.raises(NavigationError, match='未能确认任务页面'):
        MissionPage(ctx).collect_rewards()
    ctx.ctrl.click.assert_not_called()


def test_unchanged_list_is_not_a_success(ctx: MagicMock, ready: np.ndarray) -> None:
    ctx.ctrl.screenshot.return_value = ready
    assert MissionPage(ctx).collect_rewards() is False
    ctx.ctrl.click.assert_called_once()


def test_list_can_refresh_before_the_illustration_opens(
    ctx: MagicMock, ready: np.ndarray, mission: np.ndarray, splash: np.ndarray
) -> None:
    frames = chain([ready, mission], repeat(splash))
    ctx.ctrl.screenshot.side_effect = lambda: (
        next(frames) if ctx.ctrl.click.call_count < 2 else mission
    )
    assert MissionPage(ctx).collect_rewards() is True
    assert ctx.ctrl.click.call_args == call(0.5, 0.5)


def test_wait_for_delayed_confirmation_without_tapping_transitions(
    ctx: MagicMock,
    ready: np.ndarray,
    mission: np.ndarray,
    splash: np.ndarray,
) -> None:
    blank = np.full_like(mission, (20, 34, 56))
    other_page = embed_template_in_screen(splash, Templates.MainPage.MAIN, 655, 45)
    other_confirm = embed_template_in_screen(other_page, Templates.Confirm.CONFIRM_1, 540, 290)
    confirm = embed_template_in_screen(mission, Templates.Confirm.CONFIRM_1, 415, 335)
    transitions = [ready, ready, blank, blank, splash, 255 - splash, other_page, other_page]
    ctx.ctrl.screenshot.side_effect = chain(
        transitions, [other_confirm, confirm, confirm], repeat(mission)
    )
    assert MissionPage(ctx).collect_rewards() is True
    assert ctx.ctrl.click.call_count == 2
    assert ctx.ctrl.click.call_args.args == pytest.approx((0.5, 0.668), abs=0.005)


def test_stuck_popup_is_dismissed_only_once(
    ctx: MagicMock,
    ready: np.ndarray,
    splash: np.ndarray,
) -> None:
    ctx.ctrl.screenshot.side_effect = chain([ready], repeat(splash))
    with pytest.raises(NavigationError, match='未能返回任务页面'):
        MissionPage(ctx).collect_rewards()
    assert ctx.ctrl.click.call_count == 2
    assert ctx.ctrl.click.call_args == call(0.5, 0.5)


@pytest.mark.parametrize('remote_login', [False, True])
def test_error_prompt_is_not_a_reward(
    ctx: MagicMock, ready: np.ndarray, remote_login: bool
) -> None:
    error = Templates.Error.REMOTE_LOGIN if remote_login else Templates.Error.BAD_NETWORK_1
    prompt = embed_template_in_screen(ready // 3, error, 320, 220)
    prompt = embed_template_in_screen(prompt, Templates.Confirm.CONFIRM_1, 415, 335)
    ctx.ctrl.screenshot.side_effect = [ready, prompt]
    with pytest.raises(NavigationError, match='异地登录' if remote_login else '网络'):
        MissionPage(ctx).collect_rewards()
    ctx.ctrl.click.assert_called_once()


def test_stop_while_waiting_for_reward_does_not_click_again(
    ctx: MagicMock, ready: np.ndarray
) -> None:
    def stop(_seconds: float) -> None:
        ctx.stop_event.is_set.return_value = True

    ctx.ctrl.screenshot.return_value = ready
    ctx.stop_event.wait.side_effect = stop
    with pytest.raises(InterruptedError):
        MissionPage(ctx).collect_rewards()
    ctx.ctrl.click.assert_called_once()
    ctx.ctrl.screenshot.assert_called_once()
