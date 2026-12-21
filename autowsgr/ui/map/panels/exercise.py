"""演习面板 Mixin — 对手检测 / 选择 / 战斗 / 刷新 / 阵容识别。

参考 legacy ``get_exercise_stats()`` 和 ``NormalExerciseInfo._make_decision()``
重构为新架构下的独立 Mixin。

演习面板共有 **5 个对手**，屏幕一次显示 4 个:
- 上滑至顶部 (``up``): 显示对手 1-4，对手 5 需要下滑才可见。
- 下滑至底部 (``down``): 显示对手 2-5，对手 1 需要上滑才可见。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from autowsgr.infra.logger import get_logger
from autowsgr.types import PageName
from autowsgr.ui.map.base import BaseMapPage
from autowsgr.ui.map.data import (
    EXERCISE_ARROW_DOWN_PROBE,
    EXERCISE_ARROW_GRAY,
    EXERCISE_ARROW_TOLERANCE,
    EXERCISE_ARROW_UP_PROBE,
    EXERCISE_CHALLENGE_BUTTONS,
    EXERCISE_CHALLENGE_PROBES,
    EXERCISE_CLICK_RIVAL_INFO,
    EXERCISE_CLICK_START_BATTLE,
    EXERCISE_CLOSE_INFO,
    EXERCISE_INFO_CHALLENGE,
    EXERCISE_INFO_HEADER,
    EXERCISE_INFO_RESULT,
    EXERCISE_SWIPE_DELAY,
    EXERCISE_SWIPE_TO_BOTTOM,
    EXERCISE_SWIPE_TO_TOP,
    PANEL_TO_INDEX,
    MapPanel,
)
from autowsgr.ui.tabbed_page import TabbedPageType, make_tab_checker
from autowsgr.ui.utils import (
    DEFAULT_NAV_CONFIG,
    NavigationError,
    click_and_wait_for_page,
    wait_for_page,
)
from autowsgr.ui.utils.navigation import check_stop
from autowsgr.vision import PixelChecker


if TYPE_CHECKING:
    import numpy as np


_log = get_logger('ui')
_is_exercise_list = make_tab_checker(TabbedPageType.MAP, PANEL_TO_INDEX[MapPanel.EXERCISE])


class ExerciseSelectionTimeoutError(NavigationError):
    """点击后仍在演习列表，可以尝试其他对手，但不能据此判定次数已用完。"""


def _can_challenge_in_details(screen: np.ndarray) -> bool | None:
    """True 表示有挑战按钮，False 表示已有结果，None 表示尚未确认详情。"""
    if not PixelChecker.check_signature(screen, EXERCISE_INFO_HEADER):
        return None
    if PixelChecker.check_signature(screen, EXERCISE_INFO_RESULT):
        return False
    if PixelChecker.check_signature(screen, EXERCISE_INFO_CHALLENGE):
        return True
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# 数据结构
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class ExerciseRivalStatus:
    """五个演习对手的挑战状态。

    Attributes
    ----------
    rivals:
        长度为 5 的列表, ``True`` = 可挑战 (蓝色按钮), ``False`` = 未检测到挑战按钮。
        索引 0-4 对应对手 1-5。
    """

    rivals: list[bool] = field(default_factory=lambda: [False] * 5)

    @property
    def challengeable_count(self) -> int:
        """可挑战的对手数量。"""
        return sum(self.rivals)

    def first_challengeable(self) -> int | None:
        """返回第一个可挑战对手的序号 (1-based)，无则返回 ``None``。"""
        for i, ok in enumerate(self.rivals):
            if ok:
                return i + 1
        return None

    def __repr__(self) -> str:
        tags = ['Y' if ok else 'N' for ok in self.rivals]
        return f'ExerciseRivalStatus([{", ".join(tags)}])'


# ═══════════════════════════════════════════════════════════════════════════════
# Mixin
# ═══════════════════════════════════════════════════════════════════════════════


class ExercisePanelMixin(BaseMapPage):
    """Mixin: 演习面板操作 — 对手状态检测 / 选择 / 战斗入口 / 刷新 / 阵容识别。

    所有方法假设调用前已处于演习面板 (:attr:`MapPanel.EXERCISE`)。
    """

    # ═══════════════════════════════════════════════════════════════════════
    # 内部辅助 — 列表滚动
    # ═══════════════════════════════════════════════════════════════════════

    def _exercise_is_at_top(self, screen: np.ndarray) -> bool:
        """检测演习列表是否已在顶部 (上箭头变灰)。"""
        return PixelChecker.check_pixel(
            screen,
            *EXERCISE_ARROW_UP_PROBE,
            EXERCISE_ARROW_GRAY,
            EXERCISE_ARROW_TOLERANCE,
        )

    def _exercise_is_at_bottom(self, screen: np.ndarray) -> bool:
        """检测演习列表是否已在底部 (下箭头变灰)。"""
        return PixelChecker.check_pixel(
            screen,
            *EXERCISE_ARROW_DOWN_PROBE,
            EXERCISE_ARROW_GRAY,
            EXERCISE_ARROW_TOLERANCE,
        )

    def _exercise_scroll_to(self, screen: np.ndarray, *, bottom: bool) -> np.ndarray:
        """确认滚动位置后再读按钮，避免混用对手 4、5 的同一可见位置。"""

        def at_target(frame: np.ndarray) -> bool:
            top = self._exercise_is_at_top(frame)
            end = self._exercise_is_at_bottom(frame)
            return top != end and end == bottom

        check_stop(self._ctx.stop_event)
        if not _is_exercise_list(screen):
            raise NavigationError('未确认演习列表，停止选择对手', screen=screen)
        if at_target(screen):
            return screen
        self._ctrl.swipe(*(EXERCISE_SWIPE_TO_BOTTOM if bottom else EXERCISE_SWIPE_TO_TOP))
        self._ctx.stop_event.wait(EXERCISE_SWIPE_DELAY)
        return wait_for_page(
            self._ctrl,
            checker=lambda frame: at_target(frame) and _is_exercise_list(frame),
            source='演习列表',
            target='列表底部' if bottom else '列表顶部',
            candidates={PageName.MAP},
            stop_event=self._ctx.stop_event,
        )

    def _check_challenge_at(self, screen: np.ndarray, slot: int) -> bool:
        """检测第 ``slot`` (0-3) 个可见位置的蓝色挑战按钮。"""
        match = PixelChecker.check_signature(screen, EXERCISE_CHALLENGE_BUTTONS[slot])
        _log.debug(
            '[UI] 演习位置 {}: 挑战按钮命中 {}/{}', slot + 1, match.matched_count, match.total_count
        )
        return match.matched

    # ═══════════════════════════════════════════════════════════════════════
    # 查询 — 对手挑战状态
    # ═══════════════════════════════════════════════════════════════════════

    def get_exercise_rival_status(self) -> ExerciseRivalStatus:
        """检测所有 5 个演习对手的挑战状态。

        **流程** (参考 legacy ``get_exercise_stats``):
        1. 上滑确保列表在顶部。
        2. 截图，检测屏幕 4 个位置 (对手 1-4)。
        3. 下滑到底部。
        4. 截图，检测屏幕第 4 个位置 (此时为对手 5)。

        Returns
        -------
        ExerciseRivalStatus
            5 个对手的可挑战状态。
        """
        status = ExerciseRivalStatus()

        # 1. 确保在顶部
        screen = self._exercise_scroll_to(self._ctrl.screenshot(), bottom=False)

        # 2. 读取对手 1-4
        for i in range(4):
            status.rivals[i] = self._check_challenge_at(screen, i)

        _log.debug(
            '[UI] 演习对手 1-4 状态: {}',
            ['Y' if s else 'N' for s in status.rivals[:4]],
        )

        # 3. 下滑到底部
        screen = self._exercise_scroll_to(screen, bottom=True)

        # 4. 读取对手 5 (此时在第 4 个可见位置)
        status.rivals[4] = self._check_challenge_at(screen, 3)

        _log.info('[UI] 演习对手状态: {}', status)
        return status

    # ═══════════════════════════════════════════════════════════════════════
    # 操作 — 选择指定对手
    # ═══════════════════════════════════════════════════════════════════════

    def select_exercise_rival(self, rival_index: int) -> bool:
        """选择对手 (1-5)，只有详情中可以挑战时才返回 True。

        对手已不可挑战时留在列表并返回 False。无法确认页面时抛出 NavigationError。
        """
        if not 1 <= rival_index <= 5:
            raise ValueError(f'对手序号必须为 1-5，收到: {rival_index}')

        _log.info('[UI] 演习 → 选择第 {} 个对手', rival_index)

        screen = self._exercise_scroll_to(self._ctrl.screenshot(), bottom=rival_index == 5)
        slot = min(rival_index, 4) - 1
        if not self._check_challenge_at(screen, slot):
            _log.info('[UI] 对手 {} 未检测到挑战按钮，跳过', rival_index)
            return False

        stop = self._ctx.stop_event
        check_stop(stop)
        self._ctrl.click(*EXERCISE_CHALLENGE_PROBES[slot])
        deadline = time.monotonic() + DEFAULT_NAV_CONFIG.timeout
        while True:
            check_stop(stop)
            screen = self._ctrl.screenshot()
            check_stop(stop)
            available = _can_challenge_in_details(screen)
            if available is not None:
                break
            if time.monotonic() >= deadline:
                if _is_exercise_list(screen):
                    raise ExerciseSelectionTimeoutError(f'选择对手 {rival_index} 后仍在演习列表')
                raise NavigationError(f'无法确认演习对手 {rival_index} 的详情', screen=screen)
            stop.wait(0.25)

        if not available:
            _log.info('[UI] 对手 {} 已有挑战结果，关闭详情并跳过', rival_index)
            click_and_wait_for_page(
                self._ctrl,
                click_coord=EXERCISE_CLOSE_INFO,
                checker=_is_exercise_list,
                source='演习-挑战结果',
                target='演习列表',
                candidates={PageName.MAP},
                stop_event=stop,
            )
        return available

    # ═══════════════════════════════════════════════════════════════════════
    # 操作 — 选择对手后进入战斗
    # ═══════════════════════════════════════════════════════════════════════

    def enter_exercise_battle(self) -> None:
        """在「对手舰队详情」页面点击挑战，进入出征准备页。

        在调用此方法前，应先通过 :meth:`select_exercise_rival` 选择对手。

        Raises
        ------
        NavigationError
            没有确认挑战按钮或超时未到达出征准备页面。
        """
        from autowsgr.ui.battle.preparation import BattlePreparationPage

        screen = self._ctrl.screenshot()
        if not _can_challenge_in_details(screen):
            raise NavigationError('对手舰队详情中未确认挑战按钮', screen=screen)
        _log.info('[UI] 演习 → 挑战 (对手舰队详情 → 出征准备)')
        click_and_wait_for_page(
            self._ctrl,
            click_coord=EXERCISE_CLICK_START_BATTLE,
            checker=BattlePreparationPage.is_current_page,
            retry_if=lambda s: _can_challenge_in_details(s) is True,
            source='演习-对手信息',
            target=PageName.BATTLE_PREP,
            stop_event=self._ctx.stop_event,
        )

    # ═══════════════════════════════════════════════════════════════════════
    # 操作 — 在对手信息页刷新阵容
    # ═══════════════════════════════════════════════════════════════════════

    def refresh_rival_in_info_page(self) -> None:
        """在「对手信息」页面点击刷新按钮，更换当前对手的阵容。

        参考 legacy: ``timer.click(665, 400, delay=0.75)``。
        """
        _log.info('[UI] 演习 → 刷新对手阵容 (对手信息页)')
        self._ctrl.click(*EXERCISE_CLICK_RIVAL_INFO)
        time.sleep(0.75)

    # ═══════════════════════════════════════════════════════════════════════
    # 查询 — 识别对手阵容 (预留接口)
    # ═══════════════════════════════════════════════════════════════════════

    def recognize_rival_formation(self) -> list[str] | None:
        """识别当前「对手信息」页面的对手阵容。

        .. note::
            此接口为预留，实际 OCR 识别逻辑将在后续版本实现。
            目前仅截图并返回 ``None``。

        Returns
        -------
        list[str] | None
            对手舰船类型列表 (如 ``["DD", "CL", "CA", "BB", "CV", "SS"]``)，
            识别失败返回 ``None``。
        """
        screen = self._ctrl.screenshot()
        _log.debug('[UI] 演习 → 识别对手阵容 (预留接口, 尚未实现)')
        # TODO: 实现 OCR 识别对手阵容
        # 参考 legacy get_enemy_condition() — 裁切 TYPE_SCAN_AREA[0] 区域进行文字识别
        _ = screen
        return None

    # ═══════════════════════════════════════════════════════════════════════
    # 组合操作 — 选择并进入战斗
    # ═══════════════════════════════════════════════════════════════════════

    def challenge_rival(self, rival_index: int) -> bool:
        """选择对手并进入出征准备页。跳过该对手时返回 False。"""
        if not self.select_exercise_rival(rival_index):
            return False
        self.enter_exercise_battle()
        return True
