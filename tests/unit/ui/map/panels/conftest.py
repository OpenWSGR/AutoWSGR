"""地图面板共用的设备与 OCR 替身。"""

from unittest.mock import MagicMock

import numpy as np
import pytest

from autowsgr.emulator import AndroidController
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.ui.map.panels import campaign, exercise, sortie
from autowsgr.ui.utils import navigation
from autowsgr.vision import OCREngine


@pytest.fixture
def panel_ctx(monkeypatch: pytest.MonkeyPatch, fake_clock: MagicMock) -> MagicMock:
    for panel in (campaign, exercise, sortie, navigation):
        monkeypatch.setattr(panel, 'time', fake_clock)
    ctx = MagicMock()
    ctx.stop_event.is_set.return_value = False
    ctx.stop_event.wait.side_effect = fake_clock.sleep
    ctx.ctrl = MagicMock(spec=AndroidController)
    ctx.ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    ctx.ctrl.capture_frame.side_effect = lambda: CapturedFrame(
        ctx.ctrl.screenshot(), None, fake_clock.monotonic()
    )
    ctx.ocr = MagicMock(spec=OCREngine)
    return ctx
