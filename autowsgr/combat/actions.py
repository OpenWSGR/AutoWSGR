"""战斗操作函数 — 封装所有战斗中的点击与检测操作。

包含:
  - 坐标常量 (Coords)
  - UI 点击操作 (click_*)
  - 血量检测辅助 (check_blood)
  - 图像检查与识别 (image_exist, click_image, get_ship_drop)

所有函数为无状态的纯操作，接收必要的对象参数后直接作用。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from autowsgr.image_resources import CombatTemplates, TemplateKey, Templates
from autowsgr.image_resources.keys import RESULT_GRADE_KEYS
from autowsgr.infra import get_logger
from autowsgr.types import FightCondition, Formation, RepairMode, ShipDamageState
from autowsgr.ui.battle.blood import classify_blood
from autowsgr.vision import ImageChecker, PixelChecker

from .recognition import (
    RESULT_BLOOD_BAR_PROBE,
    has_item_menu,
    recognize_enemy_formation,
    recognize_enemy_ships,
    recognize_ship_drop,
)
from .recognizer import CombatRecognitionTimeoutError


if TYPE_CHECKING:
    from numpy import ndarray

    from autowsgr.emulator import AndroidController
    from autowsgr.vision import ImageMatchDetail
    from autowsgr.vision.ocr import OCREngine


_log = get_logger('combat')


class Coords:
    """战斗中使用的所有坐标常量（相对值）。"""

    # ── 出征 ──
    START_MARCH = (0.938, 0.926)
    """开始出征按钮。"""

    # ── 索敌阶段 ──
    RETREAT = (0.705, 0.911)
    """撤退按钮（索敌成功界面）。"""

    ENTER_FIGHT = (0.891, 0.928)
    """进入战斗按钮（索敌成功界面）。"""

    # ── 前进 / 回港 ──
    PROCEED_YES = (0.339, 0.648)
    """前进按钮。"""

    PROCEED_NO = (0.641, 0.648)
    """回港按钮。"""

    # ── 夜战 ──
    NIGHT_YES = (0.339, 0.648)
    """追击（进入夜战）。"""

    NIGHT_NO = (0.641, 0.648)
    """撤退（不进入夜战）。"""

    # ── 结算 ──
    CLICK_RESULT = (0.953, 0.954)
    """点击战果页面继续。"""

    # ── 驻防 ──
    GARRISON_CANCEL = (0.624, 0.565)
    """驻防取消按钮 (与强化/解装确认弹窗取消钮 ≈(0.62, 0.57) 同布局)。"""

    # ── 加速点击 ──
    SPEED_UP_NORMAL = (0.260, 0.963)
    """常规战移动加速点击。"""

    SPEED_UP_BATTLE = (0.396, 0.963)
    """战役加速点击 / 跳过导弹动画。"""

    # ── 旗舰大破 ──
    FLAGSHIP_CONFIRM = (0.500, 0.500)
    """旗舰大破确认（点击图片）。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 操作函数
# ═══════════════════════════════════════════════════════════════════════════════


def click_start_march(device: AndroidController) -> None:
    """点击出征按钮。"""
    device.click(*Coords.START_MARCH)


def click_retreat(device: AndroidController) -> None:
    """点击撤退按钮（索敌成功界面）。"""
    device.click(*Coords.RETREAT)
    time.sleep(0.2)


def click_enter_fight(device: AndroidController) -> None:
    """点击进入战斗（索敌成功界面）。"""
    time.sleep(0.5)
    device.click(*Coords.ENTER_FIGHT)
    time.sleep(0.2)


def click_formation(device: AndroidController, formation: Formation) -> None:
    """选择阵型。

    Parameters
    ----------
    device:
        设备控制器。
    formation:
        目标阵型。
    """
    _log.debug('[Action] 选择阵型: {} ({})', formation.name, formation.value)
    x, y = formation.relative_position
    device.click(x, y)
    time.sleep(2.0)


def click_fight_condition(device: AndroidController, condition: FightCondition) -> None:
    """选择战况。
    Parameters
    ----------
    device:
        设备控制器。
    condition:
        目标战况。
    """
    x, y = condition.relative_click_position

    # 选择战况后，舰队会在地图上移动，不能添加延迟，否则会出现识别不到下一个点的问题
    device.click(x, y, delay=False)


def click_night_battle(device: AndroidController, pursue: bool) -> None:
    """夜战选择。

    Parameters
    ----------
    device:
        设备控制器。
    pursue:
        ``True`` = 追击（进入夜战），``False`` = 撤退。
    """
    _log.debug('[Action] 夜战选择: {}', '追击' if pursue else '撤退')
    if pursue:
        device.click(*Coords.NIGHT_YES)
    else:
        device.click(*Coords.NIGHT_NO)


def click_proceed(device: AndroidController, go_forward: bool) -> None:
    """继续前进 / 回港选择。

    Parameters
    ----------
    device:
        设备控制器。
    go_forward:
        ``True`` = 前进，``False`` = 回港。
    """
    _log.debug('[Action] 继续前进: {}', '前进' if go_forward else '回港')
    if go_forward:
        device.click(*Coords.PROCEED_YES)
    else:
        device.click(*Coords.PROCEED_NO)


def click_result(device: AndroidController) -> None:
    """点击战果页面继续。"""
    device.click(*Coords.CLICK_RESULT)


def click_garrison_cancel(device: AndroidController) -> None:
    """点击驻防取消按钮 (回港)。"""
    device.click(*Coords.GARRISON_CANCEL)


SPEED_UP_INTERVAL = 0.05
RESOURCE_CONFIRM_DELAY = 0.25


def click_speed_up(
    device: AndroidController, *, battle_mode: bool = False, wait_before: bool = True
) -> None:
    """点击加速（移动中或战役中）。

    Parameters
    ----------
    device:
        设备控制器。
    battle_mode:
        ``True`` 使用战役加速坐标，``False`` 使用常规战坐标。
    wait_before:
        由轮询定时器保证间隔时传入 ``False``，避免重复等待。
    """
    coords = Coords.SPEED_UP_BATTLE if battle_mode else Coords.SPEED_UP_NORMAL

    # 由于加速过快可能导致卡顿, 增加极短延迟以确保点击生效
    if wait_before:
        time.sleep(SPEED_UP_INTERVAL)
    device.click(*coords, delay=False)


def click_skip_missile_animation(device: AndroidController) -> None:
    """跳过导弹支援动画。"""

    # 快速点击不需要增加操作后的 delay
    device.click(*Coords.SPEED_UP_BATTLE, delay=False)
    time.sleep(1)
    device.click(*Coords.SPEED_UP_BATTLE, delay=False)


# ═══════════════════════════════════════════════════════════════════════════════
# 血量检测辅助
# ═══════════════════════════════════════════════════════════════════════════════


def check_blood(
    ship_stats: list[ShipDamageState],
    proceed_stop: RepairMode | list[RepairMode],
) -> bool:
    """检查血量是否满足继续前进条件。

    Parameters
    ----------
    ship_stats:
        我方血量状态（0-indexed，长度 6）。
    proceed_stop:
        停止条件。可以是:
        - 单个 RepairMode: 所有位置一致的阈值
        - 列表(6个): 每个位置不同的阈值

        ``RepairMode.moderate_damage`` (1) 表示中破及以上停止,
        ``RepairMode.severe_damage`` (2) 表示大破及以上停止。

    Returns
    -------
    bool
        ``True`` = 可以继续前进，``False`` = 应当回港。
    """
    rules = [proceed_stop] * 6 if isinstance(proceed_stop, RepairMode) else proceed_stop

    for i in range(min(len(ship_stats), len(rules))):
        stat = ship_stats[i]
        rule = rules[i]

        if stat == ShipDamageState.NO_SHIP:
            continue
        if stat >= rule:
            return False
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# 图像检查与识别函数（接收 device 和 template_key，内部完成匹配）
# ═══════════════════════════════════════════════════════════════════════════════


def image_exist(device: AndroidController, template_key: TemplateKey, confidence: float) -> bool:
    """检查模板是否存在于当前截图中。

    Parameters
    ----------
    device:
        设备控制器。
    template_key:
        模板标识符。
    confidence:
        匹配置信度 (0.0-1.0)。

    Returns
    -------
    bool
        ``True`` = 模板存在，``False`` = 不存在。
    """
    screen = device.screenshot()
    if isinstance(template_key, str):
        template_key = TemplateKey(template_key)
    templates = template_key.templates
    return ImageChecker.find_any(screen, templates, confidence=confidence) is not None


def click_image(device: AndroidController, template_key: TemplateKey, timeout: float) -> bool:
    """等待并点击模板图像中心。

    Parameters
    ----------
    device:
        设备控制器。
    template_key:
        模板标识符。
    timeout:
        最大等待时间（秒）。

    Returns
    -------
    bool
        ``True`` = 成功点击，``False`` = 超时未找到。
    """

    if isinstance(template_key, str):
        template_key = TemplateKey(template_key)
    deadline = time.time() + timeout
    while time.time() < deadline:
        screen = device.screenshot()
        templates = template_key.templates
        detail = ImageChecker.find_any(screen, templates, confidence=0.8)
        if detail is not None:
            device.click(*detail.center)
            return True
        time.sleep(0.3)
    return False


# 斜排星标在 540p 至 1440p 的归一化中心。逐个核对，避免放行星标之间的物品。
_DROP_STARS = ((0.792, 0.320), (0.824, 0.295), (0.857, 0.270), (0.888, 0.246))


def get_ship_drop(device: AndroidController, ocr: OCREngine) -> str | None:
    """获取掉落舰船名称。

    Parameters
    ----------
    device:
        设备控制器。

    Returns
    -------
    str | None
        掉落的舰船名称，或 ``None`` 如果未获取到。
    """

    screen = device.screenshot()
    # GET_SHIP 阶段也接收物品页。用舰名 OCR 的同一帧排除物品，避免将物品文字
    # 模糊纠正为有效舰名；不能用检测阶段的旧帧判断当前 OCR 的来源。
    if has_item_menu(screen):
        return None
    stars = ImageChecker.find_all_occurrences(screen, CombatTemplates.GET_ITEM, confidence=0.8)
    for match in stars:
        x, y = match.center
        if not any(abs(x - sx) <= 0.005 and abs(y - sy) <= 0.008 for sx, sy in _DROP_STARS):
            return None
    result = recognize_ship_drop(screen, ocr, require_exact=bool(stars))
    if result.ship_name:
        _log.info('[Combat] 掉落识别: {} ({})', result.ship_name, result.ship_type or '未知')
    return result.ship_name


# ═══════════════════════════════════════════════════════════════════════════════
# 敌方识别函数
# ═══════════════════════════════════════════════════════════════════════════════


def get_enemy_info(device: AndroidController, mode: str = 'fight') -> dict[str, int]:
    """识别敌方舰类编成。

    Parameters
    ----------
    device:
        设备控制器。
    mode:
        战斗模式 (``"fight"`` 或 ``"exercise"``)。

    Returns
    -------
    dict[str, int]
        敌方编成信息，如 ``{"BB": 2, "CV": 1, ...}``。
    """
    screen = device.screenshot()
    return recognize_enemy_ships(screen, mode=mode)


def get_enemy_formation(device: AndroidController, ocr_engine: OCREngine | None) -> str:
    """OCR 识别敌方阵型。
    Returns
    -------
    str
        敌方阵型名称，如 ``"单纵阵"``；若无 OCR 引擎则返回空字符串。
    """
    if ocr_engine is None:
        return ''
    screen = device.screenshot()
    return recognize_enemy_formation(screen, ocr_engine)


def detect_result_grade(device: AndroidController) -> str:
    """从战果结算截图识别评级 (SS/S/A/B/C/D)。
    Returns
    -------
    str
        战果等级。
    """
    retry = 0
    while retry < 5:
        screen = device.screenshot()
        for grade, key in RESULT_GRADE_KEYS.items():
            templates = key.templates
            if ImageChecker.find_any(screen, templates, confidence=0.8) is not None:
                return grade
        time.sleep(0.25)
        retry += 1
    raise CombatRecognitionTimeoutError('战果等级识别超时: 5 次尝试未识别到有效等级')


def detect_ship_stats(
    device: AndroidController,
    pre_battle_stats: list[ShipDamageState],
) -> list[ShipDamageState]:
    """战斗结算页检测我方舰队血量状态。
    Parameters
    ----------
    pre_battle_stats:
        战斗开始前的血量状态（0-indexed，长度 6）。
        若对应位置为 :attr:`ShipDamageState.NO_SHIP`，则无论检测结果如何
        都保持无舰船状态。

    Returns
    -------
    list[ShipDamageState]
        长度 6 的列表（0-indexed）。
    """
    screen = device.screenshot()
    result: list[ShipDamageState] = [ShipDamageState.NORMAL] * 6

    for slot, (x, y) in RESULT_BLOOD_BAR_PROBE.items():
        if pre_battle_stats[slot] == ShipDamageState.NO_SHIP:
            result[slot] = ShipDamageState.NO_SHIP
            continue
        pixel = PixelChecker.get_pixel(screen, x, y)
        result[slot] = classify_blood(pixel)

    _log.info('[Combat] 结算页血量检测: {}', [s.name for s in result])
    return result


def find_resource_confirm(screen: ndarray) -> ImageMatchDetail | None:
    """检查当前地图帧是否有资源确认按钮。"""
    return ImageChecker.find_any(screen, [Templates.Confirm.CONFIRM_1], confidence=0.75)


def click_resource_confirm(device: AndroidController, detail: ImageMatchDetail) -> None:
    """点击已复核的资源确认按钮，随后立即继续观察地图。"""
    device.click(*detail.center, delay=False)
    _log.info(
        "[Combat] 点掉资源确认弹窗: '{}' ({:.4f}, {:.4f})",
        detail.template_name,
        *detail.center,
    )


def dismiss_resource_confirm(device: AndroidController, screen: ndarray) -> None:
    """单次截图调用的兼容入口。战斗轮询使用可取消的定时确认。"""
    detail = find_resource_confirm(screen)
    if detail is not None:
        time.sleep(RESOURCE_CONFIRM_DELAY)
        click_resource_confirm(device, detail)
