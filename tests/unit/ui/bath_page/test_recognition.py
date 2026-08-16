"""通过合成截图验证修理卡片的定位、过滤和 OCR 容错。"""

from unittest.mock import MagicMock

import numpy as np
import pytest

from autowsgr.ui.bath_page import recognition
from autowsgr.vision import OCRResult


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('耗时 01;23.45', '01:23:45'),
        ('005609', '00:56:09'),
        ('00::15,07', '00:15:07'),
        ('无法识别', ''),
    ],
)
def test_repair_time_normalization(raw: str, expected: str) -> None:
    assert recognition._normalize_time(raw) == expected


def test_clipped_and_unreadable_cards_do_not_hide_later_ships(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    for x in [0, 190, 380, 570, 786]:
        screen[40:500, x : x + 174] = 255
    monkeypatch.setattr(recognition, 'SHIPNAMES', ['岛风'])
    ocr = MagicMock()
    ocr.recognize.side_effect = [
        RuntimeError('unreadable'),
        [],
        [],
        [OCRResult('忽略', 1), OCRResult('岛风', 0.9, (2, 120, 40, 140))],
        [OCRResult('耗时 01;02.03', 0.8, (1, 1, 12, 16))],
    ]
    (ship,) = recognition.recognize_repair_cards(screen, ocr)
    assert ship.name == '岛风'
    assert ship.repair_seconds == 3723
    assert ship.position == pytest.approx(((570 + 87) / 960, 0.5))
    assert ocr.recognize.call_count == 5
