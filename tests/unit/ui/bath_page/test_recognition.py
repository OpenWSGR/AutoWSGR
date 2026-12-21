"""通过合成截图验证修理卡片的定位、过滤和 OCR 容错。"""

from unittest.mock import MagicMock

import cv2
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
    screen = np.zeros((720, 1280, 3), dtype=np.uint8)
    for x in [0, 190, 380, 570, 1106]:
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
    assert ship.position == pytest.approx(((570 + 87) / 1280, 0.5))
    assert ocr.recognize.call_count == 5


@pytest.mark.parametrize('size', [(1280, 720), (960, 540), (1920, 1080)])
def test_same_name_on_separate_bordered_cards(size: tuple[int, int]) -> None:
    screen = np.zeros((720, 1280, 3), np.uint8)
    # 整块面板也有边框；卡片应保留，两张卡片各自的内外沿只计一次。
    for start, end in [
        ((40, 30), (700, 650)),
        ((98, 64), (271, 548)),
        ((308, 64), (481, 548)),
    ]:
        cv2.rectangle(screen, start, end, (255, 255, 255), 3)
    name = OCRResult('胡德', 1, (10, 125, 60, 140))
    duration = OCRResult('00:17:59', 1, (0, 0, 80, 12))
    ocr = MagicMock()
    ocr.recognize.side_effect = [[name], [duration], [name], [duration]]

    cards = recognition.recognize_repair_cards(cv2.resize(screen, size), ocr)

    assert ocr.recognize.call_count == 4
    assert [(c.name, c.repair_time) for c in cards] == [('胡德', '00:17:59')] * 2
    for card, center in zip(cards, [185, 395], strict=True):
        assert card.position == pytest.approx((center / 1280, 0.5), abs=1 / 1280)


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('001759', '00:17:59'),
        ('00,17,59', '00:17:59'),
        ('耗时：00；17.59', '00:17:59'),
        ('00：00：00', '00:00:00'),
        ('00:60:00', ''),
        ('001760', ''),
        ('00,1,759', ''),
        ('00:::17:59', ''),
        ('00,:17,59', ''),
        ('0017590', ''),
        ('编号001759', ''),
        ('00:17:59级', ''),
        ('', ''),
    ],
)
def test_card_accepts_only_complete_time(raw: str, expected: str) -> None:
    ocr = MagicMock()
    ocr.recognize.side_effect = [
        [OCRResult('胡德', 1, (10, 125, 60, 140))],
        [OCRResult(raw, 1, (0, 0, 80, 12))],
    ]
    card = recognition._ocr_card(np.zeros((480, 174, 3), np.uint8), ocr, 100, 174, 1280)
    assert card is not None
    assert (card.name, card.repair_time) == ('胡德', expected)


def test_low_confidence_misread_name_uses_registered_correction() -> None:
    """罕见字舰名置信度仅 0.07 时，仍应通过集中登记的误读规则命中。"""
    ocr = MagicMock()
    ocr.recognize.side_effect = [
        [OCRResult('鲍鱼', 0.07, (64, 120, 110, 148))],
        [OCRResult('耗时:  00.29.59', 0.35, (10, 218, 164, 246))],
    ]
    card = recognition._ocr_card(np.zeros((514, 174, 3), np.uint8), ocr, 451, 174, 1280)
    assert card is not None
    assert (card.name, card.repair_time) == ('鲃鱼', '00:29:59')


def test_card_joins_split_name_before_matching_a_shorter_ship() -> None:
    ocr = MagicMock()
    ocr.recognize.side_effect = [
        [
            OCRResult('波特', 0.99, (114, 120, 150, 144)),
            OCRResult('威廉', 0.91, (20, 122, 56, 146)),
            OCRResult('D', 0.80, (76, 122, 94, 146)),
        ],
        [OCRResult('01:02:03', 1, (0, 0, 80, 12))],
    ]
    card = recognition._ocr_card(np.zeros((514, 174, 3), np.uint8), ocr, 100, 174, 1280)
    assert card is not None
    assert (card.name, card.repair_time) == ('威廉·D·波特', '01:02:03')


def test_low_confidence_noise_inside_name_band_is_rejected() -> None:
    """降低置信度门槛后，名称带内的无关文本不得被猜成舰名。"""
    ocr = MagicMock()
    ocr.recognize.side_effect = [
        [OCRResult('呜喵王', 0.06, (10, 125, 60, 140))],
        [OCRResult('02:01:45', 1, (0, 0, 80, 12))],
    ]
    card = recognition._ocr_card(np.zeros((514, 174, 3), np.uint8), ocr, 100, 174, 1280)
    assert card is not None
    assert (card.name, card.repair_time) == ('', '02:01:45')
