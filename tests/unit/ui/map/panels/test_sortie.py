"""章节导航和战利品计数。"""

from itertools import chain, repeat
from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.ui import BattlePreparationPage
from autowsgr.ui.map.data import (
    CHAPTER_NAV_MAX_ATTEMPTS,
    CLICK_ENTER_SORTIE,
    CLICK_MAP_NEXT,
    CLICK_MAP_PREV,
    MapPanel,
)
from autowsgr.ui.map.page import MapPage
from autowsgr.ui.map.panels.sortie import recognize_loot_count, recognize_ship_count
from autowsgr.ui.utils import NavigationError
from autowsgr.vision import OCRResult

from ._helpers import map_screen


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


@pytest.mark.parametrize(
    ('loot', 'ship', 'expected'),
    [
        ('/50', '0/500', (None, 0)),
        ('0/50', '/500', (0, None)),
    ],
)
def test_bad_numerator_does_not_discard_other_counter(
    panel_ctx: MagicMock, loot: str, ship: str, expected: tuple[int | None, int | None]
) -> None:
    panel_ctx.ocr.recognize_single.side_effect = [OCRResult(loot, 1.0), OCRResult(ship, 1.0)]
    counts = MapPage(panel_ctx).get_loot_and_ship_count()
    assert (counts.loot, counts.ship) == expected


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
        read = panel_ctx.ocr.recognize_maxlen
        read.side_effect = [OCRResult(f'{n}-1', 1.0) for n in chapters]
        with patch.object(page, 'click_chapter') as click:
            assert page.navigate_to_chapter(target) == target
        assert click.call_args_list == [call(step) for step in steps]
        assert read.call_count == len(chapters)

    def test_unreadable_map_stops_navigation(self, panel_ctx: MagicMock) -> None:
        page = MapPage(panel_ctx)
        with patch.object(page, 'recognize_map', return_value=None):
            assert page.navigate_to_chapter(5) is None
        panel_ctx.ctrl.click.assert_not_called()

    def test_repeated_chapter_confirmation_mismatch_stops_without_clicking(
        self, panel_ctx: MagicMock
    ) -> None:
        # 每轮初次读到目标，等待后二次确认却回到了原图。
        readings = [OCRResult('9-2', 1.0)] * 3 + [OCRResult('1-1', 1.0)] * 3
        panel_ctx.ocr.recognize_maxlen.side_effect = readings * CHAPTER_NAV_MAX_ATTEMPTS
        assert MapPage(panel_ctx).navigate_to_chapter(9) is None
        panel_ctx.ctrl.click.assert_not_called()

    @pytest.mark.parametrize(('start', 'target'), [(1, 9), (9, 1)])
    def test_stalled_batch_retries_one_chapter_at_a_time(
        self, panel_ctx: MagicMock, start: int, target: int
    ) -> None:
        page = MapPage(panel_ctx)
        chapter = start

        def jump(step: int) -> None:
            nonlocal chapter
            if abs(step) == 1:
                chapter += step

        panel_ctx.ocr.recognize_maxlen.side_effect = lambda _: OCRResult(f'{chapter}-1', 1.0)
        with patch.object(page, 'click_chapter', side_effect=jump) as click:
            assert page.navigate_to_chapter(target) == target
        assert chapter == target
        direction = 1 if target > start else -1
        assert click.call_args_list == [
            call(3 * direction),
            call(3 * direction),
            call(2 * direction),
            *([call(direction)] * 8),
        ]

    def test_persistent_1_1_stops_after_adjacent_chapter_retries(
        self, panel_ctx: MagicMock
    ) -> None:
        panel_ctx.ocr.recognize_maxlen.return_value = OCRResult('1-1/母港附近海域', 0.62)
        page = MapPage(panel_ctx)
        with (
            patch.object(page, 'ensure_panel'),
            patch('autowsgr.ui.map.panels.sortie.click_and_wait_for_page') as enter,
            patch('autowsgr.infra.logger.save_image'),
            pytest.raises(NavigationError, match='9-2'),
        ):
            page.enter_sortie(9, 2)
        enter.assert_not_called()
        assert panel_ctx.ctrl.click.call_count == 5
        panel_ctx.ctrl.click.assert_called_with(0.1, pytest.approx(0.676))

    @pytest.mark.parametrize('last', ['1-1', ''])
    def test_unstable_target_never_counts_as_confirmation(
        self, panel_ctx: MagicMock, last: str
    ) -> None:
        readings = ['9-1', '9-1', last] * 2 + ['1-1'] * 3 + ['9-1'] * 6
        panel_ctx.ocr.recognize_maxlen.side_effect = [OCRResult(s, 1.0) for s in readings]
        page = MapPage(panel_ctx)
        with patch.object(page, 'click_chapter') as click:
            assert page.navigate_to_chapter(9) == 9
        assert click.call_args_list == [call(3), call(3), call(2)]


class TestEnterSortie:
    @pytest.mark.parametrize('title', ['9-2', '9-3', '1-2', ''])
    def test_retry_only_on_confirmed_chapter_and_map(
        self, panel_ctx: MagicMock, title: str
    ) -> None:
        page = MapPage(panel_ctx)
        ctrl = panel_ctx.ctrl
        ctrl.screenshot.return_value = map_screen(MapPanel.SORTIE)
        panel_ctx.ocr.recognize_maxlen.side_effect = chain(
            repeat(OCRResult('9-2', 1.0), 6), repeat(OCRResult(title, 1.0))
        )
        with (
            patch.object(page, 'ensure_panel'),
            patch('autowsgr.ui.page.get_current_page', return_value=None),
            patch('autowsgr.infra.logger.save_image'),
            patch.object(
                BattlePreparationPage,
                'is_current_page',
                side_effect=lambda _: ctrl.click.call_count == 2,
            ),
        ):
            if title == '9-2':
                page.enter_sortie('9', '2')
                assert ctrl.click.call_args_list == [call(*CLICK_ENTER_SORTIE)] * 2
            else:
                with pytest.raises(NavigationError, match='9-2'):
                    page.enter_sortie('9', '2')
                ctrl.click.assert_called_once_with(*CLICK_ENTER_SORTIE)

    def test_numeric_strings_switch_chapter_and_retry_a_missed_page_turn(
        self, panel_ctx: MagicMock
    ) -> None:
        page = MapPage(panel_ctx)
        chapter, number = 1, 1
        turns = 0

        def jump(step: int) -> None:
            nonlocal chapter
            chapter += step

        def turn(x: float, y: float) -> None:
            nonlocal turns, number
            assert chapter == 9
            assert (x, y) == CLICK_MAP_NEXT
            turns += 1
            if turns == 2:
                number += 1

        panel_ctx.ocr.recognize_maxlen.side_effect = lambda _: OCRResult(f'{chapter}-{number}', 1.0)
        panel_ctx.ctrl.click.side_effect = turn
        with (
            patch.object(page, 'ensure_panel'),
            patch.object(page, 'click_chapter', side_effect=jump),
            patch('autowsgr.ui.map.panels.sortie.click_and_wait_for_page') as enter,
        ):
            page.enter_sortie('9', '2')
        assert (chapter, number) == (9, 2)
        enter.assert_called_once()
        assert enter.call_args.kwargs['click_coord'] == CLICK_ENTER_SORTIE

    @pytest.mark.parametrize('title', ['9-3', '1-2', '', '9-9'])
    def test_never_enters_an_unconfirmed_map(self, panel_ctx: MagicMock, title: str) -> None:
        page = MapPage(panel_ctx)
        panel_ctx.ocr.recognize_maxlen.side_effect = chain(
            repeat(OCRResult('9-3', 1.0), 6), repeat(OCRResult(title, 1.0))
        )
        with (
            patch.object(page, 'ensure_panel'),
            patch('autowsgr.ui.map.panels.sortie.click_and_wait_for_page') as enter,
            patch('autowsgr.infra.logger.save_image'),
            pytest.raises(NavigationError, match='9-2'),
        ):
            page.enter_sortie(9, 2)
        enter.assert_not_called()
        attempts = 3 if title == '9-3' else 1
        assert panel_ctx.ctrl.click.call_args_list == [call(*CLICK_MAP_PREV)] * attempts

    def test_already_on_target_reuses_confirmed_title(self, panel_ctx: MagicMock) -> None:
        page = MapPage(panel_ctx)
        panel_ctx.ocr.recognize_maxlen.return_value = OCRResult('9-21大洋南湾', 0.86)
        with (
            patch.object(page, 'ensure_panel'),
            patch('autowsgr.ui.map.panels.sortie.click_and_wait_for_page') as enter,
        ):
            page.enter_sortie(9, 2)
        assert panel_ctx.ocr.recognize_maxlen.call_count == 6
        panel_ctx.ctrl.click.assert_not_called()
        enter.assert_called_once()

    @pytest.mark.parametrize(('chapter', 'number'), [('11', '1'), ('9', '6'), ('9', '0')])
    def test_invalid_string_numbers_never_navigate(
        self, panel_ctx: MagicMock, chapter: str, number: str
    ) -> None:
        page = MapPage(panel_ctx)
        with patch.object(page, 'ensure_panel'), pytest.raises(ValueError, match='章节'):
            page.enter_sortie(chapter, number)
        panel_ctx.ctrl.click.assert_not_called()


def test_navigate_to_map_preserves_current_chapter(panel_ctx: MagicMock) -> None:
    page = MapPage(panel_ctx)
    panel_ctx.ocr.recognize_maxlen.side_effect = [
        OCRResult(name, 1.0) for name in ['9-1'] * 3 + ['9-3'] * 3 + ['9-4'] * 3
    ]
    page.navigate_to_map(4)
    assert panel_ctx.ctrl.click.call_args_list == [call(*CLICK_MAP_NEXT)] * 4


@pytest.mark.parametrize(
    ('numbers', 'clicks'),
    [
        ([1, 2, 3, 4, 5, 6], 9),
        ([1, 2, 2, 3, 3, 4, 4, 5, 5, 6], 13),
    ],
)
def test_slow_page_turns_do_not_exhaust_retries_while_making_progress(
    panel_ctx: MagicMock, numbers: list[int], clicks: int
) -> None:
    panel_ctx.ocr.recognize_maxlen.side_effect = [
        OCRResult(f'2-{number}', 1.0) for number in numbers for _ in range(3)
    ]
    MapPage(panel_ctx).navigate_to_map(6)
    # 首轮五次点击只生效一次，之后每次或每两次点击前进一页。
    assert panel_ctx.ctrl.click.call_args_list == [call(*CLICK_MAP_NEXT)] * clicks


def test_oscillating_pages_do_not_reset_retries(panel_ctx: MagicMock) -> None:
    panel_ctx.ocr.recognize_maxlen.side_effect = [
        OCRResult(f'2-{number}', 1.0) for number in [4, 3, 4, 3] for _ in range(3)
    ]
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='2-5'),
    ):
        MapPage(panel_ctx).navigate_to_map(5)
    assert panel_ctx.ctrl.click.call_args_list == [call(*CLICK_MAP_NEXT)] * 3


def test_navigate_to_map_requires_initial_title(panel_ctx: MagicMock) -> None:
    panel_ctx.ocr.recognize_maxlen.return_value = OCRResult('', 0.0)
    with (
        patch('autowsgr.infra.logger.save_image'),
        pytest.raises(NavigationError, match='当前地图'),
    ):
        MapPage(panel_ctx).navigate_to_map(2)
    panel_ctx.ctrl.click.assert_not_called()
