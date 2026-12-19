"""战备舰队费用的分数回退、卡片排序与名称绑定。"""

from unittest.mock import MagicMock

import numpy as np
import pytest

from autowsgr.ui.decisive.fleet_ocr import recognize_fleet_options
from autowsgr.vision import OCRResult


@pytest.mark.parametrize(
    ('score', 'fallback', 'expected'), [(0, 9, 0), (None, 9, 9), (None, None, 0), (4, 9, 4)]
)
def test_only_missing_scores_use_the_fallback(
    score: int | None, fallback: int | None, expected: int
) -> None:
    ocr = MagicMock()
    ocr.recognize_number.return_value = score
    ocr.recognize.return_value = [OCRResult('x4', 1.0, (144, 0, 174, 18))]
    ocr.recognize_ship_name.return_value = '岛风'
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    actual, options = recognize_fleet_options(ocr, screen, fallback_score=fallback)
    assert actual == expected
    assert list(options) == (['岛风'] if expected >= 4 else [])
    assert ocr.recognize_ship_name.called == (expected >= 4)


def test_unaffordable_card_does_not_shift_following_name_or_click_position() -> None:
    ocr = MagicMock()
    ocr.recognize_number.return_value = 8
    # OCR 按置信度返回，第一张卡费用超出预算。第三张卡缺失可靠舰名，不能据此购买。
    ocr.recognize.return_value = [
        OCRResult(text, 1.0, (x, 0, x + 8, 12))
        for x, text in [(870, ' X 5 '), (150, 'x12'), (510, '8'), (1230, 'x')]
    ]
    ocr.recognize_ship_name.side_effect = ['岛风', None]
    ocr.recognize_single.return_value = OCRResult('  雪风 ', 0.9)
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    _, options = recognize_fleet_options(ocr, screen)
    assert [(s.name, s.cost, s.click_position) for s in options.values()] == [
        ('岛风', 8, (0.375, 0.5)),
    ]
    ocr.recognize_single.assert_not_called()
