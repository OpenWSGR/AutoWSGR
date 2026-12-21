"""战役面板 Mixin — 难度选择与进入战役出征准备。"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from autowsgr.infra.logger import get_logger
from autowsgr.types import PageName
from autowsgr.ui.map.base import BaseMapPage
from autowsgr.ui.map.data import (
    CAMPAIGN_CORE_CROPS,
    CAMPAIGN_POSITIONS,
    CAMPAIGN_REMAIN_CROP,
    CLICK_DIFFICULTY,
    DIFFICULTY_EASY_COLOR,
    DIFFICULTY_HARD_COLOR,
    MapPanel,
)
from autowsgr.ui.map.panels.sortie import (
    LOOT_MAX,
    SHIP_MAX,
    recognize_loot_count,
    recognize_ship_count,
)
from autowsgr.ui.utils import NavConfig, click_and_wait_for_page
from autowsgr.ui.utils.navigation import check_stop
from autowsgr.vision import PixelChecker


if TYPE_CHECKING:
    import numpy as np

    from autowsgr.vision import OCREngine


_log = get_logger('ui')


def recognize_campaign_cores(screen: np.ndarray, ocr: OCREngine) -> tuple[int, ...] | None:
    """按驱逐、巡洋、战列、航母、潜艇的顺序读库存。任何一格不可靠就放弃整组。"""
    # 整行检测的返回顺序可能与屏幕顺序不同，分格识别也能保留漏读的位置。
    images = []
    for region in CAMPAIGN_CORE_CROPS:
        cell = PixelChecker.crop(screen, *region)
        # 根据白色数字收紧留白，避免个位数（尤其是 0）在宽框中被误读。
        ys, xs = (cell.min(axis=2) >= 180).nonzero()
        if not xs.size:
            return None
        pad = max(1, round(cell.shape[0] / 10))
        top, left = max(0, ys.min() - pad), max(0, xs.min() - pad)
        images.append(cell[top : ys.max() + pad + 1, left : xs.max() + pad + 1].copy())

    rows = ocr.recognize_batch(images)
    if len(rows) != len(images):
        return None
    counts = []
    for row in rows:
        if len(row) != 1:
            return None
        result = row[0]
        text = result.text.strip()
        if result.confidence < 0.95 or not re.fullmatch(r'[0-9]+', text):
            return None
        counts.append(int(text))
    return tuple(counts)


class CampaignPanelMixin(BaseMapPage):
    """Mixin: 战役面板操作 — 难度识别 / 切换 / 进入战役。"""

    # ── 查询 ─────────────────────────────────────────────────────────────

    def get_campaign_core_counts(self) -> tuple[int, ...] | None:
        """打开战役面板，等到连续两次读到相同的五项库存。"""
        if self._ocr is None:
            _log.warning('[UI] 无法读取改造核心库存，未提供 OCR 引擎')
            return None
        self.ensure_panel(MapPanel.BATTLE)
        last_frame = None
        previous = None
        for _ in range(4):
            time.sleep(0.25)
            frame = self._ctrl.capture_frame()
            if not frame.is_newer_than(last_frame, allow_static=True):
                continue
            last_frame = frame.snapshot()
            screen = frame.image
            if not self.is_current_page(screen) or self.get_active_panel(screen) != MapPanel.BATTLE:
                previous = None
                continue
            counts = recognize_campaign_cores(screen, self._ocr)
            if counts is not None and counts == previous:
                return counts
            previous = counts
        _log.warning('[UI] 未能连续确认五种改造核心库存')
        return None

    def get_campaign_remains(self) -> tuple[int, int] | None:
        """获取战役剩余次数。

        Returns
        -------
        tuple[int, int] | None
            返回 (剩余次数, 总次数)，如 (0, 8)。如果识别失败返回 None。
        """
        self.ensure_panel(MapPanel.BATTLE)
        time.sleep(0.5)
        screen = self._ctrl.screenshot()
        img = PixelChecker.crop(screen, *CAMPAIGN_REMAIN_CROP)

        ocr = self._ocr
        if ocr is None:
            _log.warning('[UI] 无法获取战役次数: 未提供 OCR 引擎')
            return None

        results = ocr.recognize(img)
        text = ''.join([r.text for r in results]).replace(' ', '')
        m = re.search(r'(\d+)[/|](\d+)', text)
        if m:
            remains = int(m.group(1))
            total = int(m.group(2))
            _log.info(f'[UI] 战役次数识别成功: {remains}/{total}')
            return remains, total

        _log.warning(f'[UI] 战役次数识别失败: OCR 结果未匹配 ({text})')
        return None

    def _difficulty_on(self, screen: np.ndarray) -> str | None:
        """按钮显示可切换到的难度。蓝色表示当前困难，红色表示当前简单。"""
        if not self._on_panel(screen, MapPanel.BATTLE):
            return None
        px = PixelChecker.get_pixel(screen, *CLICK_DIFFICULTY)
        if px.near(DIFFICULTY_EASY_COLOR, tolerance=50):
            return 'hard'
        if px.near(DIFFICULTY_HARD_COLOR, tolerance=50):
            return 'easy'
        return None

    def recognize_difficulty(self) -> str:
        """识别当前战役难度，连续十次无法识别时抛出 RuntimeError。"""
        for _ in range(10):
            check_stop(self._ctx.stop_event)
            difficulty = self._difficulty_on(self._ctrl.screenshot())
            if difficulty is not None:
                return difficulty
            self._ctx.stop_event.wait(0.25)

        check_stop(self._ctx.stop_event)
        _log.warning('[UI] 未识别到战役面板或难度按钮')
        raise RuntimeError('无法识别战役难度')

    # ── 操作 ─────────────────────────────────────────────────────────────

    def enter_campaign(
        self,
        map_index: int = 2,
        difficulty: str = 'hard',
        campaign_name: str = '未知',
    ) -> None:
        """进入战役: 选择难度和战役类型，直接到达出征准备页面。

        Parameters
        ----------
        map_index:
            战役编号 (1-5: 驱逐/巡洋/战列/航母/潜艇)。
        difficulty:
            难度 ``"easy"`` 或 ``"hard"``。
        campaign_name:
            战役名称 (仅用于日志)。

        Raises
        ------
        ValueError
            战役编号或难度无效。
        NavigationError
            导航超时。
        """
        from autowsgr.ui.battle.preparation import BattlePreparationPage

        if map_index not in CAMPAIGN_POSITIONS:
            raise ValueError(f'战役编号必须为 1-5，收到: {map_index}')
        if difficulty not in ('easy', 'hard'):
            raise ValueError(f'难度必须为 easy 或 hard，收到: {difficulty}')

        _log.info(
            '[UI] 地图页面 → 进入战役 {} ({})',
            campaign_name,
            difficulty,
        )

        # 1. 切换到战役面板
        self.ensure_panel(MapPanel.BATTLE)

        # 2. 切换按钮会反转难度，只有仍在原难度的战役面板才能补点。
        current = self.recognize_difficulty()
        if current != difficulty:
            click_and_wait_for_page(
                self._ctrl,
                CLICK_DIFFICULTY,
                checker=lambda s: self._difficulty_on(s) == difficulty,
                retry_if=lambda s: self._difficulty_on(s) == current,
                verify_before_click=True,
                source=f'战役-{current}',
                target=f'战役-{difficulty}',
                config=NavConfig(interval=0.25),
                stop_event=self._ctx.stop_event,
            )
        self._ctx.stop_event.wait(0.75)

        # 3. 选择战役
        click_and_wait_for_page(
            self._ctrl,
            CAMPAIGN_POSITIONS[map_index],
            checker=BattlePreparationPage.is_current_page,
            retry_if=lambda s: self._difficulty_on(s) == difficulty,
            verify_before_click=True,
            stop_event=self._ctx.stop_event,
            source=f'地图-战役 {campaign_name}',
            target=PageName.BATTLE_PREP,
        )

    # ── 今日获取数量 ──────────────────────────────────────────────────────

    @dataclass
    class AcquisitionCounts:
        """今日获取数量。"""

        ship_count: int | None = None
        """今日已获取舰船数量。"""
        ship_max: int = SHIP_MAX
        """今日舰船获取上限。"""
        loot_count: int | None = None
        """今日已获取战利品数量。"""
        loot_max: int = LOOT_MAX
        """今日战利品获取上限。"""

    def _recognize_acquisition_counts(
        self,
        screen: np.ndarray,
    ) -> AcquisitionCounts:
        """从截图中 OCR 识别今日舰船与战利品获取数量。

        Parameters
        ----------
        screen:
            当前截图 (numpy 数组)。

        Returns
        -------
        AcquisitionCounts
            识别到的数量信息, 无法识别的字段为 ``None``。
        """
        result = self.AcquisitionCounts()
        ocr = self._ocr
        if ocr is None:
            _log.warning('[UI] 未提供 OCR 引擎，无法识别获取数量')
            return result

        result.loot_count = recognize_loot_count(screen, ocr)
        result.ship_count = recognize_ship_count(screen, ocr)
        return result

    def get_acquisition_counts(self) -> AcquisitionCounts:
        """获取今日舰船与战利品获取数量。

        自动确保当前位于出征面板，然后截图并执行 OCR 识别。

        Returns
        -------
        AcquisitionCounts
            识别到的数量信息。
        """
        self.ensure_panel(MapPanel.SORTIE)
        time.sleep(0.5)
        screen = self._ctrl.screenshot()
        return self._recognize_acquisition_counts(screen)
