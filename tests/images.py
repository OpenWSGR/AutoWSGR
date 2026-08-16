"""读取测试用 RGB 截图。"""

import os
from pathlib import Path

import cv2
import numpy as np


FIXTURES = Path(__file__).resolve().parent / 'fixtures'
LIVE_INTENSIFY = Path(os.environ.get('AUTOWSGR_LIVE_FIXTURE_ROOT', FIXTURES / 'live-intensify'))


def read_rgb(path: Path) -> np.ndarray:
    # 让 Python 处理中文路径，避免依赖 OpenCV 的系统路径编码。
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    assert image is not None, f'无法读取测试截图: {path}'
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
