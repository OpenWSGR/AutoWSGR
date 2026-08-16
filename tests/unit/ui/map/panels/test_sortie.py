"""章节导航和战利品计数。"""

from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.ui.map.page import MapPage
from autowsgr.ui.map.panels.sortie import recognize_loot_count, recognize_ship_count
from autowsgr.vision import OCRResult


@pytest.mark.parametrize(
    ('text', 'expected'),
    [('42', None), ('17/50', 17), ('17150', 17), ('1750', 17), ('0|50', 0), ('', None)],
)
def test_loot_count_requires_a_recognizable_denominator(
    panel_ctx: MagicMock, text: str, expected: int | None
) -> None:
    panel_ctx.ocr.recognize_single.return_value = OCRResult(text, 1.0)
    assert recognize_loot_count(panel_ctx.ctrl.screenshot(), panel_ctx.ocr) == expected


def test_ship_count_uses_its_own_denominator(panel_ctx: MagicMock) -> None:
    panel_ctx.ocr.recognize_single.side_effect = [OCRResult('231500', 1.0), OCRResult('/500', 1.0)]
    assert recognize_ship_count(panel_ctx.ctrl.screenshot(), panel_ctx.ocr) == 23
    with pytest.raises(ValueError, match='分子部分无数字'):
        recognize_ship_count(panel_ctx.ctrl.screenshot(), panel_ctx.ocr)


class TestNavigateToChapter:
    def test_missing_selection_does_not_click(self, panel_ctx: MagicMock) -> None:
        page = MapPage(panel_ctx)
        with patch.object(page, 'find_selected_chapter_y', return_value=None):
            page.click_chapter(1)
        panel_ctx.ctrl.click.assert_not_called()

    def test_invalid_chapter_raises(self, panel_ctx: MagicMock) -> None:
        for chapter in (0, 11):
            with pytest.raises(ValueError, match='1-10'):
                MapPage(panel_ctx).navigate_to_chapter(chapter)

    def test_no_ocr_raises(self, panel_ctx: MagicMock) -> None:
        panel_ctx.ocr = None
        with pytest.raises(RuntimeError, match='OCR'):
            MapPage(panel_ctx).navigate_to_chapter(5)

    @pytest.mark.parametrize(('start', 'target', 'steps'), [(1, 9, [3, 3, 2]), (9, 4, [-3, -2])])
    def test_waits_for_stable_ocr_then_confirms_target_twice(
        self, panel_ctx: MagicMock, start: int, target: int, steps: list[int]
    ) -> None:
        page = MapPage(panel_ctx)
        chapters = [2, 3, 2] + [start] * 3 + [target] * 6
        readings = [MagicMock(chapter=n) for n in chapters]
        with (
            patch.object(page, 'recognize_map', side_effect=readings) as read,
            patch.object(page, 'click_chapter') as click,
        ):
            assert page.navigate_to_chapter(target) == target
        assert click.call_args_list == [call(step) for step in steps]
        assert read.call_count == len(chapters)

    def test_unreadable_map_stops_navigation(self, panel_ctx: MagicMock) -> None:
        page = MapPage(panel_ctx)
        with patch.object(page, 'recognize_map', return_value=None):
            assert page.navigate_to_chapter(5) is None
        panel_ctx.ctrl.click.assert_not_called()
