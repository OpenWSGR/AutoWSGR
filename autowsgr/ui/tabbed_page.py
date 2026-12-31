"""标签页面统一检测层。

地图、建造、强化、任务、好友 五种页面共享同一种顶部标签栏布局::

    ┌──────────────────────────────────────────────────────────────┐
    │ ◁   [标签1]  标签2   标签3   ...                            │
    ├──────────────────────────────────────────────────────────────┤
    │                      内容区域                                │
    └──────────────────────────────────────────────────────────────┘

检测体系
--------

1. **标签栏探测** — 5 个固定位置，恰好 1 个蓝色 + 其余暗色
   → 确认为标签页，蓝色索引 = 激活标签 (0-4)

2. **模板匹配** — 对标签栏区域 (顶部 7.5%、左侧 76.5%，统一 729x40)
   先抹除实际截图上的随机气泡再二值化，与 5 个同为 729x40 的参考模板
   逐一比较覆盖度 (coverage)。5 个候选共用同一条带、同一分母；
   覆盖度最高且 > 0.6 者命中，全部不超过 0.6 视为识别失败。

模板匹配原理
------------

**气泡抹除**: 随机出现的「战利品」红底胶囊、「!」红胶囊与蓝色「完成」气泡
不属于固定标签内容。模板保留各套截图自然 OR 的结果，识别前仅在
实际截图副本上把这些气泡填成深色背景 (见 :func:`_erase_tab_badges`)。

**二值化**: ``cv2.adaptiveThreshold`` (高斯, blockSize=21, C=-5)
在局部邻域做亮度对比，能同时提取高亮激活标签文字与灰色非激活标签文字，
同时抑制暗色背景。

**覆盖度 (coverage)**: 测试图像白色像素中有多少在参考模板中也是白色::

    coverage = |test ∩ template| / |test|

覆盖度越高，说明测试图像的亮区域越接近该模板。
参考模板由多张截图 OR 合成 (建造与任务模板取自无气泡截图)，覆盖各标签激活状态。

标签与页面对应::

    索引  地图(5标签)  建造(4标签)  强化(3标签)  任务(5标签)  好友(4标签)
      0    出征         建造         强化         全部         好友
      1    演习         解装         改造         主线         申请
      2    远征         开发         技能          日常         添加
      3    战役         废弃          —           周常         推荐
      4    决战          —            —           限时          —

使用方式::

    from autowsgr.ui.tabbed_page import (
        TabbedPageType,
        is_tabbed_page,
        get_active_tab_index,
        identify_page_type,
        make_tab_checker,
    )

    screen = ctrl.screenshot()

    if is_tabbed_page(screen):
        idx = get_active_tab_index(screen)        # 0-4
        page = identify_page_type(screen)          # MAP / BUILD / FRIEND / ...

    # 用于 click_and_wait_for_page 的 checker
    checker = make_tab_checker(TabbedPageType.MAP, tab_index=2)
"""

from __future__ import annotations

import enum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from autowsgr.types import PageName
from autowsgr.vision import Color, PageMatch, PixelChecker


# from autowsgr.infra.logger import get_logger

# _log = get_logger('ui.tabbed')


if TYPE_CHECKING:
    from collections.abc import Callable


# ═══════════════════════════════════════════════════════════════════════════════
# 枚举
# ═══════════════════════════════════════════════════════════════════════════════


class TabbedPageType(enum.Enum):
    """标签页面类型。"""

    MAP = PageName.MAP
    BUILD = PageName.BUILD
    INTENSIFY = PageName.INTENSIFY
    MISSION = PageName.MISSION
    FRIEND = PageName.FRIEND


# ═══════════════════════════════════════════════════════════════════════════════
# 标签栏探测常量
# ═══════════════════════════════════════════════════════════════════════════════

TAB_PROBES: list[tuple[float, float]] = [
    (0.1539, 0.0472),
    (0.2719, 0.0625),
    (0.4039, 0.0528),
    (0.5359, 0.0500),
    (0.6641, 0.0500),
]
"""5 个固定标签栏探测点 (相对坐标)。

激活标签处显示蓝色 ≈ (15, 132, 228)，其余为深色 (max < 80)。
"""

TAB_BLUE = Color.of(15, 132, 228)
"""激活标签参考颜色 (RGB)。"""

TAB_BLUE_TOLERANCE: float = 35.0
"""蓝色探测容差 (欧几里得距离)。"""

TAB_DARK_MAX: int = 80
"""非激活探测点最大通道阈值 — 超过此值不算 "暗色"。"""


# ── 非激活标签参考暗色 ──

TAB_DARK = (22, 37, 62)
"""非激活标签探测点的参考暗色 (RGB)，用于测试截图构造。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 模板匹配常量与加载
# ═══════════════════════════════════════════════════════════════════════════════

_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / 'data' / 'images' / 'ui'
"""参考模板目录 (autowsgr/ui/templates/)。"""

_CROP_Y: float = 0.075
"""标签栏裁剪高度比例 (顶部 7.5%)。"""

_CROP_X_MAP: float = 0.765
"""统一条带裁剪宽度比例 (左侧 76.5%，对应标准宽度 729 px)。

需含第 5 个标签 (「决战」文字右缘 ≈0.7622、「限时」文字在 0.68~0.72)。
上界取 0.765 而非 0.78: 右侧资源计数器方框左缘在 rel 0.769，0.78 会把
方框切进条带，带来随状态出现/消失的非模板白像素。
"""

_STRIP_W: int = 729
"""统一条带与全部参考模板的标准宽度 (像素)。"""

_REF_H: int = 40
"""统一条带与全部参考模板的标准高度 (像素)。"""

_MATCH_THRESHOLD: float = 0.6
"""命中阈值: 5 个候选最高覆盖度严格大于该值才算识别成功。"""

_BADGE_BG = (22, 37, 62)
"""抹除气泡时填充的背景色 (RGB)，与非激活标签底色一致。"""

_BLUE_BADGE_X: tuple[float, float] = (0.462, 0.544)
"""蓝色「完成」气泡的相对水平范围 (固定位置)。"""

_ADAPTIVE_BLOCK: int = 21
"""自适应二值化块大小。"""

_ADAPTIVE_C: int = -5
"""自适应二值化常数 C (负值使更多像素变白)。"""


def _load_templates() -> dict[TabbedPageType, np.ndarray]:
    """从模板目录加载 5 个参考模板。

    模板均为 729x40 的二值 PNG (0/255)，由多套真实截图纯 OR 生成
    (建造与任务模板取自无气泡截图)。

    Returns
    -------
    dict[TabbedPageType, np.ndarray]
        布尔数组 (True = 白色像素)，形状均为 ``(_REF_H, _STRIP_W)``。
    """
    mapping = {
        TabbedPageType.MAP: 'map.png',
        TabbedPageType.BUILD: 'build.png',
        TabbedPageType.INTENSIFY: 'intensify.png',
        TabbedPageType.MISSION: 'mission.png',
        TabbedPageType.FRIEND: 'friend.png',
    }
    result: dict[TabbedPageType, np.ndarray] = {}
    for page_type, filename in mapping.items():
        path = _TEMPLATE_DIR / filename
        buf = np.frombuffer(path.read_bytes(), np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
        if img is None:
            raise RuntimeError(f'无法加载模板: {path}')
        result[page_type] = img[:, :_STRIP_W] > 0
    return result


# 模块级缓存 — 首次调用时加载
@lru_cache(maxsize=1)
def _get_templates() -> dict[TabbedPageType, np.ndarray]:
    """获取参考模板 (懒加载 + 缓存)。"""
    return _load_templates()


def _erase_tab_badges(screen: np.ndarray) -> np.ndarray:
    """抹除实际截图标签栏上的随机气泡，返回顶部区域 RGB 副本 (不改原图)。

    - 红底胶囊 (战利品、! 等): 提取红色连通域，外接框外扩后填深色背景；
    - 蓝色「完成」气泡: 按固定相对位置框填深色背景。
    """
    h, w = screen.shape[:2]
    ch = int(h * _CROP_Y)
    top = screen[:ch].copy()

    r = top[:, :, 0].astype(np.int16)
    g = top[:, :, 1].astype(np.int16)
    b = top[:, :, 2].astype(np.int16)
    red_mask = ((r > 120) & (r - g > 50) & (r - b > 50)).astype(np.uint8)
    red_d = cv2.dilate(red_mask, np.ones((5, 5), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(red_d, connectivity=8)

    scale = w / 1280.0
    min_area = max(12.0, 30.0 * scale * scale)
    min_dim = max(5, round(8 * scale))
    expand = max(2, round(4 * scale))
    strip_w = int(w * _CROP_X_MAP)
    for i in range(1, n):
        x0, y0, bw, bh, area = (int(v) for v in stats[i])
        if area < min_area or bw < min_dim or bh < min_dim or x0 < int(0.10 * w) or x0 >= strip_w:
            continue
        xa, xb = max(0, x0 - expand), min(strip_w, x0 + bw + expand)
        ya, yb = max(0, y0 - expand), min(ch, y0 + bh + expand)
        top[ya:yb, xa:xb] = _BADGE_BG

    top[0 : int(ch * 0.97), int(w * _BLUE_BADGE_X[0]) : int(w * _BLUE_BADGE_X[1])] = _BADGE_BG
    return top


def _binarize_tabbar(screen: np.ndarray) -> np.ndarray:
    """抹除顶部气泡后，将统一标签栏条带二值化并缩放到标准尺寸。

    步骤:

    1. 抹除截图顶部区域的气泡，再裁左侧 ``_CROP_X_MAP`` (76.5%)
    2. 转灰度
    3. 自适应阈值二值化 (高斯, blockSize=21, C=-5)
    4. 缩放到 ``_STRIP_W`` x ``_REF_H`` (729x40，最近邻插值)

    Parameters
    ----------
    screen:
        截图 (HxWx3, RGB)。
    Returns
    -------
    np.ndarray
        布尔数组 (729x40)，True = 白色像素。
    """
    w = screen.shape[1]
    top = _erase_tab_badges(screen)
    crop = top[:, : int(w * _CROP_X_MAP)]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    binary = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        _ADAPTIVE_BLOCK,
        _ADAPTIVE_C,
    )
    resized = cv2.resize(binary, (_STRIP_W, _REF_H), interpolation=cv2.INTER_NEAREST)
    return resized > 0


def _coverage(test: np.ndarray, template: np.ndarray) -> float:
    """计算覆盖度: 测试图像白色像素中有多少在模板中也是白色。

    ``coverage = |test ∩ template| / |test|``

    Parameters
    ----------
    test:
        测试图像布尔数组。
    template:
        参考模板布尔数组。

    Returns
    -------
    float
        覆盖度 [0.0, 1.0]。
    """
    test_sum = int(test.sum())
    if test_sum == 0:
        return 0.0
    return float((test & template).sum()) / test_sum


def score_all_pages(screen: np.ndarray) -> dict[TabbedPageType, float]:
    """在统一条带上对全部 5 个标签页面类型计算覆盖度。

    5 个模板均为 729x40，与按 ``_CROP_X_MAP`` 裁切并抹除气泡后的同一条
    二值条带比较，只二值化一次，分母完全一致。

    Parameters
    ----------
    screen:
        截图 (HxWx3, RGB)。

    Returns
    -------
    dict[TabbedPageType, float]
        页面类型 → 统一条带覆盖度 [0.0, 1.0]; 无模板时返回空字典。
    """
    templates = _get_templates()
    if not templates:
        return {}

    strip = _binarize_tabbar(screen)
    return {page_type: _coverage(strip, tmpl) for page_type, tmpl in templates.items()}


def _match_page_type(screen: np.ndarray) -> tuple[TabbedPageType, float] | None:
    """通过统一条带覆盖度识别标签页面类型。

    取 :func:`score_all_pages` 中覆盖度最高的候选，严格大于
    ``_MATCH_THRESHOLD`` (0.6) 才命中；若全部不超过 0.6 视为识别失败。

    Parameters
    ----------
    screen:
        截图 (HxWx3, RGB)。

    Returns
    -------
    tuple[TabbedPageType, float] | None
        ``(页面类型, 统一条带覆盖度)``；无命中时返回 ``None``。
    """
    scores = score_all_pages(screen)
    if not scores:
        return None
    best = max(scores, key=lambda page_type: scores[page_type])
    best_score = scores[best]
    if best_score > _MATCH_THRESHOLD:
        return best, best_score
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# 检测函数
# ═══════════════════════════════════════════════════════════════════════════════


def is_tabbed_page(screen: np.ndarray) -> bool:
    """判断截图是否为标签页面 (地图/建造/强化/任务 之一)。

    检测逻辑: 5 个标签栏探测点中恰好 1 个蓝色 + 其余全部暗色。

    Parameters
    ----------
    screen:
        截图 (HxWx3, RGB)。
    """
    blue_count = 0
    dark_count = 0
    for _i, (x, y) in enumerate(TAB_PROBES):
        pixel = PixelChecker.get_pixel(screen, x, y)
        is_blue = pixel.near(TAB_BLUE, TAB_BLUE_TOLERANCE)
        is_dark = max(pixel.r, pixel.g, pixel.b) < TAB_DARK_MAX
        # _log.debug(
        #     '[TabCheck] probe[{}] ({:.4f},{:.4f}) → ({},{},{}) blue={} dark={}',
        #     i, x, y, pixel.r, pixel.g, pixel.b, is_blue, is_dark,
        # )
        if is_blue:
            blue_count += 1
        elif is_dark:
            dark_count += 1
    result = blue_count == 1 and dark_count == len(TAB_PROBES) - 1
    # _log.debug('[TabCheck] blue={} dark={} → is_tabbed={}', blue_count, dark_count, result)
    return result


def get_active_tab_index(screen: np.ndarray) -> int | None:
    """获取当前激活标签的索引 (0-4)。

    Parameters
    ----------
    screen:
        截图 (HxWx3, RGB)。

    Returns
    -------
    int | None
        蓝色探测点的索引 (0-4)，未找到返回 ``None``。
    """
    for i, (x, y) in enumerate(TAB_PROBES):
        if PixelChecker.get_pixel(screen, x, y).near(TAB_BLUE, TAB_BLUE_TOLERANCE):
            return i
    return None


def identify_page_type(screen: np.ndarray) -> TabbedPageType | None:
    """识别截图对应的标签页面类型。

    两层检测:

    1. 标签栏验证 — 确认为标签页 (1 蓝 + 4 暗)
    2. 模板匹配 — 对标签栏区域二值化，与 5 个参考模板比较覆盖度

    Parameters
    ----------
    screen:
        截图 (HxWx3, RGB)。

    Returns
    -------
    TabbedPageType | None
        页面类型，非标签页返回 ``None``。
    """
    if not is_tabbed_page(screen):
        return None

    matched = _match_page_type(screen)
    return matched[0] if matched else None


def make_tab_checker(
    page_type: TabbedPageType,
    tab_index: int,
) -> Callable[[np.ndarray], bool]:
    """创建用于 :func:`click_and_wait_for_page` 的标签页验证函数。

    返回的函数检查:
    1. 页面类型匹配
    2. 激活标签索引匹配

    Parameters
    ----------
    page_type:
        期望的页面类型。
    tab_index:
        期望的激活标签索引 (0-4)。
    """

    def _check(screen: np.ndarray) -> bool:
        return identify_page_type(screen) == page_type and get_active_tab_index(screen) == tab_index

    return _check


def make_page_checker(
    page_type: TabbedPageType,
) -> Callable[[np.ndarray], bool]:
    """创建仅检查页面类型的验证函数 (不限定具体标签)。

    Parameters
    ----------
    page_type:
        期望的页面类型。
    """

    def _check(screen: np.ndarray) -> bool:
        return identify_page_type(screen) == page_type

    return _check


def check_tabbed_page(screen: np.ndarray, page_type: TabbedPageType) -> PageMatch:
    """识别截图是否为指定标签页面类型,返回带覆盖度分数的 :class:`PageMatch`。

    供 5 个标签页面 (地图/建造/强化/任务/好友) 的 ``is_current_page`` 注册到
    :func:`~autowsgr.ui.page.register_page` 使用:把两层检测
    (标签栏验证 + 模板覆盖度) 的结果统一为 ``score``,让页面注册中心
    能在候选集内按分数排序、消歧。

    Parameters
    ----------
    screen:
        截图 (HxWx3, RGB)。
    page_type:
        期望的页面类型。

    Returns
    -------
    PageMatch
        ``matched=True`` 时 ``score`` 为该页面在统一 729 宽条带上的覆盖度 (0.6, 1.0]。
    """
    page_name = str(page_type.value)
    if not is_tabbed_page(screen):
        return PageMatch(name=page_name, matched=False, score=0.0)
    matched = _match_page_type(screen)
    if matched is None or matched[0] != page_type:
        return PageMatch(name=page_name, matched=False, score=0.0)
    return PageMatch(name=page_name, matched=True, score=matched[1])
