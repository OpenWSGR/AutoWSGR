"""任务页面识别 - 按钮扫描、OCR 识别、模糊匹配。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import cv2
import numpy as np

from autowsgr.ui.mission_page.data import (
    BUTTON_SCAN_ROI,
    CLAIM_B_MAX,
    CLAIM_G_MIN,
    CLAIM_R_MIN,
    CLUSTER_GAP,
    GOTO_COLOR,
    GOTO_TOLERANCE,
    MIN_CLUSTER_SIZE,
    NAME_CROP_MIN_Y,
    NAME_ROI_X1,
    NAME_ROI_X2,
    NAME_ROI_Y_PAD,
    NAME_Y_OFFSET,
    OCR_CONFIDENCE_MIN,
    PROGRESS_RE,
    PROGRESS_ROI_X1,
    PROGRESS_ROI_X2,
    SCAN_X,
    SCAN_Y_STEP,
    WIDE_BTN_CHECK_X,
    ButtonType,
    MissionInfo,
)
from autowsgr.vision import PixelChecker
from autowsgr.vision.roi import ROI


if TYPE_CHECKING:
    from autowsgr.vision import OCREngine
    from autowsgr.vision.pixel import Color


# ═══════════════════════════════════════════════════════════════════════════════
# 像素扫描
# ═══════════════════════════════════════════════════════════════════════════════


def _is_goto_color(c: Color) -> bool:
    return c.near(GOTO_COLOR, GOTO_TOLERANCE)


def _is_claim_color(c: Color) -> bool:
    return c.r >= CLAIM_R_MIN and c.g >= CLAIM_G_MIN and c.b <= CLAIM_B_MAX


def is_stable_reward_image(previous: np.ndarray | None, screen: np.ndarray) -> bool:
    """排除纯色加载页和仍在变化的过场。画面稳定本身不能证明领到了奖励。"""
    if previous is None or screen.shape != previous.shape:
        return False
    # 稀疏采样亮度，容许视频压缩带来的轻微波动。
    current = cv2.cvtColor(screen[::16, ::16], cv2.COLOR_RGB2GRAY)
    last = cv2.cvtColor(previous[::16, ::16], cv2.COLOR_RGB2GRAY)
    return bool(current.std() >= 10 and cv2.absdiff(current, last).mean() <= 5)


def find_button_rows(screen: np.ndarray) -> list[tuple[float, ButtonType]]:
    """扫描截图右侧, 定位所有 "前往"/"领取" 按钮行。

    Returns
    -------
    list[tuple[float, ButtonType]]
        每个元素为 (y_center_relative, button_type), 按 y 从上到下排列。
    """
    y_start = BUTTON_SCAN_ROI.y1
    y_end = BUTTON_SCAN_ROI.y2

    # 收集所有匹配像素的 (y, type)
    hits: list[tuple[float, ButtonType]] = []
    y = y_start
    while y <= y_end:
        c = PixelChecker.get_pixel(screen, SCAN_X, y)
        if _is_goto_color(c):
            hits.append((y, ButtonType.GOTO))
        elif _is_claim_color(c):
            hits.append((y, ButtonType.CLAIM))
        y += SCAN_Y_STEP

    if not hits:
        return []

    # 聚类: 连续同类型像素归为一组
    clusters: list[list[tuple[float, ButtonType]]] = [[hits[0]]]
    for h in hits[1:]:
        prev = clusters[-1][-1]
        if h[0] - prev[0] < CLUSTER_GAP and h[1] == prev[1]:
            clusters[-1].append(h)
        else:
            clusters.append([h])

    # 取每个簇的中心 y 和类型, 过滤过小的簇 (噪点)
    result: list[tuple[float, ButtonType]] = []
    for cluster in clusters:
        if len(cluster) < MIN_CLUSTER_SIZE:
            continue
        ys = [p[0] for p in cluster]
        y_center = (min(ys) + max(ys)) / 2
        btn_type = cluster[0][1]
        result.append((y_center, btn_type))

    # 过滤底部 "一键领取" 按钮: 它的金色区域横向延伸到 x=0.80,
    # 而任务行按钮仅在 x=0.86-0.96 范围内
    filtered: list[tuple[float, ButtonType]] = []
    for y_center, btn_type in result:
        c_wide = PixelChecker.get_pixel(screen, WIDE_BTN_CHECK_X, y_center)
        if _is_goto_color(c_wide) or _is_claim_color(c_wide):
            continue  # 宽按钮 (UI 元素), 跳过
        # 过滤部分可见行: 名称裁切区域被页面标题栏遮挡
        name_top = y_center + NAME_Y_OFFSET - NAME_ROI_Y_PAD
        if name_top < NAME_CROP_MIN_Y:
            continue
        filtered.append((y_center, btn_type))

    return filtered


# ═══════════════════════════════════════════════════════════════════════════════
# OCR + 匹配
# ═══════════════════════════════════════════════════════════════════════════════


def _progress_digits(image: np.ndarray) -> np.ndarray | None:
    """在浅灰底上定位彩色百分号，单独提取它左侧的数字。"""
    # 直接 OCR 时，百分号的两个小圈常被读作 0 或 9。用色差排除灰色背景和分隔线。
    color = np.ptp(image, axis=2)
    _, _, stats, _ = cv2.connectedComponentsWithStats((color >= 120).astype(np.uint8))
    parts = sorted((x, y, h) for x, y, _, h, _ in stats[1:] if h >= image.shape[0] * 0.15)
    if len(parts) < 4:
        return None

    # 从左到右应为数字、左上小圈、斜线、右下小圈。
    upper, slash, lower = parts[-3:]
    if upper[1] >= lower[1] or max(upper[2], lower[2]) >= slash[2] * 0.8:
        return None
    digits = parts[:-3]
    top = min(y for _, y, _ in digits)
    bottom = max(y + h for _, y, h in digits)
    glyph = color[top:bottom, digits[0][0] : upper[0]]
    if not glyph.size:
        return None
    # 540p 下数字仅约 16px 高。放大到约 40px 并留出白边，便于检测单个数字。
    scale = 2.5 if glyph.shape[0] < 20 else 2.0
    scaled = cv2.resize(glyph, None, fx=scale, fy=scale)
    return 255 - np.pad(scaled, max(14, round(image.shape[0] * 0.28)))


def _read_progress(image: np.ndarray, ocr: OCREngine) -> int:
    if not image.size:
        return -1
    digits = _progress_digits(image)
    if digits is not None:
        text = ocr.recognize_single(digits, allowlist='0123456789').text.strip()
        if text.isdecimal() and (len(text) <= 2 or text == '100'):
            return int(text)
    # 字形粘连或颜色不同的布局必须识别出完整百分比，不能将任意数字当成进度。
    result = ocr.recognize_single(image, allowlist='0123456789%')
    match = PROGRESS_RE.fullmatch(result.text.strip())
    return int(match[1]) if match else -1


def recognize_row(
    screen: np.ndarray,
    anchor_y: float,
    btn_type: ButtonType,
    ocr: OCREngine,
    candidates: list[str],
) -> MissionInfo | None:
    """识别单行任务。返回 None 表示无效行 (部分可见/垃圾 OCR)。"""
    name_y = anchor_y + NAME_Y_OFFSET

    # -- 裁切名称区域并 OCR --
    name_roi = ROI(
        NAME_ROI_X1,
        max(0.0, name_y - NAME_ROI_Y_PAD),
        NAME_ROI_X2,
        min(1.0, name_y + NAME_ROI_Y_PAD),
    )
    name_img = name_roi.crop(screen)
    if not name_img.size:
        return None
    # 低分辨率下长标题容易被 OCR 切成多段，只保留置信度最高的几个字。
    if screen.shape[0] < 720:
        scale = 720 / screen.shape[0]
        name_img = cv2.resize(name_img, None, fx=scale, fy=scale)
    name_result = ocr.recognize_single(name_img)
    raw_text = name_result.text.strip()
    confidence = name_result.confidence

    # -- OCR 置信度过滤: 拒绝垃圾识别 (部分可见任务行) --
    if not raw_text or confidence < OCR_CONFIDENCE_MIN:
        return None

    # -- 模糊匹配数据库 --
    matched_name = match_mission_name(raw_text, candidates)
    final_name = matched_name or raw_text

    # -- 裁切进度区域并 OCR --
    prog_roi = ROI(PROGRESS_ROI_X1, name_roi.y1, PROGRESS_ROI_X2, name_roi.y2)
    progress = _read_progress(prog_roi.crop(screen), ocr)

    claimable = btn_type == ButtonType.CLAIM

    return MissionInfo(
        name=final_name,
        raw_text=raw_text,
        progress=progress,
        claimable=claimable,
        confidence=confidence,
    )


def match_mission_name(
    ocr_text: str,
    candidates: list[str],
    threshold: int = 5,
) -> str | None:
    """只接受唯一且足够接近的候选，避免将未知短名称改成无关任务。"""
    from autowsgr.vision.ocr import _edit_distance

    if not ocr_text or not candidates:
        return None
    if ocr_text in candidates:
        return ocr_text

    # 每四个字最多容许一处误读。关卡编号、次数等数字必须一致。
    limit = min(threshold, len(ocr_text) // 4)
    numbers = re.findall(r'\d+', ocr_text)
    best_name: str | None = None
    best_dist = limit + 1
    for name in candidates:
        if re.findall(r'\d+', name) != numbers:
            continue
        dist = _edit_distance(ocr_text, name)
        if dist < best_dist:
            best_dist = dist
            best_name = name
        elif dist == best_dist:
            best_name = None
    return best_name
