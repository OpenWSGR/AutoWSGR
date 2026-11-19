"""从同一张索敌截图识别敌方编队每个位置的舰种、敌方阵型和迂回按钮。

这里只记录识别结果，不推断节点。``None`` 表示没有可用证据；尤其主仓的
``NO`` 同时可能表示空槽或识别失败，不能据此确定该槽没有舰船。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from autowsgr.combat.recognition import (
    normalize_enemy_formation,
    read_enemy_formation,
    recognize_enemy_slots,
)
from autowsgr.contracts.vessel_types import ENEMY_VESSEL_LABELS
from autowsgr.image_resources import TemplateKey
from autowsgr.vision import ImageChecker


if TYPE_CHECKING:
    import numpy as np

    from autowsgr.vision import ApiDll, OCREngine


_FORMATION_IDS = {
    '单纵阵': 1,
    '复纵阵': 2,
    '轮型阵': 3,
    '梯形阵': 4,
    '单横阵': 5,
}


@dataclass(frozen=True, slots=True)
class EnemyObservation:
    """一张索敌截图的识别结果，按敌方编队的六个位置依次记录。

    ``ships`` 使用主仓审核的中文舰类名；例如 ``Airfield`` 映射为机场，
    ``raw_slots`` 保留原码。无效槽数不补齐原始结果，而令全部六槽证据缺失。
    OCR 和模板分数只是各识别器的原始分数，不代表节点正确概率。
    """

    raw_slots: tuple[str, ...]
    ships: tuple[str | None, ...]
    formation: int | None
    formation_text: str
    formation_confidence: float | None
    detour: bool | None
    detour_score: float | None
    valid_slots: bool = True

    @classmethod
    def from_record(cls, raw: dict[str, Any]) -> EnemyObservation:
        """重放时核对代号和已记录的中文解释，防止相同代号被解释为另一种舰。"""
        values = dict(raw)
        values['raw_slots'] = tuple(raw['raw_slots'])
        values['ships'] = tuple(raw['ships'])
        observation = cls(**values)
        # 仅有中文真值的标注记录没有原始识别代号。
        if observation.valid_slots and observation.raw_slots:
            for code, label in zip(observation.raw_slots, observation.ships, strict=True):
                if ENEMY_VESSEL_LABELS.get(code) != label:
                    raise ValueError(f'舰种记录 {code} 与 {label} 不一致，请使用采集时的后端版本')
        return observation

    @property
    def counts(self) -> dict[str, int]:
        """按主仓代号统计，忽略 NO，包含 ALL。"""
        counts = dict(Counter(code for code in self.raw_slots if code != 'NO'))
        counts['ALL'] = sum(counts.values())
        return counts


def observe_enemy(
    screen: np.ndarray,
    ocr: OCREngine | None = None,
    *,
    mode: str = 'fight',
    dll: ApiDll | None = None,
) -> EnemyObservation:
    """从给定截图读取全部证据，不访问设备或另取截图。

    迂回按钮没有达到模板阈值时记录 ``None``，不把漏检当作否定证据。
    未提供 OCR 或 OCR 未识别出标准阵型时，仍保留其他观察。
    """
    raw_slots = recognize_enemy_slots(screen, mode, dll=dll)
    valid_slots = len(raw_slots) == 6
    ships = tuple(map(ENEMY_VESSEL_LABELS.get, raw_slots)) if valid_slots else (None,) * 6

    formation = None
    formation_text = ''
    formation_confidence = None
    if ocr is not None:
        result = read_enemy_formation(screen, ocr)
        formation_text = result.text.strip()
        formation_confidence = result.confidence
        formation = _FORMATION_IDS.get(normalize_enemy_formation(formation_text))

    detour_match = ImageChecker.find_any(screen, TemplateKey.BYPASS.templates, confidence=0.8)
    return EnemyObservation(
        raw_slots=raw_slots,
        ships=ships,
        formation=formation,
        formation_text=formation_text,
        formation_confidence=formation_confidence,
        detour=True if detour_match is not None else None,
        detour_score=detour_match.confidence if detour_match is not None else None,
        valid_slots=valid_slots,
    )
