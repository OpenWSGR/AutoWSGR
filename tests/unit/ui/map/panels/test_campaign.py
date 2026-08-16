"""战役次数和当前难度的识别。"""

from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.ui.map.data import CAMPAIGN_POSITIONS, CLICK_DIFFICULTY
from autowsgr.ui.map.page import MapPage
from autowsgr.ui.map.panels import campaign
from autowsgr.vision import OCRResult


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
