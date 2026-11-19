"""决战章节导航应等待可读章节号，连续识别失败时停止。"""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.ui.decisive import battle_page
from autowsgr.ui.utils import NavigationError
from autowsgr.vision import OCRResult


@pytest.mark.parametrize(
    ('initial', 'expected'),
    [('Ex-2', battle_page.CLICK_NEXT_CHAPTER), ('Ex-4', battle_page.CLICK_PREV_CHAPTER)],
)
def test_retries_unreadable_frame_before_switching(
    fake_clock: MagicMock, initial: str, expected: tuple[float, float]
) -> None:
    ctx = MagicMock()
    ctx.stop_event.is_set.return_value = False
    ctx.ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    ctx.ocr.recognize_single.side_effect = [OCRResult(t, 1.0) for t in ('Ex-', initial, 'Ex-3')]
    with patch.object(battle_page, 'time', fake_clock):
        battle_page.DecisiveBattlePage(ctx).navigate_to_chapter(3)
    ctx.ctrl.click.assert_called_once_with(*expected)
    assert ctx.ocr.recognize_single.call_count == 3


def test_repeated_ocr_failure_does_not_click(fake_clock: MagicMock) -> None:
    ctx = MagicMock()
    ctx.stop_event.is_set.return_value = False
    ctx.ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    ctx.ocr.recognize_single.return_value = OCRResult('', 0)
    with (
        patch.object(battle_page, 'time', fake_clock),
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='Ex-4'),
    ):
        battle_page.DecisiveBattlePage(ctx).navigate_to_chapter(4)
    assert ctx.ocr.recognize_single.call_count == battle_page._CHAPTER_NAV_MAX_ATTEMPTS
    ctx.ctrl.click.assert_not_called()
