"""读取测试用 RGB 截图。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2


if TYPE_CHECKING:
    from pathlib import Path

    import numpy as np


def read_rgb(path: Path) -> np.ndarray:
    image = cv2.imread(str(path))
    assert image is not None, f'无法读取测试截图: {path}'
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
