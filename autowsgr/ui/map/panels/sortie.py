"""出征面板 Mixin — 章节选择、地图节点导航与进入出征准备。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from autowsgr.infra.logger import get_logger
from autowsgr.types import PageName
from autowsgr.ui.map.base import BaseMapPage
from autowsgr.ui.map.data import (
    CHAPTER_MAP_COUNTS,
    CHAPTER_NAV_DELAY,
    CHAPTER_NAV_MAX_ATTEMPTS,
    CHAPTER_SPACING,
    CLICK_ENTER_SORTIE,
    CLICK_MAP_NEXT,
    CLICK_MAP_PREV,
    LOOT_COUNT_CROP,
    SHIP_COUNT_CROP,
    SIDEBAR_CLICK_X,
    TOTAL_CHAPTERS,
    MapPanel,
)
from autowsgr.ui.utils import NavigationError, click_and_wait_for_page
from autowsgr.vision import PixelChecker


if TYPE_CHECKING:
    import numpy as np

    from autowsgr.vision import OCREngine


_log = get_logger('ui')

LOOT_MAX = 50
"""战利品 (胖次) 上限, 固定值。"""

SHIP_MAX = 500
"""舰船上限, 固定值。"""

_NAV_ATTEMPTS = 3
"""读不到稳定标题或点击未生效时的尝试上限。"""


# ── 数据类 ──


@dataclass(frozen=True, slots=True)
class LootShipCount:
    """出征面板右上角的掉落计数。

    Attributes
    ----------
    loot:
        战利品 (胖次) 已获取数量, 识别失败时为 ``None``。
    loot_max:
        战利品上限, 固定 50。
    ship:
        舰船已获取数量, 识别失败时为 ``None``。
    ship_max:
        舰船上限, 固定 500。
    """

    loot: int | None = None
    loot_max: int = LOOT_MAX
    ship: int | None = None
    ship_max: int = SHIP_MAX


# ── 独立识别函数 ──

_OCR_ALLOWLIST = '0123456789/|'
"""OCR 字符白名单。包含 ``/`` 和 ``|`` 使 OCR 正确识别斜线而非误读为 ``1``。"""


def _parse_numerator(text: str, max_val: int) -> int | None:
    """从 ``"X/Y"`` 格式的 OCR 文本中提取分子 (``/`` 前的数字)。

    - 优先按 ``/`` 或 ``|`` 分割取第一段。
    - 回退: 若无分隔符, 按已知分母剥离末尾后缀。
    """
    # 优先: 按 "/" 或 "|" 分割
    for sep in ('/', '|'):
        if sep in text:
            left = text.split(sep, 1)[0]
            digits = ''.join(c for c in left if c.isdigit())
            if digits:
                return int(digits)
            raise ValueError(f'分子部分无数字: "{text}"')

    # 回退: OCR 偶尔把 "/" 识别为 "1", 导致纯数字串如 "17150"。
    # 已知分母为 max_val, 则后缀为 "1" + str(max_val)。
    digits = ''.join(c for c in text if c.isdigit())
    if not digits:
        raise ValueError(f'文本中无数字: "{text}"')
    suffix = '1' + str(max_val)
    if digits.endswith(suffix) and len(digits) > len(suffix):
        return int(digits[: -len(suffix)])
    # 无 "1" 前缀: 可能分母直接拼接
    denom_str = str(max_val)
    if digits.endswith(denom_str) and len(digits) > len(denom_str):
        return int(digits[: -len(denom_str)])
    return None


def recognize_loot_count(screen: np.ndarray, ocr: OCREngine) -> int | None:
    """识别出征面板战利品 (胖次) 已获取数量。

    OCR ``X/50`` 区域并提取 ``/`` 前的数字, 上限固定为 50。
    """
    img = PixelChecker.crop(screen, *LOOT_COUNT_CROP)
    text = ocr.recognize_single(img, allowlist=_OCR_ALLOWLIST).text.strip()
    if not text:
        _log.warning('[UI] 战利品数量 OCR 无结果')
        return None
    count = _parse_numerator(text, LOOT_MAX)
    if count is None:
        _log.warning("[UI] 战利品数量 OCR 解析失败: '{}'", text)
        return None
    if count > 50 and str(count).endswith('1'):
        count = int(str(count)[:-1])  # 可能 OCR 把 "/50" 识别成 "150"
    _log.info('[UI] 战利品数量: {}/{}', count, LOOT_MAX)
    return count


def recognize_ship_count(screen: np.ndarray, ocr: OCREngine) -> int | None:
    """识别出征面板舰船已获取数量。

    OCR ``X/500`` 区域并提取 ``/`` 前的数字, 上限固定为 500。
    """
    img = PixelChecker.crop(screen, *SHIP_COUNT_CROP)
    text = ocr.recognize_single(img, allowlist=_OCR_ALLOWLIST).text.strip()
    if not text:
        _log.warning('[UI] 舰船数量 OCR 无结果')
        return None
    count = _parse_numerator(text, SHIP_MAX)
    if count is not None:
        _log.info('[UI] 舰船数量: {}/{}', count, SHIP_MAX)
    else:
        _log.warning("[UI] 舰船数量 OCR 解析失败: '{}'", text)
    return count


def _validate_map(chapter: int, map_num: int) -> None:
    max_maps = CHAPTER_MAP_COUNTS.get(chapter, 0)
    if max_maps == 0:
        raise ValueError(f'章节 {chapter} 不在已知地图数据中')
    if not 1 <= map_num <= max_maps:
        raise ValueError(f'章节 {chapter} 的地图编号必须为 1-{max_maps}，收到: {map_num}')


class SortiePanelMixin(BaseMapPage):
    """Mixin: 出征面板操作 — 选择章节 / 地图节点 / 进入出征准备。"""

    # ═══════════════════════════════════════════════════════════════════════
    # 章节 / 地图导航
    # ═══════════════════════════════════════════════════════════════════════

    def click_chapter(self, num: int) -> None:
        """点击侧边栏章节

        Parameters
        ----------
        num:
            跳转数量, 正数为向下跳转, 负数为向上跳转
            允许输入[-3, 3]
        """
        if not -3 <= num <= 3:
            raise ValueError(f'跳转数量必须为 -3 到 3, 收到: {num}')
        if num == 0:
            return
        sel_y = self.find_selected_chapter_y()
        if sel_y is None:
            _log.warning('[UI] 侧边栏未找到选中章节，无法跳转')
            return
        target_y = sel_y + num * CHAPTER_SPACING
        _log.info('[UI] 地图页面 -> 跳转章节 {} (y={:.3f})', num, target_y)
        self._ctrl.click(SIDEBAR_CLICK_X, target_y)

    def _read_stable_map(self) -> tuple[int, int] | None:
        """每轮采样三次，最后两次必须连续读到同一个有效章、图编号。"""
        if self._ocr is None:
            raise RuntimeError('需要 OCR 引擎才能导航到指定地图')

        for _ in range(_NAV_ATTEMPTS):
            readings: list[tuple[int, int] | None] = []
            for i in range(3):
                if i:
                    time.sleep(0.15)
                info = self.recognize_map(self._ctrl.screenshot(), self._ocr)
                if info is None or not 1 <= info.map_num <= CHAPTER_MAP_COUNTS.get(info.chapter, 0):
                    readings.append(None)
                else:
                    readings.append((info.chapter, info.map_num))
            # [旧, 旧, 新] 和 [旧, 旧, 未识别] 都不能按旧值继续点击。
            if readings[-1] is not None and readings[-1] == readings[-2]:
                return readings[-1]
            _log.warning('[UI] 地图标题不稳定，本轮不点击: {}', readings)
        return None

    def navigate_to_chapter(self, target: int) -> int | None:
        """导航到指定章节，返回已确认的章节号。"""
        position = self._select_chapter(target)
        return position[0] if position else None

    def _select_chapter(self, target: int) -> tuple[int, int] | None:
        """批量跳章，未向目标靠近时改为逐章核对，保留最终确认的关卡号。"""
        if not 1 <= target <= TOTAL_CHAPTERS:
            raise ValueError(f'章节编号必须为 1-{TOTAL_CHAPTERS}，收到: {target}')

        previous_distance: int | None = None
        single_step = False
        stalled = 0
        for _ in range(CHAPTER_NAV_MAX_ATTEMPTS):
            position = self._read_stable_map()
            if position is None:
                return None
            current = position[0]
            if current == target:
                time.sleep(CHAPTER_NAV_DELAY)
                confirmed = self._read_stable_map()
                if confirmed is not None and confirmed[0] == target:
                    _log.info('[UI] 章节导航: 已到达第 {} 章', target)
                    return confirmed
                continue

            delta = target - current
            distance = abs(delta)
            if previous_distance is not None and distance >= previous_distance:
                stalled += 1
                if stalled >= _NAV_ATTEMPTS:
                    _log.warning('[UI] 章节导航无进展: 当前第 {} 章，目标第 {} 章', current, target)
                    return None
                if not single_step:
                    _log.warning('[UI] 跳章后仍在第 {} 章，改为逐章切换至第 {} 章', current, target)
                    single_step = True
            else:
                stalled = 0
            previous_distance = distance
            direction = 1 if delta > 0 else -1
            remaining = 1 if single_step else distance
            while remaining:
                step = min(remaining, 3) * direction
                self.click_chapter(step)
                remaining -= abs(step)
                time.sleep(CHAPTER_NAV_DELAY * abs(step))

        _log.warning('[UI] 章节导航超过尝试上限，目标第 {} 章', target)
        return None

    def navigate_to_map(self, map_num: int | str, *, chapter: int | None = None) -> None:
        """指定章节时先切章，否则仅在当前章翻页。每轮翻页后重新核对章、图编号。"""
        target = int(map_num)
        if chapter is None:
            position = self._read_stable_map()
            if position is None:
                raise NavigationError('无法确认当前地图', screen=self._ctrl.screenshot())
            chapter = position[0]
            _validate_map(chapter, target)
        else:
            _validate_map(chapter, target)
            position = self._select_chapter(chapter)

        best_distance: int | None = None
        stalled = 0
        while position is not None and position[0] == chapter:
            delta = target - position[1]
            if delta == 0:
                return

            # 首轮连点后逐页确认。只有比此前最近的一次更靠近目标才重置计数，避免来回抖动。
            distance = abs(delta)
            turns = distance if best_distance is None else 1
            if best_distance is None or distance < best_distance:
                best_distance = distance
                stalled = 0
            else:
                stalled += 1
                if stalled >= _NAV_ATTEMPTS:
                    break

            arrow = CLICK_MAP_NEXT if delta > 0 else CLICK_MAP_PREV
            for _ in range(turns):
                self._ctrl.click(*arrow)
                time.sleep(0.3)
            time.sleep(0.5)
            position = self._read_stable_map()

        raise NavigationError(
            f'无法确认目标地图 {chapter}-{target}，最后识别结果: {position}',
            screen=self._ctrl.screenshot(),
        )

    # ═══════════════════════════════════════════════════════════════════════
    # 掉落数量读取
    # ═══════════════════════════════════════════════════════════════════════

    def get_loot_and_ship_count(
        self,
        screen: np.ndarray | None = None,
    ) -> LootShipCount:
        """读取出征面板右上角的已获取舰船/战利品数量。

        通过 OCR 识别数字。需要先处于出征面板。

        Parameters
        ----------
        screen:
            截图，为 ``None`` 时自动截取。
        """
        if self._ocr is None:
            raise RuntimeError('需要 OCR 引擎才能读取掉落数量')
        if screen is None:
            screen = self._ctrl.screenshot()

        # FastOCR 每个区域独立提交任务；单项失败不能抹掉另一项的有效零值。
        # 两个任务均出错时不能假设是局部问题，让调用方处理引擎故障。
        loot_job_failed = False
        try:
            loot = recognize_loot_count(screen, self._ocr)
        except (ValueError, RuntimeError) as exc:
            loot_job_failed = isinstance(exc, RuntimeError)
            _log.warning('[UI] 战利品数量识别失败: {}', exc)
            loot = None
        try:
            ship = recognize_ship_count(screen, self._ocr)
        except (ValueError, RuntimeError) as exc:
            if loot_job_failed and isinstance(exc, RuntimeError):
                raise
            _log.warning('[UI] 舰船数量识别失败: {}', exc)
            ship = None

        return LootShipCount(loot=loot, ship=ship)

    # ═══════════════════════════════════════════════════════════════════════
    # 进入出征
    # ═══════════════════════════════════════════════════════════════════════

    def enter_sortie(self, chapter: int | str, map_num: int | str) -> None:
        """进入出征: 选择指定章节和地图节点，直接到达出征准备页面。

        Parameters
        ----------
        chapter:
            常规出征章节编号，允许数字字符串。
        map_num:
            目标地图编号，允许数字字符串。

        Raises
        ------
        ValueError
            章节或地图编号无效。
        NavigationError
            导航超时。
        """
        from autowsgr.ui.battle.preparation import BattlePreparationPage

        _log.info('[UI] 地图页面 → 进入出征 {}-{}', chapter, map_num)
        self.ensure_panel(MapPanel.SORTIE)
        time.sleep(0.5)
        self.navigate_to_map(map_num, chapter=int(chapter))

        def still_on_target(screen: np.ndarray) -> bool:
            # 不能仅凭地图页签名重试。延迟翻页可能已把目标切到另一张图。
            if self._ocr is None or not self._on_panel(screen, MapPanel.SORTIE):
                return False
            info = self.recognize_map(screen, self._ocr)
            return info is not None and (info.chapter, info.map_num) == (int(chapter), int(map_num))

        click_and_wait_for_page(
            self._ctrl,
            click_coord=CLICK_ENTER_SORTIE,
            checker=BattlePreparationPage.is_current_page,
            retry_if=still_on_target,
            stop_event=self._ctx.stop_event,
            source=f'地图-出征 {chapter}-{map_num}',
            target=PageName.BATTLE_PREP,
        )
