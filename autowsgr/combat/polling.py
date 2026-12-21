"""地图移动和单点战开场的定时点击。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from autowsgr.combat.actions import (
    RESOURCE_CONFIRM_DELAY,
    SPEED_UP_INTERVAL,
    click_resource_confirm,
    click_speed_up,
    find_resource_confirm,
)


if TYPE_CHECKING:
    from collections.abc import Callable

    import numpy as np

    from autowsgr.emulator import AndroidController
    from autowsgr.emulator.frame import CapturedFrame
    from autowsgr.vision import ImageMatchDetail


class MovementPoll:
    """一次阶段等待的动作计划。单点战只加速，地图另外观察船位和资源弹窗。"""

    def __init__(
        self,
        device: AndroidController,
        *,
        track: Callable[[np.ndarray], None] | None = None,
    ) -> None:
        self._device = device
        self._track = track
        self._confirm: ImageMatchDetail | None = None
        self.next_action_at = time.monotonic() + SPEED_UP_INTERVAL

    def observe(self, frame: CapturedFrame, previous: CapturedFrame | None) -> None:
        """只在新帧上观察船位。换流后先取消旧画面的待发动作。"""
        if previous is not None and previous.stream_id != frame.stream_id:
            self._confirm = None
            self.next_action_at = time.monotonic() + SPEED_UP_INTERVAL
        if self._track is not None:
            self._track(frame.image)

    def unmatched(self, frame: CapturedFrame) -> None:
        """仅未命中决策页时检查弹窗，动画期间随新证据更新或取消点击。"""
        if self._track is None:
            return
        detail = find_resource_confirm(frame.image)
        if detail is not None:
            if self._confirm is None or self._confirm.center != detail.center:
                self.next_action_at = time.monotonic() + RESOURCE_CONFIRM_DELAY
        elif self._confirm is not None or self.next_action_at == float('inf'):
            self.next_action_at = time.monotonic() + SPEED_UP_INTERVAL
        self._confirm = detail

    def tick(self) -> None:
        """每次至多执行一个动作。确认后必须观察到新帧才恢复调度。"""
        if time.monotonic() < self.next_action_at:
            return
        if self._confirm is not None:
            click_resource_confirm(self._device, self._confirm)
            self._confirm = None
            self.next_action_at = float('inf')
        else:
            click_speed_up(self._device, wait_before=False)
            self.next_action_at = time.monotonic() + SPEED_UP_INTERVAL
