"""地图面板共用的设备与 OCR 替身。"""

from unittest.mock import MagicMock

import numpy as np
import pytest

from autowsgr.emulator import AndroidController
from autowsgr.ui.map.panels import campaign, exercise, sortie
from autowsgr.vision import OCREngine


@pytest.fixture
def panel_ctx(monkeypatch: pytest.MonkeyPatch, fake_clock: MagicMock) -> MagicMock:
    for panel in (campaign, exercise, sortie):
        monkeypatch.setattr(panel, 'time', fake_clock)
    ctx = MagicMock()
    ctx.ctrl = MagicMock(spec=AndroidController)
    ctx.ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    ctx.ocr = MagicMock(spec=OCREngine)
    return ctx
