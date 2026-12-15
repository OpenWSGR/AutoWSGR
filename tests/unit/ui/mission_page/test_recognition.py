"""任务列表的按钮定位、文本匹配和进度识别。"""

from unittest.mock import MagicMock

import numpy as np
import pytest

from autowsgr.ui.mission_page.data import ButtonType, MissionInfo, get_all_mission_names
from autowsgr.ui.mission_page.page import MissionPage
from autowsgr.ui.mission_page.recognition import find_button_rows, match_mission_name, recognize_row
from autowsgr.vision import OCRResult


@pytest.mark.parametrize('scale', [1, 2])
def test_visible_missions_exclude_clipped_rows_noise_and_claim_all(scale: int) -> None:
    # 以 960 x 540 为基准构造任务行。保留固定位置，防止扫描范围的回归被同步修改掩盖。
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    goto = (15, 132, 228)
    claim = (251, 200, 40)
    screen[96:120, 860:900] = goto
    screen[180:211, 860:900] = goto
    screen[265:267, 860:900] = claim
    screen[300:331, 860:900] = claim
    screen[415:449, 730:915] = claim
    screen = screen.repeat(scale, axis=0).repeat(scale, axis=1)
    rows = find_button_rows(screen)
    assert [kind for _, kind in rows] == [ButtonType.GOTO, ButtonType.CLAIM]
    assert [y for y, _ in rows] == pytest.approx([195 / 540, 315 / 540], abs=0.005)

    ctx = MagicMock()
    ctx.ocr.recognize_single.side_effect = [
        OCRResult('击退敌军舰队', 0.9),
        OCRResult('50 %', 0.8),
        OCRResult('常规[远征]', 0.8),
        OCRResult('100%', 0.9),
    ]
    missions = MissionPage(ctx).recognize_missions(screen)
    assert [(m.name, m.progress, m.claimable) for m in missions] == [
        ('击退敌军舰队', 50, False),
        ('常规[远征]', 100, True),
    ]


def test_empty_screen_and_low_confidence_skip_ocr_work() -> None:
    ctx = MagicMock()
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    assert MissionPage(ctx).recognize_missions(screen) == []
    ctx.ocr.recognize_single.assert_not_called()
    ctx.ocr.recognize_single.return_value = OCRResult('乱码', 0.01)
    assert recognize_row(screen, 0.5, ButtonType.CLAIM, ctx.ocr, []) is None
    ctx.ocr.recognize_single.assert_called_once()


def test_unmatched_name_and_unknown_progress_keep_raw_evidence() -> None:
    ocr = MagicMock()
    ocr.recognize_single.side_effect = [OCRResult(' 新任务 ', 0.7), OCRResult('?', 0.1)]
    mission = recognize_row(np.zeros((540, 960, 3), dtype=np.uint8), 0.5, ButtonType.GOTO, ocr, [])
    assert mission == MissionInfo('新任务', '新任务', -1, False, 0.7)


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('', None),
        ('击退敌军', '击退敌军'),
        ('击退敌军舰队！', '击退敌军舰队'),
        ('击退敌军舰対', '击退敌军舰队'),
        ('完全不同', None),
    ],
)
def test_exact_substring_and_edit_distance_priority(raw: str, expected: str | None) -> None:
    assert match_mission_name(raw, ['击退敌军', '击退敌军舰队'], threshold=1) == expected


def test_packaged_database_has_distinct_names() -> None:
    names = get_all_mission_names()
    assert '击退敌军舰队' in names
    assert len(names) == len(set(names))
