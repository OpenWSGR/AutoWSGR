"""选择修理目标时区分无候选、列表末尾与浴场已满。"""

from unittest.mock import MagicMock, patch

import pytest

from autowsgr.ui.bath_page.page import BathPage, RepairShipInfo
from autowsgr.ui.utils import NavigationError


def test_repair_cards_use_the_configured_general_ocr():
    ctx = MagicMock()
    page = BathPage(ctx)
    with (
        patch('autowsgr.vision.OCREngine.create') as create,
        patch('autowsgr.ui.bath_page.recognition.recognize_repair_cards') as recognize,
    ):
        page.recognize_repair_ships()
        create.assert_not_called()
        recognize.assert_called_once_with(ctx.ctrl.screenshot.return_value, ctx.ocr)
        ctx.ocr = None
        page.recognize_repair_ships()
        create.assert_called_once_with()
        recognize.assert_called_with(ctx.ctrl.screenshot.return_value, create.return_value)


@pytest.mark.parametrize(('closed', 'expected'), [(True, 3600), (False, -2)])
def test_repair_longest_skips_blocked_and_unnamed_cards(closed: bool, expected: int) -> None:
    ctx = MagicMock()
    page = BathPage(ctx)
    blocked = RepairShipInfo('A', (0.2, 0.5), '03:00:00')
    target = RepairShipInfo('B', (0.4, 0.5), '01:00:00')
    shorter = RepairShipInfo('C', (0.6, 0.5), '00:59:59')
    unknown = RepairShipInfo('', (0.8, 0.5), '05:00:00')
    with (
        patch.object(
            page, 'recognize_repair_ships', side_effect=[[blocked] * 5, [unknown, shorter, target]]
        ),
        patch.object(page, '_swipe_left') as swipe,
        patch.object(page, 'wait_repair_accepted', return_value=closed),
    ):
        assert page.repair_longest(blacklist={'A'}) == expected
    swipe.assert_called_once_with()
    ctx.ctrl.click.assert_called_once_with(*target.position)


def test_partial_last_page_never_repeats_or_clicks_an_excluded_ship() -> None:
    ctx = MagicMock()
    page = BathPage(ctx)
    with (
        patch('autowsgr.infra.logger.save_image'),
        patch.object(BathPage, 'has_choose_repair_overlay', return_value=True),
        patch.object(
            page, 'recognize_repair_ships', return_value=[RepairShipInfo('A', (0.2, 0.5))]
        ),
    ):
        assert page.repair_longest(blacklist={'A'}) == -1
        with pytest.raises(NavigationError, match='未找到'):
            page.repair_ship('B')
    ctx.ctrl.swipe.assert_not_called()
    ctx.ctrl.click.assert_not_called()


@pytest.mark.parametrize(('time', 'seconds'), [('00:00:00', 0), ('10:02:03', 36123)])
def test_repair_duration(time: str, seconds: int) -> None:
    assert RepairShipInfo('A', (0.5, 0.5), time).repair_seconds == seconds


@pytest.mark.parametrize('time', ['', 'bad', '01:xx:03'])
def test_unreadable_duration_never_means_zero_seconds(time: str) -> None:
    with pytest.raises(ValueError, match='时长'):
        _ = RepairShipInfo('A', (0.5, 0.5), time).repair_seconds


@pytest.mark.parametrize('unreadable', ['', '01:61:00'])
def test_unreadable_card_does_not_block_another_confirmed_quote(unreadable: str) -> None:
    ctx = MagicMock()
    page = BathPage(ctx)
    unknown = RepairShipInfo('甲', (0.2, 0.5), unreadable)
    target = RepairShipInfo('乙', (0.4, 0.5), '00:00:00')
    accepted = MagicMock()
    with (
        patch.object(page, 'recognize_repair_ships', return_value=[unknown, target]),
        patch.object(page, 'wait_repair_accepted', return_value=True),
    ):
        assert page.repair_longest(on_accepted=accepted) == 0
    ctx.ctrl.click.assert_called_once_with(*target.position)
    accepted.assert_called_once_with('乙', 0)
