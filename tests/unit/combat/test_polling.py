"""可控时钟下验证加速时序、识别去重和过期操作。"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.combat.actions import Coords
from autowsgr.combat.polling import MovementPoll
from autowsgr.combat.recognizer import (
    CombatRecognitionTimeoutError,
    CombatRecognizer,
    CombatStopRequestedError,
)
from autowsgr.combat.state import CombatPhase
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.vision import ImageMatchDetail


class _Stream:
    def __init__(self, times: list[float]) -> None:
        self.now = 0.0
        self.frames = [
            CapturedFrame(np.full((2, 2, 3), i, dtype=np.uint8), i, t, 1)
            for i, t in enumerate(times)
        ]
        self.ctx = MagicMock()
        self.ctx.stop_event.is_set.return_value = False
        self.ctx.ctrl.capture_frame.side_effect = self.capture
        self.ctx.ctrl.wait_for_new_frame.side_effect = self.wait
        self.clicks: list[float] = []
        self.ctx.ctrl.click.side_effect = lambda *_a, **_kw: self.clicks.append(self.now)
        self.recognizer = CombatRecognizer(self.ctx)

    def capture(self) -> CapturedFrame:
        return next(f for f in reversed(self.frames) if f.captured_at <= self.now)

    def wait(
        self, after: CapturedFrame, *, timeout: float, stop_event: object
    ) -> CapturedFrame | None:
        assert stop_event is self.ctx.stop_event
        deadline = self.now + timeout
        for frame in self.frames:
            if frame.captured_at > after.captured_at and frame.captured_at <= deadline:
                self.now = max(self.now, frame.captured_at)
                return self.capture()
        self.now = deadline
        return None

    def run(
        self,
        *,
        confirm: ImageMatchDetail | None = None,
        buttons: list[ImageMatchDetail | None] | None = None,
    ) -> None:
        seen = MagicMock()
        with (
            patch('time.monotonic', side_effect=lambda: self.now),
            patch(
                'autowsgr.combat.polling.find_resource_confirm',
                return_value=confirm,
                side_effect=buttons,
            ),
            patch.object(
                self.recognizer,
                '_match_phase',
                side_effect=lambda image, _: image is self.frames[-1].image,
            ) as match,
        ):
            result = self.recognizer.wait_for_phase(
                [CombatPhase.FORMATION], movement=MovementPoll(self.ctx.ctrl, track=seen)
            )
        assert result is CombatPhase.FORMATION
        assert self.recognizer.last_match is self.frames[-1]
        assert match.call_count == seen.call_count == len(self.frames)


@pytest.mark.parametrize('fps', [0, 15, 30, 60])
def test_speed_is_independent_of_frame_rate_and_stops_on_landing(fps: int) -> None:
    # 0.2 秒同时到达下一次加速时刻与决策帧，决策优先。
    stream = _Stream([i / fps for i in range(fps // 5)] + [0.2] if fps else [0.0, 0.2])
    stream.run()
    assert stream.clicks == pytest.approx([0.05, 0.1, 0.15])
    assert all(c.args == Coords.SPEED_UP_NORMAL for c in stream.ctx.ctrl.click.call_args_list)


def test_slow_click_never_catches_up_with_burst() -> None:
    stream = _Stream([0.0, 0.32])

    def click(*_args: object, **_kwargs: object) -> None:
        stream.clicks.append(stream.now)
        stream.now += 0.12

    stream.ctx.ctrl.click.side_effect = click
    stream.run()
    assert stream.clicks == pytest.approx([0.05, 0.22])


def _button() -> ImageMatchDetail:
    return ImageMatchDetail('confirm', 0.92, (0.5, 0.5), (0.4, 0.4), (0.6, 0.6))


def test_static_resource_has_exactly_one_click() -> None:
    stream = _Stream([0.0, 0.1, 0.7])
    stream.run(confirm=_button())
    stream.ctx.ctrl.click.assert_called_once_with(0.5, 0.5, delay=False)
    assert stream.clicks == pytest.approx([0.25])


def test_decision_at_confirmation_time_cancels_click() -> None:
    stream = _Stream([0.0, 0.2, 0.25])
    stream.run(confirm=_button())
    stream.ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize('switch', [False, True])
def test_disappearance_and_new_stream_cancel_pending_confirmation(switch: bool) -> None:
    stream = _Stream([0.0, 0.24, 0.28])
    if switch:
        stream.frames[1:] = [replace(frame, stream_id=2) for frame in stream.frames[1:]]
    stream.run(buttons=[_button(), _button() if switch else None])
    stream.ctx.ctrl.click.assert_not_called()


def test_stream_switch_at_acceleration_time_discards_old_action() -> None:
    stream = _Stream([0.0, 0.05, 0.08])
    stream.frames[1:] = [replace(frame, stream_id=2) for frame in stream.frames[1:]]
    stream.run()
    stream.ctx.ctrl.click.assert_not_called()


def test_stop_while_confirm_pending_suppresses_every_action() -> None:
    stream = _Stream([0.0, 5.0])

    def stop(*_a: object, **_kw: object) -> None:
        stream.ctx.stop_event.is_set.return_value = True

    stream.ctx.ctrl.wait_for_new_frame.side_effect = stop
    with pytest.raises(CombatStopRequestedError):
        stream.run(confirm=_button())
    stream.ctx.ctrl.click.assert_not_called()


def test_still_frame_never_extends_phase_timeout() -> None:
    stream = _Stream([0.0, 5.0])
    with (
        patch('time.monotonic', side_effect=lambda: stream.now),
        patch.object(stream.recognizer, '_match_phase', return_value=False) as match,
        pytest.raises(CombatRecognitionTimeoutError, match='DOCK_FULL'),
    ):
        stream.recognizer.wait_for_phase(
            [CombatPhase.DOCK_FULL], movement=MovementPoll(stream.ctx.ctrl)
        )
    match.assert_called_once()
    assert stream.now == pytest.approx(3.0)
    assert stream.clicks[-1] < 3.0


def test_legacy_callback_runs_on_each_read_but_match_is_deduplicated() -> None:
    stream = _Stream([0.0, 1.0, 2.0])
    stream.ctx.ctrl.capture_frame.side_effect = [stream.frames[i] for i in (0, 0, 0, 1, 1, 2)]
    poll = MagicMock()
    with patch.object(stream.recognizer, '_match_phase', side_effect=[False, False, True]) as match:
        stream.recognizer.wait_for_phase([CombatPhase.FORMATION], poll_action=poll)
    assert match.call_count == 3
    assert poll.call_count == 6
    assert stream.recognizer.last_match is stream.frames[-1]
