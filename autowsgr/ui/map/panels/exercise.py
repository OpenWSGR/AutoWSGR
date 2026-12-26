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
from typing import TYPE_CHECKING, Literal

import numpy as np

from autowsgr.infra.logger import get_logger
from autowsgr.types import PageName
from autowsgr.ui.map.base import BaseMapPage
from autowsgr.ui.map.data import (
    EXERCISE_CHALLENGE_BUTTONS,
    EXERCISE_CHALLENGE_PROBES,
    EXERCISE_CLICK_RIVAL_INFO,
    EXERCISE_CLICK_START_BATTLE,
    EXERCISE_CLOSE_INFO,
    EXERCISE_INFO_CHALLENGE,
    EXERCISE_INFO_HEADER,
    EXERCISE_INFO_RESULT,
    EXERCISE_SCROLL_LAYOUTS,
    EXERCISE_SCROLL_X,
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
)
from autowsgr.ui.utils.navigation import check_stop, has_blocking_dialog
from autowsgr.vision import PixelChecker


if TYPE_CHECKING:
    from autowsgr.emulator.frame import CapturedFrame


_log = get_logger('ui')
_is_exercise_list = make_tab_checker(TabbedPageType.MAP, PANEL_TO_INDEX[MapPanel.EXERCISE])


def _scroll_position(screen: np.ndarray) -> Literal['top', 'bottom', 'middle'] | None:
    """按细白滑块的完整跨度和露出的暗轨定位；单个灰点或白点不构成证据。"""
    h, w = screen.shape[:2]
    x = round(w * EXERCISE_SCROLL_X)
    radius = round(w * 6 / 960)
    scale = h / 720
    margin = round(5 * scale)
    y0 = round(58 * scale)
    strip = screen[:, x - radius : x + radius + 1]
    # 逐列找亮线，避免平均整条窄带淹没单像素滑块。多条、过宽或贴边均不可信。
    brightness = strip.min(axis=2)
    white = brightness[y0 : round(675 * scale)] >= 200
    columns = np.flatnonzero(white.sum(axis=0) > h * 0.5)
    if (
        not columns.size
        or columns[0] == 0
        or columns[-1] == 2 * radius
        or columns.size > w * 5 / 960
        or np.any(np.diff(columns) != 1)
    ):
        return None
    rows = np.flatnonzero(white[:, columns].any(axis=1)) + y0
    start, end = int(rows[0]), int(rows[-1]) + 1
    length = end - start
    top, bottom, expected = min(
        EXERCISE_SCROLL_LAYOUTS, key=lambda layout: abs(layout[2] * scale - length)
    )
    top, bottom = round(top * scale), round(bottom * scale)
    upper_gap = start - top
    lower_gap = bottom - end
    if (
        min(upper_gap, lower_gap) < -margin
        or abs(length - expected * scale) > margin
        or length - rows.size > margin
        # 抗锯齿边缘可较暗，但滑块主体仍应为白色。整体变暗时蓝钮可能已经失色。
        or np.median(brightness[rows][:, columns].max(axis=1)) < 220
    ):
        return None
    # 圆头和抗锯齿边缘不参与轨道取色。未覆盖段必须有暗轨，不能是空白或遮罩。
    exposed = np.concatenate(
        (strip[top + margin : start - margin], strip[end + margin : bottom - margin])
    )
    track = exposed[:, columns].mean(axis=2)
    background = exposed[:, [0, -1]].mean(axis=(1, 2))
    if not np.any(
        ((track >= 22) & (track <= 125) & (track > background[:, None] + 6)).mean(axis=0) >= 0.9
    ):
        return None
    _log.debug('[UI] 演习滑块上下留白: {} / {} px', upper_gap, lower_gap)
    if abs(upper_gap) <= margin and lower_gap > margin:
        return 'top'
    if abs(lower_gap) <= margin and upper_gap > margin:
        return 'bottom'
    return 'middle'


def _rows_aligned(screen: np.ndarray) -> bool:
    """挑战按钮可能全部消失；改看四张卡片的浅色右边缘和三处深色间隙。"""
    h, w = screen.shape[:2]
    edge = screen[:, int(w * 886 / 960) : int(w * 894 / 960)].mean(axis=(1, 2))
    return all(
        edge[round((y - 10) * h / 540) : round((y + 10) * h / 540)].mean() >= 180
        for y in (110, 220, 330, 440)
    ) and all(
        # 24 px 行间隙必须覆盖名义中心附近，不能只在宽窗口边缘露出一点。
        edge[round((y - 2) * h / 720) : round((y + 2) * h / 720)].min() < 130
        for y in (224, 372, 520)
    )


@dataclass(frozen=True)
class _ListView:
    frame: CapturedFrame
    buttons: tuple[bool, ...]
    deadline: float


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

    def _check_list_deadline(self, deadline: float, screen: np.ndarray) -> None:
        check_stop(self._ctx.stop_event)
        if time.monotonic() >= deadline:
            raise NavigationError('等待超时: 演习列表顶部或列表底部未确认', screen=screen)

    def _exercise_scroll_to(self, *, bottom: bool, top: _ListView | None = None) -> _ListView:
        """最多滑动一次，连续两帧确认端点、行对齐和按钮；整轮扫描不可跨流。"""
        stop = self._ctx.stop_event
        target = 'bottom' if bottom else 'top'
        started = time.monotonic()
        deadline = started + DEFAULT_NAV_CONFIG.timeout
        # 连续扫描时可用刚确认的顶帧发起滑动，但缓存不能再充当第二份证据。
        not_before = (
            started
            if top is None
            else max(top.frame.captured_at, started - DEFAULT_NAV_CONFIG.interval)
        )
        previous = None
        confirmed = None
        swiped = False
        while True:
            check_stop(stop)
            frame = self._ctrl.capture_frame()
            screen = frame.image
            self._check_list_deadline(deadline, screen)
            if (previous is not None and frame.stream_id != previous.stream_id) or (
                top is not None and frame.stream_id != top.frame.stream_id
            ):
                raise NavigationError('演习列表视频流已切换', screen=screen)
            if frame.captured_at < not_before or not frame.is_newer_than(
                previous, allow_static=True
            ):
                stop.wait(DEFAULT_NAV_CONFIG.interval)
                continue
            previous = frame
            if (
                not _is_exercise_list(screen)
                or PixelChecker.check_signature(screen, EXERCISE_INFO_HEADER)
                or has_blocking_dialog(screen)
            ):
                raise NavigationError('未确认演习列表，停止选择对手', screen=screen)
            position = _scroll_position(screen)
            if not swiped and position is not None and position != target:
                if (
                    top is not None
                    and position == 'top'
                    and self._read_buttons(screen) != top.buttons
                ):
                    raise NavigationError('演习列表滑动前状态变化', screen=screen)
                self._check_list_deadline(deadline, screen)
                self._ctrl.swipe(*(EXERCISE_SWIPE_TO_BOTTOM if bottom else EXERCISE_SWIPE_TO_TOP))
                swiped = True
                confirmed = None
                not_before = time.monotonic()
                stop.wait(EXERCISE_SWIPE_DELAY)
                deadline = time.monotonic() + DEFAULT_NAV_CONFIG.timeout
                continue

            buttons = self._read_buttons(screen) if position == target else None
            if buttons is not None and confirmed is not None:
                if buttons != confirmed:
                    raise NavigationError('演习列表按钮状态变化', screen=screen)
                self._check_list_deadline(deadline, screen)
                return _ListView(frame, buttons, deadline)
            confirmed = buttons
            stop.wait(DEFAULT_NAV_CONFIG.interval)

    def _read_buttons(self, screen: np.ndarray) -> tuple[bool, ...] | None:
        if not _rows_aligned(screen):
            return None
        return tuple(self._check_challenge_at(screen, i) for i in range(4))

    def _check_challenge_at(self, screen: np.ndarray, slot: int) -> bool:
        """检测第 ``slot`` (0-3) 个可见位置的蓝色挑战按钮。"""
        match = PixelChecker.check_signature(
            screen, EXERCISE_CHALLENGE_BUTTONS[slot], with_details=True
        )
        # 单侧可能是蓝色评级；左右都有蓝色却不足三点时不能据此判为已挑战。
        if not match and len({d.rule.x for d in match.details if d.matched}) == 2:
            raise NavigationError('演习列表挑战按钮不完整', screen=screen)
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
        4. 确认重叠的对手 2-4 状态不变，读取第 4 个位置 (对手 5)。

        Returns
        -------
        ExerciseRivalStatus
            5 个对手的可挑战状态。
        """
        top = self._exercise_scroll_to(bottom=False)
        bottom = self._exercise_scroll_to(bottom=True, top=top)
        if top.buttons[1:] != bottom.buttons[:3]:
            raise NavigationError('演习列表上下屏对手状态不一致', screen=bottom.frame.image)
        status = ExerciseRivalStatus([*top.buttons, bottom.buttons[3]])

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

        view = self._exercise_scroll_to(bottom=rival_index == 5)
        slot = min(rival_index, 4) - 1
        if not view.buttons[slot]:
            _log.info('[UI] 对手 {} 未检测到挑战按钮，跳过', rival_index)
            return False

        stop = self._ctx.stop_event
        self._check_list_deadline(view.deadline, view.frame.image)
        self._ctrl.click(*EXERCISE_CHALLENGE_PROBES[slot])
        deadline = time.monotonic() + DEFAULT_NAV_CONFIG.timeout
        while True:
            check_stop(stop)
            screen = self._ctrl.screenshot()
            check_stop(stop)
            available = _can_challenge_in_details(screen)
            if time.monotonic() >= deadline:
                if available is None and _is_exercise_list(screen):
                    raise ExerciseSelectionTimeoutError(f'选择对手 {rival_index} 后仍在演习列表')
                raise NavigationError(f'无法确认演习对手 {rival_index} 的详情', screen=screen)
            if available is not None:
                break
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
