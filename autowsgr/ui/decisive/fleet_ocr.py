"""决战舰队 OCR 识别模块。

提供决战战备舰队获取界面的 OCR 识别功能，包括：

- 可用分数与费用识别
- 舰船名称识别
- 副官技能使用与舰船扫描

这些函数由 :class:`DecisiveMapController` 委托调用。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2

from autowsgr.infra.logger import get_logger
from autowsgr.types import FleetSelection
from autowsgr.ui.decisive.overlay import (
    COST_AREA,
    FLEET_CARD_CLICK_Y,
    FLEET_CARD_X_POSITIONS,
    RESOURCE_AREA,
    SHIP_NAME_X_RANGES,
    SHIP_NAME_Y_RANGE,
)
from autowsgr.ui.utils.navigation import check_stop
from autowsgr.vision import ROI, OCREngine


if TYPE_CHECKING:
    import numpy as np

    from autowsgr.context import GameContext


_log = get_logger('ui.decisive')

_COST_OCR_SCALE = 3
"""费用行 OCR 前的放大倍数。费用文字仅约 12px 高，原尺寸识别易把 x8 读成 3。"""


def _scale_image(image: np.ndarray, scale: int) -> np.ndarray:
    """按整数倍放大图像，保持通道顺序与色彩。"""
    if image.size == 0 or scale <= 1:
        return image
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)


def _prepare_cost_roi(image: np.ndarray, *, scale: int = _COST_OCR_SCALE) -> np.ndarray:
    """费用行放大：先转灰度再放大，避免彩色插值污染小字笔画。

    费用文字是彩色字，放大插值会把颜色扩散到笔画边缘；EasyOCR 又把输入按 BGR
    解释（本项目传入 RGB），通道错位下彩色笔画更易被读错。转灰度后实测
    放大 2 到 6 倍都能稳定读出 x6/x8/x12/x24，故这里不做二值化，避免整张卡被丢掉。
    """
    if image.size == 0:
        return image
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray = _scale_image(gray, scale)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)


def _parse_offer_cost_text(text: str) -> int | None:
    """解析战备舰队购买界面的费用文本，兼容 x4 / X4 格式。"""
    cleaned = text.strip().replace(' ', '')
    cleaned = cleaned.lstrip('xX')
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def _prepare_text_roi(image: np.ndarray, *, scale: int = 4) -> np.ndarray:
    """对小块文字区域做放大 + 提升对比度，改善 EasyOCR 无结果问题。"""
    if image.size == 0:
        return image

    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray = _scale_image(gray, scale)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    norm = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    binary = cv2.threshold(norm, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    return cv2.cvtColor(binary, cv2.COLOR_GRAY2RGB)


def _prepare_name_roi(image: np.ndarray) -> np.ndarray:
    """舰名区域做温和增强，保留字形细节。"""
    if image.size == 0:
        return image

    enlarged = cv2.resize(image, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    lab = cv2.cvtColor(enlarged, cv2.COLOR_RGB2LAB)
    lightness_channel, a, b = cv2.split(lab)
    lightness_channel = cv2.equalizeHist(lightness_channel)
    enhanced = cv2.merge((lightness_channel, a, b))
    return cv2.cvtColor(enhanced, cv2.COLOR_LAB2RGB)


def _ordered_slot_costs(costs: dict[int, list[int]]) -> list[int | str | None]:
    """按卡位顺序整理识别到的费用。

    ``None`` 表示该卡位没读到；``'6/8'`` 表示同一卡位读出多个互相矛盾的值。
    """
    ordered: list[int | str | None] = []
    for slot in range(len(SHIP_NAME_X_RANGES)):
        values = costs.get(slot, [])
        if not values:
            ordered.append(None)
        elif len(values) == 1:
            ordered.append(values[0])
        else:
            ordered.append('/'.join(str(value) for value in values))
    return ordered


def recognize_fleet_options(
    ocr: OCREngine,
    screen: np.ndarray,
    fallback_score: int | None = None,
) -> tuple[int, dict[str, FleetSelection]]:
    """OCR 识别战备舰队获取界面的可选项。

    保留原版识别思路：
    - 分数仍按单块数字识别
    - 费用恢复为整行 OCR + 本地解析 x4/x5 文本
    - 舰名恢复为仅对可购买项识别，避免受调试增强链路影响

    Returns
    -------
    tuple[int, dict[str, FleetSelection]]
        ``(score, selections)`` — 当前可用分数与可购买项字典。
        当右上角分数 OCR 失败时，若提供 ``fallback_score``，则回退为该值。
    """
    _log.debug('[舰队OCR] 开始识别战备舰队可选项')

    # 1. 识别可用分数
    res_roi = ROI(
        x1=RESOURCE_AREA[0][0],
        y1=RESOURCE_AREA[1][1],
        x2=RESOURCE_AREA[1][0],
        y2=RESOURCE_AREA[0][1],
    )
    score_img = _prepare_text_roi(res_roi.crop(screen))
    score_val = ocr.recognize_number(score_img)
    if score_val is not None:
        score = score_val
        _log.debug('[舰队OCR] 可用分数: {}', score_val)
    elif fallback_score is not None:
        score = fallback_score
        _log.warning('[舰队OCR] 分数 OCR 失败，回退使用状态分数: {}', fallback_score)
    else:
        score = 0
        _log.warning('[舰队OCR] 分数 OCR 失败')

    # 2. 费用识别：整行放大后再 OCR + 本地解析 x4/x5
    cost_roi = ROI(
        x1=COST_AREA[0][0],
        y1=COST_AREA[1][1],
        x2=COST_AREA[1][0],
        y2=COST_AREA[0][1],
    )
    # 费用文字仅约 12px 高，原尺寸直接识别会把 x8 读成 3、x12 读成 32。
    # 先裁剪再放大，bbox 需按 _COST_OCR_SCALE 换算回原始 ROI 坐标再归属卡位。
    cost_img = _prepare_cost_roi(cost_roi.crop(screen))
    cost_results = ocr.recognize(cost_img, allowlist='0123456789xX')
    # OCR 漏掉一张卡的费用时，其余费用仍按画面位置归属。
    costs: dict[int, list[int]] = {}
    width = screen.shape[1]
    for result in cost_results:
        cost = _parse_offer_cost_text(result.text)
        if result.bbox is None or cost is None or cost < 0:
            continue
        bbox_center = (result.bbox[0] + result.bbox[2]) / 2 / _COST_OCR_SCALE
        center = (int(cost_roi.x1 * width) + bbox_center) / width
        for slot, (left, right) in enumerate(SHIP_NAME_X_RANGES):
            if left <= center <= right:
                costs.setdefault(slot, []).append(cost)
                break

    # 按卡位顺序输出每个卡位识别到的费用，用于核对费用行识别质量。
    _log.debug('[舰队OCR] 卡位费用: {}', _ordered_slot_costs(costs))

    selections: dict[str, FleetSelection] = {}
    for i, values in sorted(costs.items()):
        if len(values) != 1 or values[0] > score:
            continue
        cost = values[0]
        x_range = SHIP_NAME_X_RANGES[i]
        y_range = SHIP_NAME_Y_RANGE
        name_roi = ROI(x1=x_range[0], y1=y_range[0], x2=x_range[1], y2=y_range[1])
        name_img = name_roi.crop(screen)

        name = ocr.recognize_ship_name(name_img)
        if name is None:
            _log.debug('[舰队OCR] 卡位 {} 未识别，不作为可购买项', i)
            continue

        click_x = FLEET_CARD_X_POSITIONS[i] if i < len(FLEET_CARD_X_POSITIONS) else 0.5
        click_y = FLEET_CARD_CLICK_Y

        if name in selections and selections[name].cost <= cost:
            continue
        selections[name] = FleetSelection(
            name=name,
            cost=cost,
            click_position=(click_x, click_y),
        )

    _log.info('[舰队OCR] 舰队选项: {}', {k: v.cost for k, v in selections.items()})
    return (score, selections)


def detect_last_offer_name(
    ocr: OCREngine,
    screen: np.ndarray,
) -> str | None:
    """读取战备舰队最后一张卡的名称，用于首节点判定修正。"""
    x_range = SHIP_NAME_X_RANGES[4]
    y_range = SHIP_NAME_Y_RANGE
    name_roi = ROI(x1=x_range[0], y1=y_range[0], x2=x_range[1], y2=y_range[1])
    name_img = name_roi.crop(screen)
    return ocr.recognize_ship_name(name_img)


def use_skill(
    ctx: GameContext,
    ocr: OCREngine,
) -> list[str]:
    """在地图页使用一次副官技能并返回识别到的舰船。

    技能横幅可能延迟出现，扫描为空时等待 1s 重试，最多共扫描 3 次。
    """
    skill_pos = (0.2143, 0.894)
    ship_area = ROI(x1=0.26, y1=0.685, x2=0.74, y2=0.715)
    max_scans = 3

    check_stop(ctx.stop_event)
    ctx.ctrl.click(*skill_pos)
    ctx.stop_event.wait(1.0)

    acquired: list[str] = []
    for attempt in range(max_scans):
        check_stop(ctx.stop_event)
        screen = ctx.ctrl.screenshot()
        crop = ship_area.crop(screen)
        result = ocr.recognize_ship_names(crop)
        if result is not None:
            acquired.extend(result)
        if acquired:
            break
        if attempt < max_scans - 1:
            _log.debug('[舰队OCR] 技能扫描第 {} 次为空, 等待 1s 后重试', attempt + 1)
            ctx.stop_event.wait(1.0)

    check_stop(ctx.stop_event)
    ctx.ctrl.click(*skill_pos)  # 快进一下
    return acquired


# ═══════════════════════════════════════════════════════════════════════════════
# 选船列表 DLL 行定位 + OCR — 委托给公用模块
# ═══════════════════════════════════════════════════════════════════════════════
# 保持向后兼容：从公用模块重新导出，决战内部原有调用者无需改动。
