"""任务页面 UI 控制器。

使用方式::

    from autowsgr.ui.mission_page import MissionPage, MissionPanel

    page = MissionPage(ctx)
    page.go_back()

    # 切换到周常标签
    page.switch_panel(MissionPanel.WEEKLY)

    # 任务识别
    missions = page.recognize_missions(screen)
    for m in missions:
        print(m.name, m.progress, m.claimable)
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from autowsgr.image_resources import Templates
from autowsgr.infra.logger import get_logger
from autowsgr.types import PageName
from autowsgr.ui.mission_page.data import (
    CLICK_BACK,
    CLICK_CONFIRM_CENTER,
    CLICK_PANEL,
    PANEL_LIST,
    PANEL_SWITCH_DELAY,
    MissionPanel,
    get_all_mission_names,
)
from autowsgr.ui.mission_page.recognition import (
    find_button_rows,
    is_stable_reward_image,
    recognize_row,
)
from autowsgr.ui.page import get_current_page
from autowsgr.ui.tabbed_page import TabbedPageType, check_tabbed_page, get_active_tab_index
from autowsgr.ui.utils import NavigationError, click_and_wait_for_page
from autowsgr.ui.utils.navigation import check_stop
from autowsgr.vision import ImageChecker, PageMatch


if TYPE_CHECKING:
    import numpy as np

    from autowsgr.context import GameContext
    from autowsgr.ui.mission_page.data import MissionInfo
    from autowsgr.vision import ImageTemplate


_log = get_logger('ui')

_REWARD_TIMEOUT = 5.0
"""每次领奖交互后等待画面响应的最长时间（秒）。"""


class MissionPage:
    """任务页面控制器。

    Parameters
    ----------
    ctx:
        游戏上下文实例。
    """

    def __init__(self, ctx: GameContext) -> None:
        self._ctx = ctx
        self._ctrl = ctx.ctrl

    # ── 页面识别 ──────────────────────────────────────────────────────────

    @staticmethod
    def is_current_page(screen: np.ndarray) -> PageMatch:
        """判断截图是否为任务页面 (返回带覆盖度分数的 PageMatch)。"""
        return check_tabbed_page(screen, TabbedPageType.MISSION)

    # ── 面板切换 ──────────────────────────────────────────────────────────

    def switch_panel(self, panel: MissionPanel) -> None:
        """切换到指定子标签 (日常/周常)。

        Parameters
        ----------
        panel:
            目标面板。
        """
        _log.info('[UI] 任务页面: 切换到 {}', panel.value)
        self._ctrl.click(*CLICK_PANEL[panel])
        time.sleep(PANEL_SWITCH_DELAY)

    # ── 回退 ──────────────────────────────────────────────────────────────

    def go_back(self) -> None:
        """点击回退按钮, 返回主页面。

        Raises
        ------
        NavigationError
            超时仍在任务页面。
        """
        from autowsgr.ui.main_page import MainPage

        _log.info('[UI] 任务页面 -> 返回主页面')
        click_and_wait_for_page(
            self._ctrl,
            click_coord=CLICK_BACK,
            checker=MainPage.is_current_page,
            source=PageName.MISSION,
            target=PageName.MAIN,
        )

    # ── 奖励收取 ─────────────────────────────────────────────────────────

    def dismiss_reward_popup(self) -> None:
        """点击屏幕中央, 关闭领取奖励后的弹窗。"""
        _log.info('[UI] 任务页面 -> 关闭奖励弹窗')
        self._ctrl.click(*CLICK_CONFIRM_CENTER)

    def _finish_reward(self, button: ImageTemplate) -> bool:
        """处理可选的确认框和无按钮的插画，回到任务页才算领取完成。"""
        stop = self._ctx.stop_event
        deadline = time.monotonic() + _REWARD_TIMEOUT
        confirmed = dismissed = False
        was_complete = False
        previous: np.ndarray | None = None
        errors = [
            Templates.Error.BAD_NETWORK_1,
            Templates.Error.BAD_NETWORK_2,
            Templates.Error.NETWORK_RETRY,
            Templates.Error.REMOTE_LOGIN,
        ]
        while True:
            check_stop(stop)
            screen = self._ctrl.screenshot()
            check_stop(stop)
            if ImageChecker.template_exists(screen, errors):
                raise NavigationError('领取任务奖励时出现网络或异地登录提示', screen=screen)

            confirm = ImageChecker.find_any(screen, Templates.Confirm.all())
            on_mission = confirm is None and bool(self.is_current_page(screen))
            # 旧帧仍有领取按钮，列表刷新后也可能短暂露出一帧再弹出插画。
            complete = on_mission and (
                confirmed or dismissed or not ImageChecker.template_exists(screen, button)
            )
            if complete and was_complete:
                return True
            was_complete = complete

            if confirm is not None or on_mission:
                previous = None
                # 通用确认按钮也可能出现在母港等其他页面，不能借此确认无关操作。
                if (
                    confirm is not None
                    and not confirmed
                    and get_current_page(screen) in (None, PageName.MISSION)
                ):
                    check_stop(stop)
                    self._ctrl.click(*confirm.center)
                    confirmed = True
                    deadline = time.monotonic() + _REWARD_TIMEOUT
            elif not dismissed:
                # 插画没有固定图案或确认按钮。等过场结束，排除其他页面后只点一次。
                if (
                    is_stable_reward_image(previous, screen)
                    and not ImageChecker.template_exists(screen, button)
                    and get_current_page(screen) is None
                ):
                    check_stop(stop)
                    self.dismiss_reward_popup()
                    dismissed = True
                    deadline = time.monotonic() + _REWARD_TIMEOUT
                else:
                    previous = screen.copy()

            if time.monotonic() >= deadline:
                if on_mission:
                    return False
                raise NavigationError('领取任务奖励后未能返回任务页面', screen=screen)
            stop.wait(0.3)

    def collect_rewards(self) -> bool:
        """在任务页面收取奖励。

        必须已在任务页面。依次尝试一键领取和单个领取。

        Returns
        -------
        bool
            是否成功领取了奖励。

        Raises
        ------
        NavigationError
            领奖遇到错误提示或奖励画面未能关闭。
        """
        stop = self._ctx.stop_event
        check_stop(stop)
        screen = self._ctrl.screenshot()
        if not self.is_current_page(screen):
            raise NavigationError('领取任务奖励前未能确认任务页面', screen=screen)
        for button in (Templates.GameUI.REWARD_COLLECT_ALL, Templates.GameUI.REWARD_COLLECT):
            detail = ImageChecker.find_template(screen, button)
            if detail is not None:
                check_stop(stop)
                self._ctrl.click(*detail.center)
                stop.wait(0.5)
                return self._finish_reward(button)

        return False

    # ── 任务识别 ──────────────────────────────────────────────────────────

    def recognize_missions(self, screen: np.ndarray) -> list[MissionInfo]:
        """识别截图中可见的任务列表 (单帧, 不滚动)。

        Parameters
        ----------
        screen:
            任务页面截图 (HxWx3, RGB)。

        Returns
        -------
        list[MissionInfo]
            可见任务列表, 按从上到下排列。
        """
        rows = find_button_rows(screen)
        if not rows:
            _log.debug('[UI] 任务页面: 未检测到按钮行')
            return []

        index = get_active_tab_index(screen)
        candidates = get_all_mission_names(PANEL_LIST[index]) if index is not None else []
        missions: list[MissionInfo] = []
        for anchor_y, btn_type in rows:
            assert self._ctx.ocr is not None
            info = recognize_row(screen, anchor_y, btn_type, self._ctx.ocr, candidates)
            if info is None:
                _log.debug('[UI] 任务识别: 跳过无效行 (anchor_y={:.3f})', anchor_y)
                continue
            _log.debug(
                '[UI] 任务识别: {} (raw={!r}, progress={}%, claimable={})',
                info.name,
                info.raw_text,
                info.progress,
                info.claimable,
            )
            missions.append(info)
        return missions

    def recognize_all_missions(
        self,
        panel: MissionPanel = MissionPanel.DAILY,
        max_scrolls: int = 6,
    ) -> list[MissionInfo]:
        """识别指定子标签下的全部任务 (含自动滚动)。

        Parameters
        ----------
        panel:
            子标签: ``MissionPanel.DAILY`` 或 ``MissionPanel.WEEKLY``。
        max_scrolls:
            最大滚动次数。

        Returns
        -------
        list[MissionInfo]
            全部任务列表。
        """
        self.switch_panel(panel)

        all_missions: list[MissionInfo] = []
        seen_names: set[str] = set()

        for _scroll in range(max_scrolls + 1):
            screen = self._ctrl.screenshot()
            visible = self.recognize_missions(screen)
            new_count = 0
            for m in visible:
                if m.name not in seen_names:
                    seen_names.add(m.name)
                    all_missions.append(m)
                    new_count += 1
            if new_count == 0:
                _log.debug('[UI] 任务识别: 无新任务, 停止滚动 (第 {} 次)', _scroll)
                break
            # 向下滑动
            self._ctrl.swipe(0.5, 0.7, 0.5, 0.45, duration=0.75)
            time.sleep(0.5)

        _log.info('[UI] 任务识别完成: {} 条 (panel={})', len(all_missions), panel.value)
        return all_missions
