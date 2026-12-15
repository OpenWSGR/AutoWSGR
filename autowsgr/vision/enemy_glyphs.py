"""把游戏字样和匹配区域交给同一份主仓数据管理。"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Literal

import numpy as np
from autowsgr_native.recognition import GlyphMatcher
from PIL import Image

from autowsgr.contracts.vessel_types import ENEMY_VESSEL_CODES


_TEMPLATE_DIR = Path(__file__).resolve().parents[1] / 'data' / 'enemy_glyphs'


def _region(candidate: str, best: str) -> Literal['full', 'left', 'right']:
    """同尾字先比左半边（轻巡、重巡），同首字则比右半边（战巡、战列）。"""
    if candidate[-1] == best[-1]:
        return 'left'
    if candidate[0] == best[0]:
        return 'right'
    return 'full'


@cache
def _matcher() -> tuple[GlyphMatcher, tuple[str, ...]]:
    """首次使用时预处理模板。固定顺序，匹配结果的下标与代码一一对应。"""
    labels: list[str] = []
    templates: list[np.ndarray] = []
    codes: list[str] = []
    for path in sorted(_TEMPLATE_DIR.glob('*.png'), key=lambda path: path.name):
        match = re.fullmatch(r'(.+?)[0-9]+', path.stem)
        if not match:
            raise ValueError(f'舰种模板文件名需要包含简称和序号，收到 {path.name}')
        label = match[1]
        code = 'NO' if label == '无' else ENEMY_VESSEL_CODES.get(label)
        if code is None:
            raise ValueError(f'舰种模板使用了未登记的简称，收到 {path.name}')
        with Image.open(path) as image:
            templates.append(np.asarray(image.convert('L')))
        labels.append(label)
        codes.append(code)

    if not templates:
        raise ValueError(f'没有找到舰种模板，请检查 {_TEMPLATE_DIR}')
    regions = [[_region(candidate, best) for best in labels] for candidate in labels]
    return GlyphMatcher(templates, regions=regions), tuple(codes)


def recognize_enemy(images: list[np.ndarray]) -> str:
    """按槽位返回以空格分开的百科缩写。未匹配和空位图样都记为 NO。"""
    matcher, codes = _matcher()
    indices = matcher.match_indices(images)
    return ' '.join(codes[i] if i is not None else 'NO' for i in indices)
