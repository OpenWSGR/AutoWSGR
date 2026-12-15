"""任务列表的按钮定位、文本匹配和进度识别。"""

from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

from autowsgr.ui.mission_page.data import (
    ButtonType,
    MissionInfo,
    MissionPanel,
    get_all_mission_names,
)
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
def test_exact_and_close_mission_names(raw: str, expected: str | None) -> None:
    assert match_mission_name(raw, ['击退敌军', '击退敌军舰队'], threshold=1) == expected


def test_packaged_database_has_distinct_names() -> None:
    names = get_all_mission_names()
    assert '击退敌军舰队' in names
    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    ('raw', 'candidates', 'expected'),
    [
        ('大获全胜', ['食堂开饭', '舰队补给'], None),
        ('假日活动', get_all_mission_names(), None),
        ('旗舰击破(2图)', ['旗舰击破(1图)'], None),
        ('舰队整修', ['舰队维修', '舰队整备'], None),
        ('舰队整修', ['舰队整备', '舰队维修'], None),
        ('舰队整修', ['舰队整备', '舰队维修', '舰队整修'], '舰队整修'),
    ],
)
def test_name_match_requires_a_unique_close_candidate(
    raw: str, candidates: list[str], expected: str | None
) -> None:
    assert match_mission_name(raw, candidates) == expected


def test_mission_names_are_scoped_to_the_active_panel() -> None:
    assert '大获全胜' in get_all_mission_names(MissionPanel.WEEKLY)
    assert '大获全胜' not in get_all_mission_names(MissionPanel.DAILY)
    assert '食堂开饭' not in get_all_mission_names(MissionPanel.WEEKLY)
    for panel in (MissionPanel.MAIN, MissionPanel.TIMED):
        assert get_all_mission_names(panel) == []


@pytest.mark.parametrize(
    ('tab_x', 'expected'), [(517, '大获全牲'), (686, '大获全胜'), (None, '大获全牲')]
)
def test_visible_panel_limits_corrections(tab_x: int | None, expected: str) -> None:
    screen = np.zeros((720, 1280, 3), dtype=np.uint8)
    if tab_x is not None:
        screen[20:52, tab_x - 10 : tab_x + 10] = (15, 132, 228)
    screen[195:250, 1035:1209] = (15, 132, 228)
    ctx = MagicMock()
    ctx.ocr.recognize_single.side_effect = [OCRResult('大获全牲', 0.96), OCRResult('0%', 0.9)]
    (mission,) = MissionPage(ctx).recognize_missions(screen)
    assert mission.raw_text == '大获全牲'
    assert mission.name == expected
    assert not ctx.ship_ocr.mock_calls


@pytest.mark.parametrize('height', [540, 720, 1080])
def test_progress_is_read_from_the_title_row_even_for_the_last_mission(height: int) -> None:
    # 720p 下三个百分比分别在 y=124、304、484，按钮在标题下方约 100px。
    # 每个百分比区域放不同的灰阶标记，由替身读出，错一行或裁到左侧文字都会失败。
    screen = np.zeros((height, height * 16 // 9, 3), dtype=np.uint8)
    scale = height / 720
    for y, value in [(124, 17), (304, 63), (484, 100)]:
        screen[round(y * scale), round(1148 * scale)] = value
        screen[round(y * scale), round(1040 * scale)] = 255
        screen[
            round((y + 71) * scale) : round((y + 126) * scale),
            round(1035 * scale) : round(1209 * scale),
        ] = (15, 132, 228)

    def read(image: np.ndarray, allowlist: str = '') -> OCRResult:
        if not allowlist:
            assert image.shape[0] >= 49
            return OCRResult('测试任务', 0.98)
        return OCRResult(f'{image.max()}%', 0.97)

    ctx = MagicMock()
    ctx.ocr.recognize_single.side_effect = read
    missions = MissionPage(ctx).recognize_missions(screen)
    assert [mission.progress for mission in missions] == [17, 63, 100]


@pytest.fixture
def progress_screen() -> np.ndarray:
    screen = np.full((720, 1280, 3), 237, dtype=np.uint8)
    blue = (38, 160, 239)
    # 数字、百分号的左上小圈、斜线和右下小圈。
    screen[113:136, 1106:1121] = blue
    screen[113:126, 1125:1131] = blue
    screen[113:136, 1135:1139] = blue
    screen[123:136, 1143:1150] = blue
    return screen


@pytest.mark.parametrize('height', [540, 720, 1080])
def test_progress_separates_percent_glyph_from_digit(
    progress_screen: np.ndarray, height: int
) -> None:
    screen = cv2.resize(progress_screen, (height * 16 // 9, height))
    ocr = MagicMock()
    ocr.recognize_single.side_effect = [OCRResult('大获全胜', 0.99), OCRResult('0', 0.99)]
    row = recognize_row(screen, 222 / 720, ButtonType.GOTO, ocr, [])
    assert row is not None
    assert row.progress == 0
    assert ocr.recognize_single.call_args.kwargs['allowlist'] == '0123456789'
    digits = ocr.recognize_single.call_args.args[0]
    assert digits.ndim == 2
    assert digits.shape[1] < digits.shape[0]
    assert (digits < 128).any(axis=1).sum() >= 39


def test_invalid_digits_retry_the_full_percentage(progress_screen: np.ndarray) -> None:
    ocr = MagicMock()
    ocr.recognize_single.side_effect = [
        OCRResult('大获全胜', 0.99),
        OCRResult('090', 0.61),
        OCRResult('0%', 0.97),
    ]
    row = recognize_row(progress_screen, 222 / 720, ButtonType.GOTO, ocr, [])
    assert row is not None
    assert row.progress == 0
    assert ocr.recognize_single.call_args.kwargs['allowlist'] == '0123456789%'


@pytest.mark.parametrize(
    ('text', 'expected'), [('0\uff05', 0), ('100%', 100), ('101%', -1), ('1090%', -1), ('09', -1)]
)
def test_progress_requires_a_valid_percentage(text: str, expected: int) -> None:
    ocr = MagicMock()
    ocr.recognize_single.side_effect = [OCRResult('任务', 0.95), OCRResult(text, 0.9)]
    row = recognize_row(np.zeros((540, 960, 3), dtype=np.uint8), 0.5, ButtonType.GOTO, ocr, [])
    assert row is not None
    assert row.progress == expected
