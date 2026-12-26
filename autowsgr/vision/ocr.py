"""OCR 引擎抽象层。

使用 MaaFramework FastOCR 和内置 PP-OCRv6-small。

使用方式::

    from autowsgr.vision import OCREngine

    engine = OCREngine.create()
    results = engine.recognize(cropped_image)
    number = engine.recognize_number(resource_area)
"""

from __future__ import annotations

import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, ClassVar

import cv2

from autowsgr.constants import SHIPNAMES, normalize_ship_name
from autowsgr.infra.logger import get_logger
from autowsgr.vision.ocr_rules import (
    apply_ship_name_rules,
    expand_ship_name_candidates,
)


if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    import numpy as np


_log = get_logger('vision.ocr')


_ship_name_match_confidence: float = 0.0
_MIN_CUSTOM_NAME_BASE_LENGTH = 2
_MIN_TRUNCATED_OCR_LENGTH = 4
_MIN_FRAGMENT_OCR_LENGTH = 4
# 去掉排版分隔符后至少保留此长度才允许二次比对；更短的文本信息量不足，
# 容易在全池中撞上无关舰名。
_MIN_COMPACT_MATCH_LENGTH = 3
# OCR 常丢失的排版分隔符，比对时视为不存在。
_SHIP_NAME_SEPARATOR_RE = re.compile(r'[\s\-.·]')


def set_ship_name_match_confidence(threshold: float) -> None:
    """设置船池匹配置信度；0 为关闭，其他值限制在 0 到 1。"""
    global _ship_name_match_confidence  # noqa: PLW0603
    _ship_name_match_confidence = max(0.0, min(1.0, threshold))


# ── 结果数据类 ──

# ── 舰船名文本补丁管线 ──


def apply_ship_patches(text: str) -> str:
    """应用集中登记的舰名 OCR 特殊规则。"""
    return apply_ship_name_rules(text)


@dataclass(frozen=True, slots=True)
class OCRResult:
    """OCR 识别结果。

    Attributes
    ----------
    text:
        识别出的文本。
    confidence:
        置信度 (0.0-1.0)。
    bbox:
        文本区域边界框 (x1, y1, x2, y2)，可能为 None。
    """

    text: str
    confidence: float
    bbox: tuple[int, int, int, int] | None = None


# ── 自定义异常 ──


class ShipNameMismatchError(ValueError):
    """当 OCR 识别到文本但编辑距离超过最大阈值时抛出。

    Attributes
    ----------
    text:
        OCR 识别出的原始文本。
    best_candidate:
        编辑距离最近的候选舰船名。
    distance:
        与 best_candidate 的 Levenshtein 距离。
    max_threshold:
        触发异常的最大编辑距离阈值。
    """

    def __init__(
        self,
        text: str,
        best_candidate: str,
        distance: int,
        max_threshold: int,
    ) -> None:
        self.text = text
        self.best_candidate = best_candidate
        self.distance = distance
        self.max_threshold = max_threshold
        super().__init__(
            f"OCR 识别到 '{text}'，与最近候选 '{best_candidate}' 编辑距离={distance} "
            f'超过最大阈值 {max_threshold}，拒绝匹配'
        )


# ── 抽象基类 ──


class OCREngine(ABC):
    """OCR 引擎抽象基类。

    子类只需实现 :meth:`recognize` 方法。
    高层便捷方法 (recognize_single, recognize_number, recognize_ship_name)
    基于 recognize 构建，无需子类重写。

    Parameters
    ----------
    verbose:
        是否在 DEBUG 级别打印每次识别的细节日志。
        为 False 时改用 TRACE 级别，减少日志噪音。
    """

    verbose: bool = True
    """控制 OCR 详情日志级别 (True → DEBUG, False → TRACE)。"""

    @abstractmethod
    def recognize(
        self,
        image: np.ndarray,
        allowlist: str = '',
    ) -> list[OCRResult]:
        """识别图像中的文字。

        Parameters
        ----------
        image:
            输入图像 (RGB, uint8)。
        allowlist:
            仅允许识别的字符集（空字符串表示不限制）。

        Returns
        -------
        list[OCRResult]
            识别结果列表，按位置排列。
        """
        ...

    def recognize_line(
        self,
        image: np.ndarray,
        allowlist: str = '',
    ) -> list[OCRResult]:
        """识别已裁好的单行文字。"""
        return self.recognize(image, allowlist)

    def recognize_batch(
        self,
        images: list[np.ndarray],
        allowlist: str = '',
    ) -> list[list[OCRResult]]:
        """Recognize equal-purpose image regions as one logical batch."""
        return [self.recognize(image, allowlist) for image in images]

    # ── 便捷方法 ──

    def recognize_single(
        self,
        image: np.ndarray,
        allowlist: str = '',
    ) -> OCRResult:
        """识别单个文本区域，返回置信度最高的结果。

        无结果时返回空文本、零置信度的 OCRResult。
        """
        results = self.recognize(image, allowlist)
        _log_fn = _log.debug if self.verbose else _log.trace
        if not results:
            _log_fn('[OCR] recognize_single: 无结果')
            return OCRResult(text='', confidence=0.0)
        best = max(results, key=lambda r: r.confidence)
        _log_fn("[OCR] recognize_single: '{}' (conf={:.2f})", best.text, best.confidence)
        return best

    def recognize_maxlen(
        self,
        image: np.ndarray,
        allowlist: str = '',
    ) -> OCRResult:
        """识别单个文本区域，返回置信度最高的结果。

        无结果时返回空文本、零置信度的 OCRResult。
        """
        results = self.recognize(image, allowlist)
        _log_fn = _log.debug if self.verbose else _log.trace
        if not results:
            _log_fn('[OCR] recognize_maxlen: 无结果')
            return OCRResult(text='', confidence=0.0)
        best = max(results, key=lambda r: len(r.text))
        _log_fn("[OCR] recognize_maxlen: '{}' (conf={:.2f})", best.text, best.confidence)
        return best

    def recognize_number(
        self,
        image: np.ndarray,
        extra_chars: str = '',
    ) -> int | None:
        """识别数字，支持 K/M 后缀。
        不依赖位置信息
        Parameters
        ----------
        image:
            包含数字的图像区域。
        extra_chars:
            除数字外允许的额外字符。

        Returns
        -------
        int | None
            识别出的数字，无法解析时返回 None。
        """
        result = self.recognize_single(image, allowlist='0123456789' + extra_chars)
        text = result.text.strip()
        if not text:
            return None

        # 处理 K / M 后缀
        multiplier = 1
        if text.upper().endswith('K'):
            multiplier = 1000
            text = text[:-1]
        elif text.upper().endswith('M'):
            multiplier = 1_000_000
            text = text[:-1]

        _log_fn = _log.debug if self.verbose else _log.trace
        try:
            value = int(float(text) * multiplier)
            _log_fn("[OCR] recognize_number: '{}' → {}", result.text.strip(), value)
        except (ValueError, TypeError):
            _log_fn("[OCR] recognize_number: '{}' 解析失败", result.text.strip())
            return None
        else:
            return value

    def recognize_ship_name(
        self,
        image: np.ndarray,
        candidates: list[str] | None = None,
        threshold: int = 3,
    ) -> str | None:
        """识别单艘舰船的名称。先尝试还原被间隔号拆开的舰名，再选置信度最高的结果。

        Parameters
        ----------
        image:
            舰船名称区域图像。
        candidates:
            候选舰船名列表。为 ``None`` 时使用全局 :data:`SHIPNAMES`。
        threshold:
            编辑距离阈值，超过则不匹配。

        Returns
        -------
        str | None
            匹配到的舰船名，或 None。
        """
        return self.match_ship_name(self.recognize(image), candidates, threshold)

    def match_ship_name(
        self,
        results: list[OCRResult],
        candidates: list[str] | None = None,
        threshold: int = 3,
    ) -> str | None:
        """匹配已有的单舰 OCR 结果，供需要同时核对原文的调用方复用。"""
        if candidates is None:
            candidates = SHIPNAMES
        results = merge_ship_name_fragments(results, candidates, threshold, single_name=True)
        result = max(results, key=lambda r: r.confidence, default=None)
        _log_fn = _log.debug if self.verbose else _log.trace
        if result is None or not result.text:
            _log_fn('[OCR] recognize_ship_name: 无文本')
            return None
        raw_text = result.text
        corrected = apply_ship_patches(raw_text)
        if corrected != raw_text:
            _log_fn(
                "[OCR] recognize_ship_name: raw='{}' -> patched='{}'",
                raw_text,
                corrected,
            )
        else:
            _log_fn("[OCR] recognize_ship_name: raw='{}'", raw_text)
        matched = _fuzzy_match(corrected, candidates, threshold)
        _log_fn(
            "[OCR] recognize_ship_name: '{}' -> '{}'",
            raw_text,
            matched or '未匹配',
        )
        return matched

    def recognize_ship_names(
        self,
        image: np.ndarray,
        candidates: list[str] | None = None,
        threshold: int = 3,
        max_threshold: int | None = None,
    ) -> list[str]:
        """识别图像中的多个舰船名，对每个文本区域做模糊匹配与自动校正。
        仅在同一行相邻的文本框之间尝试还原被间隔号拆开的舰名。
        与 :meth:`recognize_ship_name` 的区别：本方法调用 :meth:`recognize` 获取
        图像中所有文本区域，再逐一与候选列表做模糊匹配，适合一张图中包
        含多个舰船名的场景。

        Parameters
        ----------
        image:
            包含舰船名的图像。
        candidates:
            候选舰船名列表。为 ``None`` 时使用全局 :data:`SHIPNAMES`。
        threshold:
            编辑距离软阈值：distance ≤ threshold 时接受自动校正后的名称。
        max_threshold:
            最大编辑距离硬阈值：若某段识别文本与所有候选的最小编辑距离
            超过此值，则抛出 :exc:`ShipNameMismatchError`。
            为 ``None`` 时禁用此检查，超阈值的文本仅被静默跳过。

        Returns
        -------
        list[str]
            识别并自动校正后的舰船名列表，按图像中的出现顺序，已去重。

        Raises
        ------
        ShipNameMismatchError
            当某段识别文本与所有候选的编辑距离均超过 max_threshold 时。
        """
        if candidates is None:
            candidates = SHIPNAMES
        results = merge_ship_name_fragments(self.recognize(image), candidates, threshold)
        _log_fn = _log.debug if self.verbose else _log.trace
        seen: set[str] = set()
        matched: list[str] = []
        for r in results:
            text = r.text.strip()
            if not text:
                continue
            raw_text = text
            text = apply_ship_patches(text)
            if text != raw_text:
                _log_fn(
                    "[OCR] recognize_ship_names: raw='{}' -> patched='{}'",
                    raw_text,
                    text,
                )
            best = _fuzzy_match(text, candidates, threshold)
            if best is not None:
                _log_fn(
                    "[OCR] recognize_ship_names: '{}' -> '{}'",
                    raw_text,
                    best,
                )
                if best not in seen:
                    seen.add(best)
                    matched.append(best)
            else:
                if max_threshold is not None and candidates:
                    best_candidate = min(candidates, key=lambda c: _edit_distance(text, c))
                    dist = _edit_distance(text, best_candidate)
                    if dist > max_threshold:
                        raise ShipNameMismatchError(text, best_candidate, dist, max_threshold)
                _log_fn("[OCR] recognize_ship_names: '{}' 无匹配 (阈值={})，跳过", text, threshold)
        _log_fn('[OCR] recognize_ship_names: 共识别 {} 艘: {}', len(matched), matched)
        return matched

    _instance: ClassVar[FastOCREngine | None] = None
    _init_lock: ClassVar = Lock()

    @staticmethod
    def create() -> FastOCREngine:
        """进程内共用一个模型实例，初始化失败时不缓存。"""
        with OCREngine._init_lock:
            if OCREngine._instance is None:
                OCREngine._instance = FastOCREngine()
            return OCREngine._instance


class FastOCREngine(OCREngine):
    """基于 MaaFramework FastOCR 和 PP-OCRv6-small 的 CPU 引擎。"""

    _lock: ClassVar = Lock()
    _MODEL_DIR_ENV = 'AUTOWSGR_FASTOCR_MODEL_DIR'
    _USER_DIR_ENV = 'AUTOWSGR_FASTOCR_USER_DIR'
    _THRESHOLD_ENV = 'AUTOWSGR_FASTOCR_THRESHOLD'
    _BUNDLED_MODEL_DIR = Path(__file__).resolve().parents[1] / 'data' / 'ocr' / 'ppocr_v6_small'

    @classmethod
    def _checked_model_dir(cls) -> Path:
        from autowsgr.vision.fastocr_models import validate_models

        configured = os.getenv(cls._MODEL_DIR_ENV, '').strip()
        model_dir = (
            Path(configured).expanduser().resolve() if configured else cls._BUNDLED_MODEL_DIR
        )
        validate_models(model_dir, bundled=model_dir == cls._BUNDLED_MODEL_DIR)
        return model_dir

    def __init__(self, *, _probe_dir: Path | None = None) -> None:
        # 子进程只试跑父进程指定的目录，避免递归启动检查。
        model_dir = _probe_dir if _probe_dir is not None else self._checked_model_dir()

        from maa.library import Library
        from maa.pipeline import JOCR, JRecognitionType
        from maa.resource import Resource
        from maa.tasker import Tasker
        from maa.toolkit import Toolkit

        configured_user_dir = os.getenv(self._USER_DIR_ENV, '').strip()
        user_dir = (
            Path(configured_user_dir).expanduser().resolve()
            if configured_user_dir
            else Path.home() / '.autowsgr' / 'fastocr'
        )
        user_dir.mkdir(parents=True, exist_ok=True)
        if not Toolkit.init_option(user_dir, {'logging': False}):
            raise RuntimeError('FastOCR 初始化 MaaFramework Toolkit 失败')

        resource = Resource()
        if not resource.use_cpu():
            raise RuntimeError('FastOCR 无法启用 CPU 执行器')
        model_job = resource.post_ocr_model(model_dir).wait()
        if not model_job.succeeded:
            raise RuntimeError(f'FastOCR 无法加载模型: {model_dir}')

        tasker = Tasker()
        tasker._resource_holder = resource
        bound = Library.framework().MaaTaskerBindResource(
            tasker._handle,
            resource._handle,
        )
        if not bound or not tasker.inited:
            raise RuntimeError('FastOCR 无法绑定 OCR Resource')

        try:
            self._threshold = float(os.getenv(self._THRESHOLD_ENV, '0.3'))
        except ValueError as exc:
            raise RuntimeError(f'{self._THRESHOLD_ENV} 必须是数字') from exc
        self._tasker = tasker
        self._resource = resource
        self._recognition_type = JRecognitionType.OCR
        self._ocr_options_type = JOCR

    def recognize(
        self,
        image: np.ndarray,
        allowlist: str = '',
    ) -> list[OCRResult]:
        """执行完整文字检测，之后按调用方提供的字符集过滤文本。"""
        return self._recognize(image, allowlist, only_rec=False)

    def recognize_line(
        self,
        image: np.ndarray,
        allowlist: str = '',
    ) -> list[OCRResult]:
        """跳过文字检测，识别已裁剪的单行文字。"""
        return self._recognize(image, allowlist, only_rec=True)

    def recognize_batch(
        self,
        images: list[np.ndarray],
        allowlist: str = '',
    ) -> list[list[OCRResult]]:
        """强化面板与舰船属性传入的是已裁剪的单行数字，保留每个槽位和空结果。"""
        return [self.recognize_line(image, allowlist) for image in images]

    def _recognize(
        self,
        image: np.ndarray,
        allowlist: str,
        *,
        only_rec: bool,
    ) -> list[OCRResult]:
        bgr = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
        # Tasker 的历史缓存由所有调用共享。取出延迟加载的节点后再清理，
        # 避免 HTTP 与调度线程互相清除对方的结果。
        with self._lock:
            try:
                job = self._tasker.post_recognition(
                    self._recognition_type,
                    self._ocr_options_type(only_rec=only_rec, threshold=self._threshold),
                    bgr,
                ).wait()
                if not job.succeeded:
                    raise RuntimeError('FastOCR 识别任务失败')
                detail = job.get()
                if detail is None:
                    raise RuntimeError('FastOCR 未返回识别详情')
                nodes = detail.nodes
            finally:
                self._tasker.clear_cache()

        results: list[OCRResult] = []
        for node in nodes:
            recognition = node.recognition
            if recognition is None:
                continue
            for result in recognition.filtered_results:
                text = str(getattr(result, 'text', ''))
                if allowlist:
                    text = ''.join(character for character in text if character in allowlist)
                if not text:
                    continue
                box = getattr(result, 'box', None)
                score = getattr(result, 'score', None)
                if box is None or score is None:
                    continue
                box_x, box_y, box_width, box_height = map(float, box)
                results.append(
                    OCRResult(
                        text=text,
                        confidence=float(score),
                        bbox=(
                            round(box_x),
                            round(box_y),
                            round(box_x + box_width),
                            round(box_y + box_height),
                        ),
                    )
                )
        return sorted(
            results,
            key=lambda result: (
                result.bbox[1] if result.bbox is not None else 0,
                result.bbox[0] if result.bbox is not None else 0,
            ),
        )


# ── 辅助函数 ──


def _neighboring_name_boxes(
    left: OCRResult,
    right: OCRResult,
    columns: Sequence[tuple[int, int]],
    *,
    single_name: bool,
) -> bool:
    """文本框需同行。一行多舰且未知卡位时，水平间距还不能超过两个字高。"""
    if left.bbox is None or right.bbox is None:
        return single_name
    x1, y1, x2, y2 = left.bbox
    a1, b1, a2, b2 = right.bbox
    height = min(y2 - y1, b2 - b1)
    if height <= 0 or min(y2, b2) - max(y1, b1) < height / 2 or x1 >= a1 or x2 >= a2:
        return False
    if columns:
        return any(lo <= (x1 + x2) / 2 < (a1 + a2) / 2 < hi for lo, hi in columns)
    return single_name or a1 - x2 <= 2 * height


def _merged_name_result(text: str, fragments: Sequence[OCRResult]) -> OCRResult:
    """用整个名字的外接框定位船卡，不让高分片段掩盖低分片段。"""
    boxes = [r.bbox for r in fragments if r.bbox is not None]
    bbox = None
    if len(boxes) == len(fragments):
        bbox = (
            min(box[0] for box in boxes),
            min(box[1] for box in boxes),
            max(box[2] for box in boxes),
            max(box[3] for box in boxes),
        )
    return OCRResult(text, min(r.confidence for r in fragments), bbox)


def _matches_dotted_name(text: str, dotted: Mapping[str, int], threshold: int) -> bool:
    """只容许一次误读，且不能把人为补入的间隔号当成多余字符删除。"""
    separators = text.count('·')
    limit = min(threshold, 1)
    choices = [
        (name, name)
        for name, count in dotted.items()
        if count >= separators and abs(len(name) - len(text)) <= limit
    ]
    if not choices:
        return False
    # 合框不使用自定义后缀、截断或片段匹配，避免把其他舰名当成后缀。
    matched, _, _ = _unique_distance_match(text, choices, limit)
    return matched is not None


def merge_ship_name_fragments(
    results: list[OCRResult],
    candidates: list[str],
    threshold: int = 3,
    *,
    single_name: bool = False,
    columns: Sequence[tuple[int, int]] = (),
) -> list[OCRResult]:
    """只在片段能还原为唯一带间隔号的候选时合框，保留其他结果的原始顺序。

    FastOCR 按框顶边排序，同一舰名的后半段可能先返回。单舰裁图没有坐标时
    可按输入顺序拼接，多舰区域必须有相邻框的证据。已知卡位时传入与 OCR
    坐标系一致的横向范围 ``columns``，禁止跨列。合框后仍走原有纠错和匹配。
    """
    if len(results) < 2:
        return results
    words = [r.text.strip().strip('·.:').strip() for r in results]
    indices = [i for i, word in enumerate(words) if word]
    if len(indices) < 2:
        return results
    if all(results[i].bbox is not None for i in indices):
        indices.sort(key=lambda i: results[i].bbox or ())

    pool = candidates if candidates is SHIPNAMES else expand_ship_name_candidates(candidates)
    dotted = {name: name.count('·') for name in pool if '·' in name}
    if not dotted:
        return results
    # 最多只在候选名的间隔号处断开，如「威廉」「D」「波特」。
    max_parts = 1 + max(dotted.values())
    updated: list[OCRResult | None] = list(results)
    for start, index in enumerate(indices):
        if updated[index] is None:
            continue
        for end in range(min(start + max_parts, len(indices)), start + 1, -1):
            span = indices[start:end]
            fragments = [results[i] for i in span]
            if not all(
                _neighboring_name_boxes(left, right, columns, single_name=single_name)
                for left, right in pairwise(fragments)
            ):
                continue
            if not single_name and not columns and all(words[i] in pool for i in span):
                continue
            text = '·'.join(words[i] for i in span)
            if not _matches_dotted_name(text, dotted, threshold):
                continue
            _log.debug("[OCR] 舰名合框: {} -> '{}'", fragments, text)
            updated[index] = _merged_name_result(text, fragments)
            for pos in span[1:]:
                updated[pos] = None
            break
    if None not in updated:
        return results
    return [r for i, r in enumerate(updated) if r is not None and words[i]]


def _strip_name_separators(text: str) -> str:
    """去掉舰名中 OCR 常丢失的排版分隔符。"""
    return _SHIP_NAME_SEPARATOR_RE.sub('', text)


def _effective_threshold(text_length: int, threshold: int) -> int:
    """单字只接受精确匹配，二至三字最多允许一个字符识别错误。"""
    if text_length == 1:
        return 0
    return min(threshold, 1) if text_length <= 3 else threshold


def _unique_distance_match(
    text: str,
    candidates: list[tuple[str, str]],
    threshold: int,
) -> tuple[str | None, int, list[str]]:
    """按比对文本返回唯一最近舰名、最近距离和并列候选。

    Parameters
    ----------
    text:
        参与比对的文本，调用方决定是否已去掉分隔符。
    candidates:
        ``(原舰名, 比对文本)`` 序列，比对文本允许是去掉分隔符后的形式。
    threshold:
        允许的最大编辑距离，调用方按比对文本长度收紧后传入。
    """
    distances = [(name, _edit_distance(text, compared)) for name, compared in candidates]
    best_dist = min(distance for _, distance in distances)
    nearest = list(
        dict.fromkeys(
            normalized
            for name, distance in distances
            if distance == best_dist and (normalized := normalize_ship_name(name)) is not None
        ),
    )
    matched = nearest[0] if len(nearest) == 1 and best_dist <= threshold else None
    return matched, best_dist, nearest


def _fuzzy_match(text: str, candidates: list[str], threshold: int = 3) -> str | None:
    """按明确关系和唯一编辑距离匹配舰名，不在歧义时猜测。

    原文比对失败后，会忽略 ``-``、``.``、空格和 ``·`` 再比对一次：OCR 常丢掉这些
    排版符号，例如 ``'147'`` 与 ``'U-47'`` 的原文距离为 2 且与多个三字舰名并列，
    去掉分隔符后距离为 1 且唯一。只有原文比对失败时才会走到这一步，
    原本可匹配的结果不受影响。
    """
    unique_candidates = list(dict.fromkeys(expand_ship_name_candidates(candidates)))
    if not text or not unique_candidates:
        return None

    if _ship_name_match_confidence > 0.0:
        pool_name, handled = _fuzzy_match_pool_aware(
            text,
            unique_candidates,
            _ship_name_match_confidence,
        )
        if handled:
            return normalize_ship_name(pool_name)

    effective_threshold = _effective_threshold(len(text), threshold)
    matched, best_dist, nearest = _unique_distance_match(
        text,
        [(name, name) for name in unique_candidates],
        effective_threshold,
    )
    if matched is not None:
        _log.debug(
            "[OCR] fuzzy_match: '{}' -> '{}' (distance={})",
            text,
            matched,
            best_dist,
        )
        return matched

    # 原文比对失败后忽略分隔符重试：OCR 丢分隔符会让短舰名与相近舰名拉不开距离。
    compact_text = _strip_name_separators(text)
    compact_needed = len(compact_text) >= _MIN_COMPACT_MATCH_LENGTH and (
        compact_text != text
        or any(_SHIP_NAME_SEPARATOR_RE.search(name) for name in unique_candidates)
    )
    if compact_needed:
        compact_matched, compact_dist, _ = _unique_distance_match(
            compact_text,
            [(name, _strip_name_separators(name)) for name in unique_candidates],
            _effective_threshold(len(compact_text), threshold),
        )
        if compact_matched is not None:
            _log.debug(
                "[OCR] fuzzy_match: '{}' -> '{}' (忽略分隔符 '{}', distance={})",
                text,
                compact_matched,
                compact_text,
                compact_dist,
            )
            return compact_matched

    if len(nearest) != 1:
        _log.debug("[OCR] fuzzy_match: '{}' -> 最近候选并列: {}", text, nearest)
        return None

    _log.debug(
        "[OCR] fuzzy_match: '{}' -> 无匹配 (best='{}', distance={}, threshold={})",
        text,
        nearest[0],
        best_dist,
        effective_threshold,
    )
    return None


def _number_prefix_alternatives(text: str, candidates: list[str]) -> set[str] | None:
    """数字前缀冲突时只保留严格近于补全的最近舰名。空集须重读，None 表示无冲突。"""
    if (
        _ship_name_match_confidence <= 0
        or len(text) < _MIN_TRUNCATED_OCR_LENGTH
        or not text[-1].isdigit()
        or text in candidates
    ):
        return None
    matches = [name for name in candidates if name.startswith(text)]
    if not any(name[len(text)].isdigit() for name in matches):
        return None
    distance = min(map(len, matches)) - len(text)
    targets = {normalize_ship_name(name) for name in matches}
    competitors = set(candidates)
    if not targets.isdisjoint(SHIPNAMES):
        competitors.update(SHIPNAMES)
    _, best, nearest = _unique_distance_match(
        text,
        [(name, name) for name in competitors if abs(len(name) - len(text)) <= distance],
        distance,
    )
    if len(targets) == 1 and targets == set(nearest):
        return None
    return set(nearest) if best < distance else set()


def _fuzzy_match_pool_aware(  # noqa: PLR0911
    text: str,
    candidates: list[str],
    confidence_threshold: float,
) -> tuple[str | None, bool]:
    """处理精确名称、明确自定义后缀和唯一长舰名片段。"""
    exact = [name for name in candidates if name == text]
    if exact:
        name = normalize_ship_name(exact[0])
        _log.debug("[OCR] pool_match: '{}' -> '{}' (exact)", text, name)
        return name, True

    # 单字基础名不能通过自定义后缀扩展，避免把长 OCR 文本强制映射到单字舰名。
    if any(len(name) == 1 and text.startswith(f'{name}·') for name in candidates):
        return None, True

    custom_suffix_matches = [
        name
        for name in candidates
        if len(name) >= _MIN_CUSTOM_NAME_BASE_LENGTH and text.startswith(f'{name}·')
    ]
    truncated_matches = [
        name
        for name in candidates
        if len(text) >= _MIN_TRUNCATED_OCR_LENGTH and name.startswith(text)
    ]
    fragment_matches = [
        name
        for name in candidates
        if len(text) >= _MIN_FRAGMENT_OCR_LENGTH and text in name and not name.startswith(text)
    ]

    relation_count = sum(
        bool(matches) for matches in (custom_suffix_matches, truncated_matches, fragment_matches)
    )
    if relation_count > 1:
        related_names = {
            normalize_ship_name(name)
            for matches in (custom_suffix_matches, truncated_matches, fragment_matches)
            for name in matches
        }
        if len(related_names) != 1:
            _log.warning("[OCR] pool_match: '{}' 同时符合多种舰名关系，拒绝猜测", text)
            return None, True

    if custom_suffix_matches:
        longest = max(map(len, custom_suffix_matches))
        matches = [name for name in custom_suffix_matches if len(name) == longest]
        match_type = 'custom suffix'
        matched_length = len(matches[0]) if len(matches) == 1 else 0
        compared_text_length = len(text) - 1
    elif truncated_matches:
        if _number_prefix_alternatives(text, candidates) is not None:
            return None, True
        matches = truncated_matches
        match_type = 'truncated OCR'
        matched_length = len(text)
        compared_text_length = len(text)
    elif fragment_matches:
        matches = fragment_matches
        match_type = 'unique OCR fragment'
        matched_length = len(text)
        compared_text_length = len(text)
    else:
        return None, False

    standard_names = list(dict.fromkeys(normalize_ship_name(name) for name in matches))
    if len(standard_names) != 1:
        if standard_names:
            _log.warning("[OCR] pool_match: '{}' 前缀候选不唯一: {}", text, standard_names)
        return None, True

    # 同一舰的多个前缀写法取最高匹配分，避免用户别名登记顺序影响结果。
    matched_candidate = min(matches, key=len)
    name = standard_names[0]
    # 唯一的四字符以上原文片段已经包含完整文字证据，不按目标总长度降权。
    confidence = (
        1.0
        if match_type == 'unique OCR fragment'
        else 2 * matched_length / (compared_text_length + len(matched_candidate))
    )
    if confidence < confidence_threshold:
        return None, True
    _log.debug(
        "[OCR] pool_match: '{}' -> '{}' ({}, confidence={:.3f}, threshold={:.3f})",
        text,
        name,
        match_type,
        confidence,
        confidence_threshold,
    )
    return name, True


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein 编辑距离。"""
    m, n = len(a), len(b)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, n + 1):
            temp = dp[j]
            dp[j] = min(
                dp[j] + 1,
                dp[j - 1] + 1,
                prev + (0 if a[i - 1] == b[j - 1] else 1),
            )
            prev = temp
    return dp[n]
