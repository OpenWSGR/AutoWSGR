"""战斗识别 — DLL 舰类识别 + OCR 阵型/掉落识别。

包含核心识别函数:

- :func:`recognize_enemy_ships` — 6 张缩略图 → DLL → 舰类计数
- :func:`recognize_enemy_formation` — OCR 识别阵型文字
- :func:`recognize_ship_drop` — OCR 识别掉落舰船名称和类型

这些函数由 :mod:`~autowsgr.combat.actions` 中的高级接口调用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from string import punctuation
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from autowsgr.constants import SHIPNAME_GROUPS, normalize_ship_name
from autowsgr.constants.ship_metadata import is_drop_name, is_ship_name, resolve_drop_name
from autowsgr.image_resources import CombatTemplates
from autowsgr.infra.logger import get_logger
from autowsgr.types import ShipType
from autowsgr.vision import ROI, ApiDll, ImageChecker, PixelChecker, get_api_dll
from autowsgr.vision.ocr import _neighboring_name_boxes
from autowsgr.vision.ocr_rules import apply_ship_name_rules
from autowsgr.vision.pixel import MatchStrategy, PixelRule, PixelSignature


_log = get_logger('combat.recognition')

if TYPE_CHECKING:
    from autowsgr.vision import OCREngine
    from autowsgr.vision.ocr import OCRResult


# ═══════════════════════════════════════════════════════════════════════════════
# 常量 — 扫描区域 (960x540 绝对像素, L/T/R/B)
# ═══════════════════════════════════════════════════════════════════════════════

# 移植自 autowsgr_legacy/constants/positions.py TYPE_SCAN_AREA
_SCAN_AREA_EXERCISE: list[tuple[int, int, int, int]] = [
    (277, 312, 309, 328),
    (380, 312, 412, 328),
    (483, 312, 515, 328),
    (587, 312, 619, 328),
    (690, 312, 722, 328),
    (793, 312, 825, 328),
]
"""演习界面的 6 个舰类图标扫描区域 (960x540)。"""

_SCAN_AREA_FIGHT: list[tuple[int, int, int, int]] = [
    (39, 156, 71, 172),
    (322, 156, 354, 172),
    (39, 245, 71, 261),
    (322, 245, 354, 261),
    (39, 334, 71, 350),
    (322, 334, 354, 350),
]
"""索敌成功界面的 6 个舰类图标扫描区域 (960x540, 2 列x3 行)。"""

_SCAN_AREAS: dict[str, list[tuple[int, int, int, int]]] = {
    'exercise': _SCAN_AREA_EXERCISE,
    'fight': _SCAN_AREA_FIGHT,
}

# 阵型 OCR 区域 (相对坐标)
_FORMATION_ROI = ROI(x1=0.11, y1=0.05, x2=0.20, y2=0.15)
"""敌方阵型文字区域 — 索敌成功页面左上方。"""

# OCR 阵型识别用的字符白名单
_FORMATION_ALLOWLIST = '单纵复轮型梯形横阵'

# 阵型名称映射 (OCR 结果 → 标准名)
_FORMATION_NAMES: dict[str, str] = {
    '单纵': '单纵阵',
    '复纵': '复纵阵',
    '轮型': '轮型阵',
    '梯形': '梯形阵',
    '单横': '单横阵',
}

# 无舰船（空位）的 DLL 返回值
_NO_SHIP = 'NO'


# ═══════════════════════════════════════════════════════════════════════════════
# 战斗结算页血量探测坐标
# ═══════════════════════════════════════════════════════════════════════════════

RESULT_BLOOD_BAR_PROBE: dict[int, tuple[float, float]] = {
    0: (60 / 960, 142 / 540),
    1: (60 / 960, 217 / 540),
    2: (60 / 960, 292 / 540),
    3: (60 / 960, 367 / 540),
    4: (60 / 960, 442 / 540),
    5: (60 / 960, 517 / 540),
}
"""战斗结算页 6 个舰船血条探测点 (0-indexed)。归一化坐标：原始绝对坐标 (60, y) 基于 960x540。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 敌方舰类识别
# ═══════════════════════════════════════════════════════════════════════════════


def recognize_enemy_slots(
    screen: np.ndarray,
    mode: str = 'fight',
    *,
    dll: ApiDll | None = None,
) -> tuple[str, ...]:
    """返回主仓编码后的舰类槽位，保留顺序以及 ``NO`` 占位。

    返回长度不在这里修正，调用者可识别不完整结果，避免补位掩盖接口异常。
    """
    if dll is None:
        dll = get_api_dll()

    areas = _SCAN_AREAS.get(mode)
    if areas is None:
        raise ValueError(f'不支持的模式: {mode!r}，可选: {list(_SCAN_AREAS)}')

    img = Image.fromarray(screen).convert('L').resize((960, 540))
    img_arr = np.array(img)
    crops = [img_arr[top:bottom, left:right] for left, top, right, bottom in areas]
    result_str = dll.recognize_enemy(crops)
    _log.debug('[识别] DLL 返回: {}', result_str)
    return tuple(result_str.split())


def recognize_enemy_ships(
    screen: np.ndarray,
    mode: str = 'fight',
    *,
    dll: ApiDll | None = None,
) -> dict[str, int]:
    """识别敌方舰船类型，返回舰类计数字典。

    按主仓模板匹配舰种:

    1. 将截图缩放到 960x540 并转灰度
    2. 按 ``TYPE_SCAN_AREA`` 裁切 6 张舰类图标缩略图
    3. 送入 ``ApiDll.recognize_enemy()`` 获得类型字符串
    4. 统计各类型数量

    Parameters
    ----------
    screen:
        当前截图 (HxWx3, RGB/BGR)。
    mode:
        识别模式: ``"fight"`` (索敌成功, 默认) 或 ``"exercise"`` (演习)。
    dll:
        DLL 实例，为 None 则使用单例。

    Returns
    -------
    dict[str, int]
        舰类缩写 → 数量，如 ``{"BB": 2, "CV": 1, "DD": 3, "ALL": 6}``。
        仅包含数量 > 0 的条目。
    """
    types = recognize_enemy_slots(screen, mode, dll=dll)

    # 统计
    counts: dict[str, int] = {}
    total = 0
    for t in types:
        if t == _NO_SHIP:
            continue
        counts[t] = counts.get(t, 0) + 1
        total += 1
    counts['ALL'] = total

    _log.debug('[识别] 敌方编成: {}', counts)
    return counts


# ═══════════════════════════════════════════════════════════════════════════════
# 敌方阵型识别
# ═══════════════════════════════════════════════════════════════════════════════


def read_enemy_formation(screen: np.ndarray, ocr: OCREngine) -> OCRResult:
    """读取阵型文字，保留 OCR 原文、置信度和文字边界。"""
    cropped = _FORMATION_ROI.crop(screen)
    return ocr.recognize_single(cropped, allowlist=_FORMATION_ALLOWLIST)


def normalize_enemy_formation(text: str) -> str:
    """将已识别阵型关键词转换为标准名，未知文本原样返回。"""
    for key, name in _FORMATION_NAMES.items():
        if key in text:
            return name
    return text


def recognize_enemy_formation(
    screen: np.ndarray,
    ocr: OCREngine,
) -> str:
    """OCR 识别敌方阵型名称。

    从索敌成功页面左上方裁切阵型文字区域，用 OCR 识别。

    Parameters
    ----------
    screen:
        当前截图 (HxWx3)。
    ocr:
        OCR 引擎实例。

    Returns
    -------
    str
        阵型名称（如 ``"单纵阵"``），识别失败时返回空字符串。
    """
    result = read_enemy_formation(screen, ocr)
    text = result.text.strip()

    if not text:
        _log.debug('[识别] 阵型 OCR 无结果')
        return ''

    # 尝试精确匹配
    name = normalize_enemy_formation(text)
    if name in _FORMATION_NAMES.values():
        _log.info('[识别] 敌方阵型: {}', name)
        return name

    # 模糊返回原文
    _log.info('[识别] 敌方阵型 (原文): {}', text)
    return text


# ═══════════════════════════════════════════════════════════════════════════════
# 舰船掉落识别
# ═══════════════════════════════════════════════════════════════════════════════

SHIP_DROP_PAGE_SIGNATURE = PixelSignature(
    name='ship_drop_page',
    strategy=MatchStrategy.ALL,
    rules=[
        PixelRule.of(0.0500, 0.9500, (20, 40, 68), tolerance=15.0),
        PixelRule.of(0.9500, 0.9500, (12, 35, 60), tolerance=15.0),
        PixelRule.of(0.9070, 0.1569, (16, 26, 46), tolerance=15.0),
        PixelRule.of(0.8906, 0.0972, (20, 26, 45), tolerance=15.0),
        PixelRule.of(0.8016, 0.2361, (33, 82, 125), tolerance=30.0),
        PixelRule.of(0.8300, 0.3000, (253, 236, 166), tolerance=15.0),
        PixelRule.of(0.8719, 0.2333, (23, 41, 67), tolerance=15.0),
        PixelRule.of(0.8109, 0.2681, (36, 58, 72), tolerance=30.0),
    ],
)
"""舰船掉落页面像素签名。"""

# 旋转裁切区域 (左下角, 右上角, 旋转角度)
_SHIP_NAME_CROP = (0.754, 0.268, 0.983, 0.009, 25)
"""舰名 OCR 裁切参数 (bl_x, bl_y, tr_x, tr_y, angle)。"""

_SHIP_TYPE_CROP = (0.79, 0.29, 0.95, 0.1, 25)
"""舰种 OCR 裁切参数 (bl_x, bl_y, tr_x, tr_y, angle)。"""

_DROP_TYPE_CODES = {t.full_name: t.code for t in ShipType if t is not ShipType.OTHER}
# 「柿」必须走单框严格匹配，不能在多框或带标点时经别名、纠错绕过校验。
_NO_FUZZY_DROP_NAMES = {'柿', '柿子', *SHIPNAME_GROUPS.get('Other', ())}
_DROP_EDGE = punctuation + '。，、；：！？'
_DROP_ITEM = re.compile(
    r'(?:(?:驱逐舰?|巡洋舰?|战列舰?|航母|潜艇)?(?:改造)?核心|旧照片)(?:[xX]?\d+)?'
)
# 斜排星标在 540p 至 1440p 的归一化中心。逐个核对，避免放行星标之间的物品。
_DROP_STARS = ((0.792, 0.320), (0.824, 0.295), (0.857, 0.270), (0.888, 0.246))


@dataclass(frozen=True, slots=True)
class ShipDropResult:
    """舰船掉落识别结果。"""

    ship_name: str | None
    """匹配到的舰船名，识别失败时为 None。"""
    ship_type: str | None
    """舰种显示名称 (如 '驱逐舰')，识别失败时为 None。"""


_DROP_MENU = ROI(0.0, 0.7, 0.16, 1.0)


def has_item_menu(screen: np.ndarray) -> bool:
    """独立查左下物品菜单，防止右上星标的更高分遮住物品证据。"""
    return ImageChecker.template_exists(
        screen, CombatTemplates.GET_ITEM, roi=_DROP_MENU, confidence=0.8
    )


def _exact_drop_name(raw: str, ship_type: str) -> str | None:
    """只用原文核对图鉴。用户别名和子串纠错只能否决冲突，不能补出证据。"""
    name = resolve_drop_name(raw, _DROP_TYPE_CODES.get(ship_type, ''))
    if not name:
        return None
    if normalize_ship_name(raw) not in (raw, name):
        return None
    if normalize_ship_name(apply_ship_name_rules(raw)) not in (raw, name):
        return None
    return name


def _has_drop_item(names: list[OCRResult], parts: list[str]) -> bool:
    """按单框、原顺序和同行从左到右的顺序检查物品，不改变舰名匹配输入。"""
    if any(_DROP_ITEM.fullmatch(part) for part in (*parts, ''.join(parts))):
        return True

    # FastOCR 先按顶边排序，右框高一个像素就可能先返回。跳过其他行和重复框。
    ordered = sorted(
        (i for i, part in enumerate(parts) if part and names[i].bbox is not None),
        key=lambda i: names[i].bbox or (),
    )
    for start, index in enumerate(ordered):
        left = names[index]
        text = parts[index]
        for i in ordered[start + 1 :]:
            if not _neighboring_name_boxes(left, names[i], (), single_name=False):
                continue
            text += parts[i]
            if _DROP_ITEM.fullmatch(text):
                return True
            left = names[i]
    return False


def _ordinary_drop_name(ocr: OCREngine, names: list[OCRResult]) -> str | None:
    """保留普通页的模糊匹配与别名，但不把「核心」误纠成「热心」。"""
    parts = [re.sub(r'[\W_]', '', box.text) for box in names]
    if _has_drop_item(names, parts):
        return None

    # 纯标点噪声框不能使完整舰名退回旧候选池。严格路径仍按原框数判断。
    names = [box for box, part in zip(names, parts, strict=True) if part]
    for box in names:
        raw = box.text.strip()
        text = raw.strip(_DROP_EDGE)
        base = re.sub(r'(?:·改|[（(][^（）()]*[）)])[\W_]*$', '', raw).strip(_DROP_EDGE)
        if base in _NO_FUZZY_DROP_NAMES or _DROP_ITEM.fullmatch(base):
            return None
        # 即使有额外噪声框，子串纠错也不能把已登记的原名或别名改指另一艘船。
        known = normalize_ship_name(base)
        if known and is_ship_name(known):
            original = normalize_ship_name(raw)
            if original and is_ship_name(original) and original != known:
                return None
            if normalize_ship_name(apply_ship_name_rules(text)) != known:
                return None
            # 单框标准名不经可变的 OCR 池，防止旧候选把 U-10 匹配成 U-103。
            if len(names) == 1 and is_ship_name(text):
                return known if is_drop_name(known) else None
    name = ocr.match_ship_name(names)
    return name if name and is_drop_name(name) else None


def recognize_ship_drop(
    screen: np.ndarray,
    ocr: OCREngine,
    *,
    require_exact: bool = False,
) -> ShipDropResult:
    """识别舰船掉落页面的舰名和舰种。

    对截图中斜置的舰名和舰种文字区域进行旋转裁切后 OCR 识别。
    星标也命中物品模板时，要求舰种全称和单框舰名原文均可确认。

    Parameters
    ----------
    screen:
        舰船掉落页面截图 (HxWx3, RGB)。
    ocr:
        OCR 引擎实例。
    require_exact:
        即使没有星标也要求精确识别。

    Returns
    -------
    ShipDropResult
        包含舰名和舰种的识别结果。
    """
    # 普通战斗和决战都在 OCR 同一帧确认左下菜单。物品菜单优先于更高分的星标。
    if has_item_menu(screen) or not ImageChecker.template_exists(
        screen, CombatTemplates.GET_SHIP, roi=_DROP_MENU, confidence=0.8
    ):
        return ShipDropResult(None, None)
    stars = ImageChecker.find_all_occurrences(screen, CombatTemplates.GET_ITEM, confidence=0.8)
    for match in stars:
        x, y = match.center
        if not any(abs(x - sx) <= 0.005 and abs(y - sy) <= 0.008 for sx, sy in _DROP_STARS):
            return ShipDropResult(None, None)

    # 裁切舰名区域
    name_img = PixelChecker.crop_rotated(screen, *_SHIP_NAME_CROP)
    names = ocr.recognize(name_img)
    raw = names[0].text.strip() if len(names) == 1 else ''

    # 裁切舰种区域
    type_img = PixelChecker.crop_rotated(screen, *_SHIP_TYPE_CROP)
    if require_exact or stars or raw == '柿':
        types = ocr.recognize(type_img)
        ship_type = types[0].text.strip() if len(types) == 1 else ''
        ship_name = _exact_drop_name(raw, ship_type)
    else:
        ship_type = ocr.recognize_single(type_img).text.strip()
        ship_name = _ordinary_drop_name(ocr, names)
    _log.debug('[识别] 掉落舰种: {}', ship_type or '未识别')
    _log.debug('[识别] 掉落舰名: {}', ship_name or '未识别')
    return ShipDropResult(ship_name=ship_name, ship_type=ship_type or None)


# ═══════════════════════════════════════════════════════════════════════════════
# MVP 识别
# ═══════════════════════════════════════════════════════════════════════════════

# 结算页 6 个舰船 y 中心坐标 (960x540 归一化)
_SHIP_SLOT_Y = [
    142 / 540,  # slot 1
    217 / 540,  # slot 2
    292 / 540,  # slot 3
    367 / 540,  # slot 4
    442 / 540,  # slot 5
    517 / 540,  # slot 6
]


def detect_mvp(
    screen: np.ndarray,
    confidence: float = 0.8,
) -> int | None:
    """从战斗结算截图中识别 MVP 位置。

    通过模板匹配定位 MVP 徽章，然后根据 y 坐标确定对应的舰船槽位。

    Parameters
    ----------
    screen:
        战斗结算页面截图 (HxWx3, RGB)。
    confidence:
        模板匹配最低置信度。

    Returns
    -------
    int | None
        MVP 舰船的位置 (1-6, 1-indexed)，未识别到返回 None。
    """
    tmpl = CombatTemplates.MVP_BADGE
    detail = ImageChecker.find_template(screen, tmpl, confidence=confidence)
    if detail is None:
        _log.debug('[识别] 未检测到 MVP 徽章')
        return None

    mvp_cy = detail.center[1]

    # 找到 y 坐标最近的舰船槽位
    best_slot = 0
    best_dist = abs(mvp_cy - _SHIP_SLOT_Y[0])
    for i in range(1, len(_SHIP_SLOT_Y)):
        dist = abs(mvp_cy - _SHIP_SLOT_Y[i])
        if dist < best_dist:
            best_dist = dist
            best_slot = i

    slot = best_slot + 1  # 1-indexed
    _log.info('[识别] MVP 位置: {} (conf={:.3f})', slot, detail.confidence)
    return slot


# ═══════════════════════════════════════════════════════════════════════════════
# 回调工厂
# ═══════════════════════════════════════════════════════════════════════════════
