"""地图数据 — 地图数据库、坐标常量、OCR 解析。

从 ``map_page.py`` 中分离的纯数据与解析逻辑，供 ``MapPage`` 及其他模块引用。
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass

from autowsgr.infra.logger import get_logger
from autowsgr.vision import Color, MatchStrategy, PixelRule, PixelSignature


_log = get_logger('ui')

# ═══════════════════════════════════════════════════════════════════════════════
# 数据类
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True, slots=True)
class MapIdentity:
    """地图标识信息 (通过 OCR 解析地图标题得到)。

    Attributes
    ----------
    chapter:
        章节号 (1-9)。
    map_num:
        关卡号 (如 1-6)。
    name:
        地图名称，如 ``"南大洋群岛"``。
    raw_text:
        OCR 原始文本。
    """

    chapter: int
    map_num: int
    name: str
    raw_text: str


# ═══════════════════════════════════════════════════════════════════════════════
# 地图数据库
# ═══════════════════════════════════════════════════════════════════════════════

MAP_DATABASE: dict[tuple[int, int], str] = {
    # 第一章：母港周边哨戒
    (1, 1): '母港附近海域',
    (1, 2): '东北防线海域',
    (1, 3): '仁州附近海域',
    (1, 4): '深海仁州基地',
    (1, 5): '乌兰巴托附近水域',
    # 第二章：扶桑海域攻略
    (2, 1): '扶桑西部海域',
    (2, 2): '扶桑西南海域',
    (2, 3): '扶桑南部海域',
    (2, 4): '深海扶桑基地',
    (2, 5): '深海前哨核心地区',
    (2, 6): '深海前哨北方地区',
    # 第三章：星洲海峡突破
    (3, 1): '母港南部海域',
    (3, 2): '东南群岛（1）',
    (3, 3): '东南群岛（2）',
    (3, 4): '星洲海峡',
    # 第四章：西行航线开辟
    (4, 1): '克拉代夫东部海域',
    (4, 2): '克拉代夫西部海域',
    (4, 3): '泪之扉附近海域',
    (4, 4): '泪之扉防线',
    # 第五章：地中海死斗
    (5, 1): '塞浦路斯附近海域',
    (5, 2): '克里特附近海域',
    (5, 3): '马耳他附近海域',
    (5, 4): '直布罗陀东部海域',
    (5, 5): '直布罗陀要塞',
    # 第六章：北海风暴
    (6, 1): '洛里昂南部海域',
    (6, 2): '英吉利海峡',
    (6, 3): '斯卡帕湾',
    (6, 4): '丹麦海峡',
    # 第七章：比斯开湾战役
    (7, 1): '比斯开湾',
    (7, 2): '马德拉海域',
    (7, 3): '亚速尔海域',
    (7, 4): '百慕大三角附近海域',
    (7, 5): '百慕大三角防波堤',
    # 第八章：新大陆海域鏖战
    (8, 1): '百慕大中心海域',
    (8, 2): '百慕大南群岛',
    (8, 3): '北加勒比海域',
    (8, 4): '东部海岸群岛',
    (8, 5): '地峡海湾',
    # 第九章：南狭长海域
    (9, 1): '地峡外海',
    (9, 2): '大洋南湾',
    (9, 3): '南入海口海域',
    (9, 4): '河口外海',
    (9, 5): '南大洋群岛',
    # 第十章：极地水域
    (10, 1): '极地海峡',
}
"""已知地图 (章节, 关卡号) → 名称。"""

CHAPTER_MAP_COUNTS: dict[int, int] = {}
"""每章含有的地图数量 (自动从 MAP_DATABASE 推算)。"""

for _ch, _mn in MAP_DATABASE:
    CHAPTER_MAP_COUNTS[_ch] = max(CHAPTER_MAP_COUNTS.get(_ch, 0), _mn)


TOTAL_CHAPTERS: int = 10
"""总章节数。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 参考颜色 (RGB)
# ═══════════════════════════════════════════════════════════════════════════════

EXPEDITION_NOTIF_COLOR = Color.of(245, 88, 47)
"""远征通知颜色 — 橙红色圆点 (标签栏通知)。"""

EXPEDITION_TOLERANCE = 40.0
"""远征通知检测颜色容差 (稍宽松以适应动画)。"""

EXPEDITION_READY_COLOR = Color.of(253, 228, 66)
"""远征槽位就绪颜色 — 黄色 (表示该槽位远征已完成)。"""

EXPEDITION_IDLE_COLOR = Color.of(38, 147, 250)
"""远征槽位空闲颜色 — 蓝色 (表示该槽位无远征或进行中)。"""

DIFFICULTY_EASY_COLOR = Color.of(29, 139, 234)
"""难度按钮「简单」状态颜色 — 蓝色。"""

DIFFICULTY_HARD_COLOR = Color.of(141, 46, 52)
"""难度按钮「困难」状态颜色 — 红色。"""

EXPEDITION_SLOT_TOLERANCE = 30.0
"""远征槽位颜色检测容差。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 探测坐标
# ═══════════════════════════════════════════════════════════════════════════════

EXPEDITION_NOTIF_PROBE: tuple[float, float] = (0.4953, 0.0213)
"""远征通知探测点。有远征完成时显示橙色 ≈ (245, 88, 47)。"""

EXPEDITION_BONUS_PROBE: tuple[float, float] = (514 / 960, 11 / 540)
"""「大成功 x2」长徽章右侧探测点；与通知点同时为红色时排除误报。

沿用 #286 的第二探测点，并转换为相对坐标以适配不同分辨率。
"""

EXPEDITION_SLOT_PROBES: list[tuple[float, float]] = [
    (0.8516, 0.2736),
    (0.8531, 0.4736),
    (0.8539, 0.6667),
    (0.8547, 0.8694),
]
"""远征面板 4 个槽位的检测点。

黄色 ≈ (253, 228, 66) 表示远征完成可收取，
蓝色 ≈ (38, 147, 250) 表示无远征或进行中。
"""

TITLE_CROP_REGION: tuple[float, float, float, float] = (0.7, 0.18, 0.9, 0.215)
"""地图标题 OCR 裁切区域 (x1, y1, x2, y2)。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 侧边栏参数 — 章节检测与导航
# ═══════════════════════════════════════════════════════════════════════════════

SIDEBAR_SCAN_X: float = 0.08
"""侧边栏竖向扫描 x 坐标。"""

SIDEBAR_SCAN_Y_RANGE: tuple[float, float] = (0.12, 0.88)
"""侧边栏竖向扫描 y 范围 (min, max)。"""

SIDEBAR_SCAN_STEP: float = 0.01
"""侧边栏扫描步长。"""

SIDEBAR_BRIGHTNESS_THRESHOLD: int = 150
"""选中章节的亮度阈值 (R+G+B)。"""

CHAPTER_SPACING: float = 0.12
"""章节条目之间的 y 间距 (估算值)。"""

SIDEBAR_CLICK_X: float = 0.10
"""侧边栏点击的 x 坐标。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 点击坐标
# ═══════════════════════════════════════════════════════════════════════════════

CLICK_BACK: tuple[float, float] = (0.022, 0.058)
"""回退按钮 (◁)。"""

CHAPTER_NAV_DELAY: float = 0.5
"""章节切换后等待动画的延迟 (秒)。"""

CHAPTER_NAV_MAX_ATTEMPTS: int = 20
"""章节导航最大尝试次数。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════════════════════════════


def parse_map_title(text: str) -> MapIdentity | None:
    """解析地图标题文本。

    支持以下格式::

        "9-5南大洋群岛"    "9-5/南大洋群岛"
        "9 - 5 南大洋群岛" "9-5"

    常规海域的章节号和关卡号均为 **1 位数字** (1-9, 1-6)。
    若 OCR 将地图名首字误拼到数字后 (如 ``"9-51南大洋群岛"``),
    则通过 :data:`MAP_DATABASE` 校正。

    Parameters
    ----------
    text:
        OCR 识别出的原始文本。

    Returns
    -------
    MapIdentity | None
        解析成功返回地图信息，失败返回 ``None``。
    """
    # ── 第 1 步: 单位数/双位数匹配 ──
    m = re.search(r'(\d{1,2})\s*[--—]\s*(\d)\s*[/]?\s*(.*)', text)
    if m:
        chapter = int(m.group(1))
        map_num = int(m.group(2))
        name = m.group(3).strip()

        # OCR 粘连修正: 名称开头可能残留数字
        cleaned_name = re.sub(r'^\d+', '', name).strip()

        db_name = MAP_DATABASE.get((chapter, map_num))
        if db_name is not None:
            name = db_name
        elif cleaned_name != name:
            _log.debug(
                "[UI] OCR 名称残留数字: '{}' → '{}'",
                name,
                cleaned_name,
            )
            name = cleaned_name

        return MapIdentity(
            chapter=chapter,
            map_num=map_num,
            name=name,
            raw_text=text,
        )

    # ── 第 2 步: 多位数匹配 + 校正 ──
    m = re.search(r'(\d+)\s*[--—]\s*(\d+)\s*[/]?\s*(.*)', text)
    if not m:
        return None

    raw_chapter = int(m.group(1))
    raw_map_num = int(m.group(2))
    raw_name = m.group(3).strip()

    # 尝试将多位数 map_num 拆成 "首位 + 剩余" 进行校正
    if raw_map_num >= 10 and 1 <= raw_chapter <= TOTAL_CHAPTERS:
        map_str = str(raw_map_num)
        candidate = int(map_str[0])

        if (raw_chapter, candidate) in MAP_DATABASE:
            db_name = MAP_DATABASE[(raw_chapter, candidate)]
            _log.debug(
                "[UI] OCR 校正: '{}'→{}-{} '{}' (数据库: '{}')",
                text,
                raw_chapter,
                candidate,
                raw_name,
                db_name,
            )
            return MapIdentity(
                chapter=raw_chapter,
                map_num=candidate,
                name=db_name,
                raw_text=text,
            )

    # 无法校正，返回原始解析结果
    return MapIdentity(
        chapter=raw_chapter,
        map_num=raw_map_num,
        name=raw_name,
        raw_text=text,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 地图页面点击坐标
# ═══════════════════════════════════════════════════════════════════════════════

# ── 战役坐标 ──

CAMPAIGN_POSITIONS: dict[int, tuple[float, float]] = {
    1: (0.17, 0.5),  # 驱逐
    2: (0.34, 0.5),  # 巡洋
    3: (0.51, 0.5),  # 战列
    4: (0.68, 0.5),  # 航母
    5: (0.85, 0.5),  # 潜艇
}
"""5 种战役类型的点击位置。"""

CAMPAIGN_CORE_CROPS = tuple(
    (x / 1280, 90 / 720, (x + 75) / 1280, 121 / 720) for x in (153, 303, 453, 603, 753)
)
"""顶部五格改造核心库存，顺序同战役编号。数字间距与下方关卡间距不同。"""


CLICK_DIFFICULTY: tuple[float, float] = (0.800, 0.130)
"""切换难度。"""

CAMPAIGN_REMAIN_CROP: tuple[float, float, float, float] = (0.08, 0.82, 0.25, 0.92)
"""战役剩余次数 OCR 裁剪区域 (第一列战役的底部文本区)。"""


# ── 出征地图节点切换 ──

CLICK_MAP_NEXT: tuple[float, float] = (937 / 960, 277 / 540)
"""出征面板中地图节点向右切换 (→)。"""

CLICK_MAP_PREV: tuple[float, float] = (247 / 960, 277 / 540)
"""出征面板中地图节点向左切换 (←)。"""

CLICK_ENTER_SORTIE: tuple[float, float] = (0.625, 0.556)
"""出征面板中点击地图节点进入出征准备。"""

# ── 决战面板进入 ──

CLICK_ENTER_DECISIVE: tuple[float, float] = (0.12, 0.209)
"""从地图页「决战」面板点击进入决战总览页。"""

# ── 出征地图节点 ──

MAP_NODE_POSITIONS: dict[int, tuple[float, float]] = {
    1: (0.500, 0.200),
    2: (0.500, 0.350),
    3: (0.500, 0.500),
    4: (0.500, 0.650),
    5: (0.500, 0.800),
}
"""出征面板中各地图节点的点击位置 (1-5, 从上到下)。"""

# ── 演习坐标 ──

RIVAL_POSITIONS: list[tuple[float, float]] = [
    (0.800, 0.222),
    (0.800, 0.444),
    (0.800, 0.667),
    (0.800, 0.889),
]
"""演习面板中 4 个对手位置的「挑战」按钮。"""

CLICK_CHALLENGE: tuple[float, float] = (0.800, 0.500)
"""演习面板 — 通用挑战按钮。"""

# ── 演习 — 对手挑战状态检测 ──

EXERCISE_CHALLENGE_COLOR = Color.of(33, 132, 226)
"""演习挑战按钮颜色 — 蓝色 (表示可挑战)。"""

EXERCISE_CHALLENGE_TOLERANCE: float = 50.0
"""演习挑战按钮颜色检测容差。"""

EXERCISE_ARROW_GRAY = Color.of(177, 171, 176)
"""演习列表上下箭头灰色 (表示已到顶/底端)。"""

EXERCISE_ARROW_TOLERANCE: float = 60.0
"""演习箭头灰色检测容差。"""

EXERCISE_ARROW_UP_PROBE: tuple[float, float] = (933 / 960, 59 / 540)
"""演习列表上箭头探测点 (~0.9719, 0.1093)。灰色说明已在顶部。"""

EXERCISE_ARROW_DOWN_PROBE: tuple[float, float] = (933 / 960, 489 / 540)
"""演习列表下箭头探测点 (~0.9719, 0.9056)。灰色说明已在底部。"""

EXERCISE_CHALLENGE_PROBES: list[tuple[float, float]] = [
    (770 / 960, (1 * 110 - 10) / 540),  # 位置 1: (~0.8021, 0.1852)
    (770 / 960, (2 * 110 - 10) / 540),  # 位置 2: (~0.8021, 0.3889)
    (770 / 960, (3 * 110 - 10) / 540),  # 位置 3: (~0.8021, 0.5926)
    (770 / 960, (4 * 110 - 10) / 540),  # 位置 4: (~0.8021, 0.7963)
]
"""演习面板 4 个可见对手位置的挑战按钮探测点。

屏幕一次显示 4 个对手, 第 5 个需要滚动才能看到。
"""

EXERCISE_SWIPE_TO_TOP: tuple[float, float, float, float] = (
    800 / 960,
    200 / 540,
    800 / 960,
    400 / 540,
)
"""演习列表滑动: 上滑至顶部 (起点→终点)。"""

EXERCISE_SWIPE_TO_BOTTOM: tuple[float, float, float, float] = (
    800 / 960,
    400 / 540,
    800 / 960,
    200 / 540,
)
"""演习列表滑动: 下滑至底部 (起点→终点)。"""

EXERCISE_CLICK_RIVAL_INFO: tuple[float, float] = (665 / 960, 400 / 540)
"""演习对手信息页 — 刷新对手阵容按钮 (~0.6927, 0.7407)。"""

EXERCISE_CLICK_START_BATTLE: tuple[float, float] = (804 / 960, 390 / 540)
"""对手舰队详情右下角的「挑战」按钮。"""

EXERCISE_CLOSE_INFO = (879 / 960, 136 / 540)
"""对手舰队详情右上角的关闭按钮。"""


def _exercise_button(y: float) -> PixelSignature:
    """列表和详情的「挑战」按钮都在文字两侧取色，容许一个点失真。"""
    return PixelSignature(
        name='演习-挑战',
        rules=[
            PixelRule(x, y + dy, EXERCISE_CHALLENGE_COLOR, EXERCISE_CHALLENGE_TOLERANCE)
            for x in (770 / 960, 850 / 960)
            for dy in (0, 8 / 540)
        ],
        strategy=MatchStrategy.COUNT,
        threshold=3,
    )


EXERCISE_CHALLENGE_BUTTONS = tuple(_exercise_button(y) for _, y in EXERCISE_CHALLENGE_PROBES)
EXERCISE_INFO_CHALLENGE = _exercise_button(EXERCISE_CLICK_START_BATTLE[1])

EXERCISE_INFO_HEADER = PixelSignature(
    name='对手舰队详情',
    rules=[
        PixelRule.of(270 / 960, 135 / 540, (5, 91, 167)),
        PixelRule.of(845 / 960, 135 / 540, (5, 91, 167)),
        PixelRule.of(*EXERCISE_CLOSE_INFO, (223, 223, 223), tolerance=50),
        PixelRule.of(80 / 960, 210 / 540, (236, 236, 236)),
    ],
)

EXERCISE_INFO_RESULT = PixelSignature(
    name='演习-挑战结果',
    # 灰色结果栏代替了刷新和挑战按钮。避开中间的文字和右侧蓝色评级。
    rules=[
        PixelRule.of(x / 960, y / 540, (213, 213, 213), tolerance=25)
        for x, y in ((720, 390), (760, 384), (810, 410), (870, 384))
    ],
)

EXERCISE_SWIPE_DELAY: float = 0.8
"""演习列表滑动后等待动画的延迟 (秒)。"""

# ── 远征 ──

CLICK_EXPEDITION_SKIP: tuple[float, float] = (0.76, 0.5)
"""屏幕右侧 — 用于跳过远征动画。"""

# ── 战利品/舰船获取数量 OCR 裁切区域 ──

LOOT_COUNT_CROP: tuple[float, float, float, float] = (0.804, 0.025, 0.863, 0.065)
"""战利品获取数量 OCR 裁切区域 (x1, y1, x2, y2)。

对应出征面板右上角的胖次获取计数, 格式如 ``X/50``.
仅解析 ``/`` 前的数字部分, 分母固定为 50.
"""

SHIP_COUNT_CROP: tuple[float, float, float, float] = (0.904, 0.025, 0.975, 0.064)
"""舰船获取数量 OCR 裁切区域 (x1, y1, x2, y2)。

对应出征面板右上角的舰船获取计数, 格式如 ``X/500``.
仅解析 ``/`` 前的数字部分, 分母固定为 500.
"""

# ═══════════════════════════════════════════════════════════════════════════════
# 面板枚举及映射
# ═══════════════════════════════════════════════════════════════════════════════


class MapPanel(enum.Enum):
    """地图页面顶部导航面板。"""

    SORTIE = '出征'
    EXERCISE = '演习'
    EXPEDITION = '远征'
    BATTLE = '战役'
    DECISIVE = '决战'


PANEL_LIST: list[MapPanel] = list(MapPanel)
"""面板枚举值列表 — 索引与标签栏探测位置一一对应。"""

PANEL_TO_INDEX: dict[MapPanel, int] = {panel: i for i, panel in enumerate(PANEL_LIST)}

CLICK_PANEL: dict[MapPanel, tuple[float, float]] = {
    MapPanel.SORTIE: (0.1844, 0.0514),
    MapPanel.EXERCISE: (0.3156, 0.0500),
    MapPanel.EXPEDITION: (0.4422, 0.0514),
    MapPanel.BATTLE: (0.5750, 0.0458),
    MapPanel.DECISIVE: (0.6984, 0.0514),
}
"""面板标签点击位置。"""
