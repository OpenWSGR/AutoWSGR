"""战役核心库存、次数和当前难度的识别。"""

from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.emulator.frame import CapturedFrame
from autowsgr.ui.map.data import CAMPAIGN_POSITIONS, CLICK_DIFFICULTY
from autowsgr.ui.map.page import MapPage
from autowsgr.ui.map.panels import campaign
from autowsgr.vision import OCRResult


def _core_rows(*values: str) -> list[list[OCRResult]]:
    return [[OCRResult(text, 1.0)] for text in values]


@pytest.mark.parametrize('width', [960, 1280, 1920])
def test_core_counts_keep_screen_order(panel_ctx: MagicMock, width: int) -> None:
    screen = np.zeros((width * 9 // 16, width, 3), dtype=np.uint8)
    for index, x in enumerate((180, 330, 480, 630, 780), 1):
        screen[105 * width // 1280, x * width // 1280] = 200 + index
    panel_ctx.ocr.recognize_batch.return_value = _core_rows(' 0 ', '8', '20', '153', '1012')
    assert campaign.recognize_campaign_cores(screen, panel_ctx.ocr) == (0, 8, 20, 153, 1012)
    (images,) = panel_ctx.ocr.recognize_batch.call_args.args
    assert [img.max() for img in images] == [201, 202, 203, 204, 205]
    assert all(img.shape[1] < width / 50 for img in images)
    screen[:, : width // 5] = 0
    assert campaign.recognize_campaign_cores(screen, panel_ctx.ocr) is None
    panel_ctx.ocr.recognize_batch.assert_called_once()


@pytest.mark.parametrize(
    'middle',
    [
        [],
        [OCRResult('2', 1.0), OCRResult('3', 1.0)],
        [OCRResult('1', 0.4)],
        [OCRResult('1O', 1.0)],
        [OCRResult('8/8', 1.0)],
        [OCRResult('-1', 1.0)],
    ],
)
def test_incomplete_or_ambiguous_core_counts(panel_ctx: MagicMock, middle: list[OCRResult]) -> None:
    rows = _core_rows('8', '7', '6', '5')
    panel_ctx.ocr.recognize_batch.return_value = rows
    screen = np.full_like(panel_ctx.ctrl.screenshot(), 255)
    assert campaign.recognize_campaign_cores(screen, panel_ctx.ocr) is None
    rows.insert(2, middle)
    assert campaign.recognize_campaign_cores(screen, panel_ctx.ocr) is None


def test_confirm_counts_on_two_distinct_matching_frames(panel_ctx: MagicMock) -> None:
    page = MapPage(panel_ctx)
    screen = np.full_like(panel_ctx.ctrl.screenshot(), 255)
    panel_ctx.ctrl.capture_frame.side_effect = [
        CapturedFrame(screen, i, float(i)) for i in (1, 1, 2, 3)
    ]
    stable = _core_rows('100', '90', '80', '70', '60')
    panel_ctx.ocr.recognize_batch.side_effect = [
        _core_rows('10', '90', '80', '70', '60'),
        stable,
        stable,
    ]
    with (
        patch.object(page, 'ensure_panel') as ensure,
        patch.object(page, 'is_current_page', return_value=True),
        patch.object(page, 'get_active_panel', return_value=campaign.MapPanel.BATTLE),
    ):
        assert page.get_campaign_core_counts() == (100, 90, 80, 70, 60)
    ensure.assert_called_once_with(campaign.MapPanel.BATTLE)
    assert panel_ctx.ctrl.capture_frame.call_count == 4
    panel_ctx.ctrl.click.assert_not_called()


def test_wrong_panel_breaks_confirmation_and_stops(panel_ctx: MagicMock) -> None:
    page = MapPage(panel_ctx)
    screen = np.full_like(panel_ctx.ctrl.screenshot(), 255)
    panel_ctx.ctrl.capture_frame.side_effect = [
        CapturedFrame(screen, None, float(i)) for i in range(4)
    ]
    panel_ctx.ocr.recognize_batch.return_value = _core_rows('9', '5', '7', '0', '3')
    panels = [campaign.MapPanel.BATTLE, campaign.MapPanel.SORTIE] * 2
    with (
        patch.object(page, 'ensure_panel'),
        patch.object(page, 'is_current_page', return_value=True),
        patch.object(page, 'get_active_panel', side_effect=panels),
    ):
        assert page.get_campaign_core_counts() is None
    assert panel_ctx.ocr.recognize_batch.call_count == 2
    panel_ctx.ctrl.click.assert_not_called()


def test_missing_core_ocr_never_clicks(panel_ctx: MagicMock) -> None:
    panel_ctx.ocr = None
    assert MapPage(panel_ctx).get_campaign_core_counts() is None
    panel_ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize(
    ('parts', 'expected'),
    [(['次数 0', ' / 8'], (0, 8)), (['3|10'], (3, 10)), (['剩余 3'], None), ([], None)],
)
def test_campaign_remains(
    panel_ctx: MagicMock, parts: list[str], expected: tuple[int, int] | None
) -> None:
    panel_ctx.ocr.recognize.return_value = [OCRResult(text, 1.0) for text in parts]
    page = MapPage(panel_ctx)
    with patch.object(page, 'ensure_panel') as ensure:
        assert page.get_campaign_remains() == expected
    ensure.assert_called_once_with(campaign.MapPanel.BATTLE)


@pytest.mark.parametrize('already_hard', [False, True])
def test_switch_only_when_needed_and_wait_for_hard_mode(
    panel_ctx: MagicMock, already_hard: bool
) -> None:
    # 按钮显示可切换到的难度。红色表示当前简单，蓝色表示当前困难。
    easy = np.full((540, 960, 3), (141, 46, 52), dtype=np.uint8)
    hard = np.full_like(easy, (29, 139, 234))
    panel_ctx.ctrl.screenshot.side_effect = [hard, hard] if already_hard else [easy, easy, hard]
    page = MapPage(panel_ctx)
    with patch.object(page, 'ensure_panel'), patch.object(campaign, 'wait_for_page'):
        page.enter_campaign(map_index=3, difficulty='hard')
    expected = [] if already_hard else [call(*CLICK_DIFFICULTY)]
    assert panel_ctx.ctrl.click.call_args_list == [*expected, call(*CAMPAIGN_POSITIONS[3])]


def test_unknown_difficulty_stops_before_selecting_a_map(panel_ctx: MagicMock) -> None:
    page = MapPage(panel_ctx)
    with patch.object(page, 'ensure_panel'), pytest.raises(RuntimeError, match='无法识别战役难度'):
        page.enter_campaign()
    panel_ctx.ctrl.click.assert_not_called()
