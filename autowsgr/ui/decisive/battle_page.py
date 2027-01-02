"""决战总览页 UI 控制器。

对应游戏 **决战地图总览页** — 从地图页「决战」面板进入。

使用方式::

    from autowsgr.ui.decisive import DecisiveBattlePage

    page = DecisiveBattlePage(ctrl, ocr=ocr)
    stage = page.recognize_stage(screen, chapter=6)
    page.enter_map()
    page.go_back()
"""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from autowsgr.image_resources import Templates
from autowsgr.infra.logger import get_logger
from autowsgr.types import DecisiveEntryStatus, PageName
from autowsgr.ui.decisive.overlay import ENTRY_STATUS_ROI
from autowsgr.ui.utils import click_and_wait_for_page
from autowsgr.ui.utils.navigation import NavConfig, check_stop, wait_for_page
from autowsgr.vision import (
    Color,
    ImageChecker,
    MatchStrategy,
    OCREngine,
    PageMatch,
    PixelChecker,
    PixelRule,
    PixelSignature,
)


if TYPE_CHECKING:
    import numpy as np

    from autowsgr.context import GameContext
    from autowsgr.vision.image_template import ImageMatchDetail


_log = get_logger('ui.decisive')


class ResetConfirmationTimeoutError(TimeoutError):
    """已提交重置，但还未看到第一小关。重试时只能核实存档。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 页面识别签名
# ═══════════════════════════════════════════════════════════════════════════════

PAGE_SIGNATURE = PixelSignature(
    name=PageName.DECISIVE_BATTLE,
    strategy=MatchStrategy.ALL,
    rules=[
        PixelRule.of(0.8016, 0.8458, (20, 44, 78), tolerance=30.0),
        PixelRule.of(0.9695, 0.8500, (15, 31, 56), tolerance=30.0),
        PixelRule.of(0.7641, 0.8611, (22, 46, 84), tolerance=30.0),
        PixelRule.of(0.0453, 0.0667, (38, 39, 43), tolerance=30.0),
    ],
)
"""决战页面像素签名。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 坐标常量 (相对坐标 0.0-1.0, 参考分辨率 960x540)
# ═══════════════════════════════════════════════════════════════════════════════

CLICK_BACK: tuple[float, float] = (0.022, 0.058)
"""左上角回退按钮 ◁ — 直接返回主页面。"""

CLICK_PREV_CHAPTER: tuple[float, float] = (788 / 960, 507 / 540)
"""向前一章 ◁ (如 Ex-6 → Ex-5)。"""

CLICK_NEXT_CHAPTER: tuple[float, float] = (900 / 960, 507 / 540)
"""向后一章 ▷ (如 Ex-5 → Ex-6)。"""

CLICK_ENTER_MAP: tuple[float, float] = (500 / 960, 500 / 540)
"""点击页面中央进入当前章节地图。

旧代码: ``timer.click(500, 500)``。
"""

CLICK_RESET_CHAPTER: tuple[float, float] = (0.5, 0.925)
"""点击"重置关卡"按钮（总览页底部）。"""

CHAPTER_NUM_AREA: tuple[float, float, float, float] = (0.818, 0.810, 0.875, 0.867)
"""章节编号 OCR 裁切区域 (x1, y1, x2, y2)。"""

# ── 磁盘购买 ──

CLICK_BUY_TICKET_OPEN: tuple[float, float] = (458 * 0.75 / 960, 665 * 0.75 / 540)
"""打开磁盘购买面板 (⊕ 按钮)。"""

CLICK_BUY_RESOURCE: dict[str, tuple[float, float]] = {
    'oil': (638 / 960, 184 / 540),
    'ammo': (638 / 960, 235 / 540),
    'steel': (638 / 960, 279 / 540),
    'aluminum': (638 / 960, 321 / 540),
}
"""磁盘购买面板中各资源类型的点击位置。"""

CLICK_BUY_CONFIRM: tuple[float, float] = (488 / 960, 405 / 540)
"""磁盘购买确认按钮。"""

# ── 其他常量 ──

_CHAPTER_SWITCH_DELAY: float = 0.8
"""章节切换动画延迟 (秒)。"""

_CHAPTER_NAV_MAX_ATTEMPTS: int = 8
"""章节导航最大尝试次数。"""

MAX_CHAPTER: int = 6
MIN_CHAPTER: int = 1

_RESET_CONFIRM_WAIT: float = 2.0
"""点击重置确认后等待动画播放的时间 (秒)，同时作为后续每次检测的间隔。"""

_RESET_STAGE_TIMEOUT: float = 10.0
"""等待重置后第一小关入口的总超时 (秒)。"""

# ── recognize_stage 检测点 ──

_STAGE_CHECK_POINTS: dict[int, list[tuple[float, float]]] = {
    # Ex-1 取各亮环右侧白色弧线的中心。第三环外沿的蓝光易被误判为未亮。
    1: [(524 / 1280, 288 / 720), (843 / 1280, 330 / 720), (1069 / 1280, 510 / 720)],
    2: [(0.4354, 0.3852), (0.5792, 0.6648), (0.8187, 0.5889)],
    3: [(0.4219, 0.6648), (0.6531, 0.3944), (0.8042, 0.7444)],
    4: [(0.381, 0.436), (0.596, 0.636), (0.778, 0.521)],
    5: [(0.418, 0.378), (0.760, 0.477), (0.550, 0.750)],
    6: [(0.606, 0.375), (0.532, 0.703), (0.862, 0.644)],
}
"""每章 3 个小关的像素检测点 (相对坐标)。

检测点接近白色 (250, 244, 253) 表示该小关入口已点亮，包含当前小关，不等于已通关。
"""

_STAGE_CHECK_COLOR: Color = Color.of(250, 244, 253)
"""小关入口点亮颜色 (近白色)。"""

_STAGE_CHECK_TOLERANCE: float = 30.0
"""颜色匹配容差。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 页面控制器
# ═══════════════════════════════════════════════════════════════════════════════


class DecisiveBattlePage:
    """决战总览页控制器。

    **状态查询** 为 ``staticmethod``，只需截图即可调用。
    **操作动作** 为实例方法，通过注入的控制器执行。

    Parameters
    ----------
    ctrl:
        Android 设备控制器实例。
    ocr:
        OCR 引擎实例 (可选，章节导航时需要)。
    """

    def __init__(
        self,
        ctx: GameContext,
        ocr: OCREngine | None = None,
    ) -> None:
        self._ctx = ctx
        self._ctrl = ctx.ctrl
        self._ocr = ocr or ctx.ocr

    # ── 页面识别 ──────────────────────────────────────────────────────────

    @staticmethod
    def is_current_page(screen: np.ndarray) -> PageMatch:
        """判断截图是否为决战总览页。

        用总览页独有的入口状态图标 (4 种: 无法出击 / 挑战中 / 已刷新 / 可重置,
        即 classic ``decisive_battle_image[3:7]``) 匹配, 命中任一即认定在总览页。
        这些图标只在总览页出现 — 全截图交叉验证其他页置信度 < 0.7, 不误命中。
        阈值 0.8 与 :meth:`detect_entry_status` 一致 (入口状态图标本身较小,
        置信度约 0.8+)。旧像素签名 ``PAGE_SIGNATURE`` (4 个深色背景点, 曾在
        深色活动主题页误命中) 保留备查, 不再参与判定。
        """
        result = ImageChecker.find_any(
            screen,
            Templates.Decisive.entry_status_templates(),
            roi=ENTRY_STATUS_ROI,
            confidence=0.8,
        )
        name = PageName.DECISIVE_BATTLE.value
        if result is None:
            return PageMatch(name=name, matched=False, score=0.0)
        return PageMatch(name=name, matched=True, score=result.confidence)

    # ── 小关进度识别 ──────────────────────────────────────────────────────

    @staticmethod
    def recognize_stage(screen: np.ndarray, chapter: int) -> int:
        """沿用旧版标记检测，返回当前小关号 (1-3)，未识别到入口时返回 0。

        按顺序读取三个入口点亮标记，当前小关也会点亮。返回值直接作为领域小关号，
        不再加一；3 可表示当前第三小关，不能仅据此宣布章节完成。
        """
        check_points = _STAGE_CHECK_POINTS.get(chapter)
        if check_points is None:
            _log.warning('[决战] 决战 recognize_stage: 未知章节 {}', chapter)
            return 0

        for i, (rx, ry) in enumerate(check_points):
            if not PixelChecker.check_pixel(
                screen,
                rx,
                ry,
                _STAGE_CHECK_COLOR,
                _STAGE_CHECK_TOLERANCE,
            ):
                _log.info('[决战] 识别决战地图参数, 第 {} 小节正在进行', i)
                return i

        _log.info('[决战] 识别决战地图参数, 第 3 小节正在进行')
        return 3

    def detect_stage(self, screen: np.ndarray, chapter: int) -> int:
        """识别小节号（统一调用 recognize_stage）。"""
        return self.recognize_stage(screen, chapter)

    # ── 导航 ──────────────────────────────────────────────────────────────

    def go_back(self) -> None:
        """点击左上角 ◁，直接返回主页面 (跨级)。"""
        from autowsgr.ui.main_page import MainPage

        _log.info('[决战] 决战页面 ◁ → 主页面')
        click_and_wait_for_page(
            self._ctrl,
            click_coord=CLICK_BACK,
            checker=MainPage.is_current_page,
            retry_if=self.is_current_page,
            stop_event=self._ctx.stop_event,
            source=PageName.DECISIVE_BATTLE,
            target=PageName.MAIN,
        )

    def click_enter_map(self) -> None:
        """从决战总览页进入当前章节的决战地图页。"""
        _log.info('[决战] 决战总览 → 进入地图')
        check_stop(self._ctx.stop_event)
        self._ctrl.click(*CLICK_ENTER_MAP)

    # ── 章节 OCR ──────────────────────────────────────────────────────────

    def _read_chapter(self, screen: np.ndarray | None = None) -> int | None:
        """通过 OCR 读取当前章节编号 (Ex-N → N)。

        使用字符白名单 ``0123456789Ex-`` 提升准确率，
        避免将数字误识别为字母 (如 ``6`` → ``G``)。
        """
        if self._ocr is None:
            return None
        if screen is None:
            screen = self._ctrl.screenshot()

        x1, y1, x2, y2 = CHAPTER_NUM_AREA
        cropped = PixelChecker.crop(screen, x1, y1, x2, y2)
        result = self._ocr.recognize_single(cropped, allowlist='0123456789Ex-')
        if not result.text:
            _log.debug('[决战] 决战章节 OCR 无结果')
            return None

        m = re.search(r'(\d)', result.text[::-1])
        if m:
            chapter = int(m.group(1))
            _log.debug("[决战] 决战章节 OCR: '{}' → Ex-{}", result.text, chapter)
            return chapter

        _log.debug("[决战] 决战章节 OCR 解析失败: '{}'", result.text)
        return None

    # ── 章节导航 ──────────────────────────────────────────────────────────

    def go_prev_chapter(self) -> None:
        """点击 ◁ 切换到前一章节。"""
        _log.info('[决战] 决战页面 → 前一章节 ◁')
        self._ctrl.click(*CLICK_PREV_CHAPTER)
        time.sleep(_CHAPTER_SWITCH_DELAY)

    def go_next_chapter(self) -> None:
        """点击 ▷ 切换到后一章节。"""
        _log.info('[决战] 决战页面 → 后一章节 ▷')
        self._ctrl.click(*CLICK_NEXT_CHAPTER)
        time.sleep(_CHAPTER_SWITCH_DELAY)

    def navigate_to_chapter(self, target: int) -> None:
        """导航到指定决战章节。

        通过 OCR 读取当前章节编号，反复点击 ◁/▷ 直到到达目标。

        Parameters
        ----------
        target:
            目标章节编号 (MIN_CHAPTER - MAX_CHAPTER)。

        Raises
        ------
        ValueError
            章节号超出范围。
        RuntimeError
            需要 OCR 引擎但未传入。
        NavigationError
            超过最大尝试次数仍未到达。
        """
        from autowsgr.ui.utils import NavigationError

        if not MIN_CHAPTER <= target <= MAX_CHAPTER:
            raise ValueError(f'决战章节编号必须为 {MIN_CHAPTER}-{MAX_CHAPTER}，收到: {target}')
        if self._ocr is None:
            raise RuntimeError('navigate_to_chapter 需要 OCR 引擎')

        for attempt in range(_CHAPTER_NAV_MAX_ATTEMPTS):
            check_stop(self._ctx.stop_event)
            current = self._read_chapter()
            if current is None:
                _log.warning(
                    '[决战] 决战章节导航: OCR 识别失败 (第 {} 次尝试)',
                    attempt + 1,
                )
                time.sleep(_CHAPTER_SWITCH_DELAY)
                continue

            if current == target:
                _log.info('[决战] 决战章节导航: 已到达 Ex-{}', target)
                return

            check_stop(self._ctx.stop_event)
            if current > target:
                self.go_prev_chapter()
            else:
                self.go_next_chapter()

        raise NavigationError(
            f'决战章节导航失败: 超过 {_CHAPTER_NAV_MAX_ATTEMPTS} 次尝试, 目标 Ex-{target}',
            screen=self._ctrl.screenshot(),
        )

    # ── 磁盘购买 ─────────────────────────────────────────────────────────

    def buy_ticket(
        self,
        use: str = 'steel',
        times: int = 3,
    ) -> None:
        """购买决战磁盘 (入场券)。

        Parameters
        ----------
        use:
            资源类型: ``"oil"``/``"ammo"``/``"steel"``/``"aluminum"``。
        times:
            单次资源点击次数。

        Raises
        ------
        ValueError
            资源类型无效。
        """
        if use not in CLICK_BUY_RESOURCE:
            raise ValueError(f'资源类型必须为 oil/ammo/steel/aluminum，收到: {use}')

        _log.info('[决战] 决战页面 → 购买磁盘 (资源: {}, 次数: {})', use, times)
        self._ctrl.click(*CLICK_BUY_TICKET_OPEN)
        time.sleep(1.5)

        resource_pos = CLICK_BUY_RESOURCE[use]
        for _ in range(times):
            self._ctrl.click(*resource_pos)
            time.sleep(1.0)

        self._ctrl.click(*CLICK_BUY_CONFIRM)
        time.sleep(1.0)
        _log.info('[决战] 决战磁盘购买完成')

    # ── 入口状态检测 ─────────────────────────────────────────────────────

    def detect_entry_status(
        self,
        *,
        timeout: float = 10.0,
        interval: float = 0.3,
        confidence: float = 0.8,
    ) -> DecisiveEntryStatus:
        """检测当前决战总览页的入口状态。

        通过图像模板匹配识别 4 种入口状态:
        ``CANT_FIGHT`` / ``CHALLENGING`` / ``REFRESHED`` / ``REFRESH``。

        对应 legacy ``detect('enter_map')`` — 使用
        ``decisive_battle_image[3:7]`` 的 ``wait_images``。

        Parameters
        ----------
        timeout:
            最大等待时间 (秒)。
        interval:
            截图检测间隔 (秒)。
        confidence:
            模板匹配置信度阈值。

        Returns
        -------
        DecisiveEntryStatus
            检测到的入口状态枚举值。

        Raises
        ------
        TimeoutError
            超时仍未匹配到任何入口状态。
        """
        status, _ = self.wait_for_entry_status(
            timeout=timeout, interval=interval, confidence=confidence
        )
        return status

    def wait_for_entry_status(
        self, *, timeout: float = 10.0, interval: float = 0.3, confidence: float = 0.8
    ) -> tuple[DecisiveEntryStatus, np.ndarray]:
        """同时返回入口状态和对应画面，供恢复流程核实同一存档。"""
        templates = Templates.Decisive.entry_status_templates()
        statuses = {
            template.name: status
            for template, status in zip(templates, DecisiveEntryStatus, strict=True)
        }
        status = None

        def has_status(image: np.ndarray) -> bool:
            nonlocal status
            detail = ImageChecker.find_any(
                image, templates, roi=ENTRY_STATUS_ROI, confidence=confidence
            )
            if detail is None:
                return False
            status = statuses[detail.template_name]
            return True

        screen = wait_for_page(
            self._ctrl,
            has_status,
            target='决战总览',
            timeout=timeout,
            interval=interval,
            stop_event=self._ctx.stop_event,
            timeout_error=TimeoutError,
        )
        if status is None:
            raise TimeoutError('未识别到决战入口状态')
        return status, screen

    # ── 章节重置 ─────────────────────────────────────────────────────────

    def disk_budget(self, free_slots: int) -> int:
        """只采信明确标注的磁盘库存/容量。未知时不授权重置。"""
        if self._ocr is None:
            return 0
        readings = []
        for _ in range(2):
            screen = self._ctrl.screenshot()
            if not self.is_current_page(screen):
                return 0
            text = ''.join(x.text for x in self._ocr.recognize(screen) if x.confidence >= 0.95)
            readings.append(re.findall(r'磁盘[:：]?(\d{1,3})/(\d{1,3})(?!\d)', text))
            check_stop(self._ctx.stop_event)
        if readings[0] != readings[1] or len(readings[0]) != 1:
            return 0
        count, limit = map(int, readings[0][0])
        return max(0, count - limit + free_slots) if free_slots <= limit and count <= limit else 0

    def reset_chapter(self, chapter: int | None = None, *, budget: int | None = None) -> bool:
        """使用磁盘重置当前章节。

        在决战总览页点击"重置关卡"按钮并确认操作。
        完全对应 legacy ``DecisiveBattle.reset_chapter`` 中的 UI 操作。

        .. note::

            调用前需确保已在决战总览页且已导航到目标章节。
            船坞已满处理由调用方负责。
        """

        _log.info('[决战] 重置当前关卡')
        current = self._read_chapter()
        if current is None or (chapter is not None and chapter != current):
            raise RuntimeError('重置前未能确认目标决战章节')
        chapter = current

        def full(image: np.ndarray) -> bool:
            return ImageChecker.template_exists(
                image, Templates.Build.SHIP_FULL_DEPOT, confidence=0.8
            )

        def confirmation(image: np.ndarray) -> ImageMatchDetail | None:
            return ImageChecker.find_any(image, Templates.Confirm.all(), confidence=0.85)

        screen = click_and_wait_for_page(
            self._ctrl,
            CLICK_RESET_CHAPTER,
            lambda image: full(image) or confirmation(image) is not None,
            target='重置关卡确认',
            config=NavConfig(timeout=5.0, interval=0.3),
            stop_event=self._ctx.stop_event,
            timeout_error=TimeoutError,
        )
        if full(screen):
            _log.warning('[决战] 重置关卡时检测到船坞已满')
            return False
        button = confirmation(screen)
        if button is None:
            raise RuntimeError('未找到重置关卡的确认按钮')
        if budget is not None:
            if self._ocr is None:
                raise RuntimeError('无法确认扣盘数量')
            prompt = ''.join(x.text for x in self._ocr.recognize(screen) if x.confidence >= 0.95)
            costs = re.findall(r'消耗(\d+)[张个]?磁盘', prompt)
            if (
                len(costs) != 1
                or not 0 < int(costs[0]) <= budget
                or '重置' not in prompt
                or re.search('购买|钻石|付费', prompt)
            ):
                raise RuntimeError('未核实磁盘消耗，不确认重置')

        def first_stage_visible(image: np.ndarray) -> bool:
            # 进图按钮可能先于小关标记出现。只等同一章第一小关亮起，不再点击。
            entry = ImageChecker.find_any(
                image,
                Templates.Decisive.entry_status_templates()[:3],
                roi=ENTRY_STATUS_ROI,
                confidence=0.8,
            )
            if entry is None:
                return False
            if entry.template_name == Templates.Decisive.ENTRY_CANT_FIGHT.name:
                return True  # 留给调用方报告无法出击。
            return self.detect_stage(image, chapter) == 1 and self._read_chapter(image) == chapter

        # 点击确认后先等重置动画播完：动画横幅会盖住小关入口，此时读到的是重置前的旧画面。
        check_stop(self._ctx.stop_event)
        self._ctrl.click(*button.center)
        self._ctx.stop_event.wait(_RESET_CONFIRM_WAIT)
        wait_for_page(
            self._ctrl,
            first_stage_visible,
            target=f'重置后第 {chapter} 章第一小关入口',
            timeout=_RESET_STAGE_TIMEOUT,
            interval=_RESET_CONFIRM_WAIT,
            stop_event=self._ctx.stop_event,
            timeout_error=ResetConfirmationTimeoutError,
        )
        return True
