"""用仓库中的地图模板构造指定面板的标签栏。"""

import cv2
import numpy as np

from autowsgr.ui.map.data import PANEL_TO_INDEX, MapPanel
from autowsgr.ui.tabbed_page import (
    _STRIP_CROP_X,
    TAB_BLUE,
    TAB_DARK,
    TAB_PROBES,
    TabbedPageType,
    _get_templates,
)


def map_screen(panel: MapPanel, width: int = 960) -> np.ndarray:
    h = width * 9 // 16
    screen = np.full((h, width, 3), 245, dtype=np.uint8)
    template = _get_templates()[TabbedPageType.MAP]
    size = (int(width * _STRIP_CROP_X[TabbedPageType.MAP]), int(h * 0.075))
    bar = cv2.resize(template.astype(np.uint8) * 255, size, interpolation=cv2.INTER_NEAREST_EXACT)
    screen[: size[1], : size[0]] = bar[:, :, None]
    for i, (x, y) in enumerate(TAB_PROBES):
        active = i == PANEL_TO_INDEX[panel]
        screen[int(y * h), int(x * width)] = TAB_BLUE.as_rgb_tuple() if active else TAB_DARK
    return screen
