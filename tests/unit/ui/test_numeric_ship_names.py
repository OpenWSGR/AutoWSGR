"""同一段数字舰名 OCR 在选舰、编队和维修中均不能补成有竞争的长编号。"""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.combat.fleet import ShipSelector, exact_fleet_rules
from autowsgr.constants import ship_name_identity
from autowsgr.context import GameContext
from autowsgr.infra import DecisiveConfig, OCRConfig
from autowsgr.ops.decisive.repair import DecisiveRepairCoordinator
from autowsgr.types import ShipDamageState, ShipType
from autowsgr.ui.bath_page.recognition import _ocr_card
from autowsgr.ui.battle.detection import DetectionMixin
from autowsgr.ui.battle.preparation import BattlePreparationPage
from autowsgr.ui.choose_ship_page import ChooseShipPage
from autowsgr.vision import ocr
from autowsgr.vision.ocr import OCRResult
from autowsgr.vision.ocr_rules import set_user_ship_name_aliases, set_user_ship_name_corrections


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [('U-13', None), ('U-130', None), ('U-10', 'U-10'), ('U-103', 'U-103'), ('U-1308', 'U-1308')],
)
def test_numbered_ship_actions(
    raw: str,
    expected: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ocr, '_ship_name_match_confidence', OCRConfig().ship_name_match_confidence)
    ctrl, engine = MagicMock(), MagicMock()
    ctx = GameContext(ctrl=ctrl, ocr=engine, config=MagicMock())
    screen = np.zeros((720, 1280, 3), np.uint8)
    ctrl.screenshot.return_value = screen
    engine.recognize.return_value = [OCRResult(raw, 0.98, (120, 2, 170, 20))]
    target = 'U-1308'

    page = ChooseShipPage(ctx)
    with (
        patch('autowsgr.ui.utils.ship_list.get_api_dll') as dll,
        patch('autowsgr.ui.choose_ship_page.time.sleep'),
        patch.object(page, '_wait_leave_current_page'),
    ):
        dll.return_value.locate.return_value = [(160, 190)]
        selected = page.change_single_ship(ShipSelector(name=target), use_search=False)
    assert selected == (target if expected == target else None)
    assert ctrl.click.call_count == int(expected == target)

    fleet = BattlePreparationPage(ctx)
    assert fleet.detect_fleet(screen)[0] == expected
    assert fleet.detect_fleet(screen, expected_pool=[target])[0] == expected
    if raw == 'U-13':
        assert fleet.detect_fleet(screen, expected_pool=['U-103'])[0] == 'U-103'
        assert fleet.detect_fleet(screen, expected_pool=['U-103', 'U-10'])[0] is None
        assert fleet.detect_fleet(screen, expected_pool=['U-103', 'U-1308'])[0] is None
        assert fleet.detect_fleet(screen, expected_names=[target])[0] is None

    engine.recognize.side_effect = [
        [OCRResult(raw, 0.98, (10, 125, 60, 140))],
        [OCRResult('01:40:00', 1, (0, 0, 60, 10))],
    ]
    card = _ocr_card(np.zeros((480, 160, 3), np.uint8), engine, 100, 160, 1280)
    assert card is not None
    assert card.name == (expected or '')
    bath = MagicMock()
    bath.recognize_repair_ships.return_value = [card]
    repairs = DecisiveRepairCoordinator(ctx, DecisiveConfig(level1=[target]))
    identity = ship_name_identity(target)
    assert identity
    with patch.object(ctx.stop_event, 'wait'):
        assert repairs._find_card(bath, identity) is (card if expected == target else None)


@pytest.mark.parametrize(
    ('raw', 'target', 'accepted'),
    [
        ('U-17', 'U-96', False),
        ('U-17', 'U-47', False),
        ('U-12', 'U-96', False),
        ('U-12', 'U-14', False),
        ('U-30', 'U-35', False),
        ('U-25', '伊-25', False),
        ('U-13', 'U-10', False),
        ('U-140', 'U-14', False),
        ('U-450', 'U-459', False),
        ('U-13', 'U-96', False),
        ('U-13', 'U-103', True),
        ('U-177', 'U-177', True),
        ('U-96', 'U-96', True),
    ],
)
def test_fleet_retry_cannot_turn_a_rejected_prefix_into_success(
    raw: str,
    target: str,
    accepted: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ocr, '_ship_name_match_confidence', OCRConfig().ship_name_match_confidence)
    ctrl, engine = MagicMock(), MagicMock()
    screen = np.zeros((720, 1280, 3), np.uint8)
    ctrl.screenshot.return_value = screen
    engine.recognize.return_value = [OCRResult(raw, 0.98, (120, 2, 170, 20))]
    fleet = BattlePreparationPage(GameContext(ctrl=ctrl, ocr=engine, config=MagicMock()))
    expected = target if accepted else None
    with (
        patch.object(
            DetectionMixin, 'detect_ship_damage', return_value={0: ShipDamageState.NORMAL}
        ),
        patch.object(fleet, '_recognize_fleet_ship_types', return_value={0: ShipType.SS}),
        patch.object(fleet, '_recognize_fleet_levels', return_value={0: 55}),
        patch.object(fleet, '_full_align', side_effect=InterruptedError) as align,
    ):
        rules = exact_fleet_rules([target])
        if accepted:
            assert fleet.change_fleet(None, rules)
            align.assert_not_called()
        else:
            with pytest.raises(InterruptedError):
                fleet.change_fleet(None, rules)
            align.assert_called_once()
            assert fleet.last_changed_fleet is None
    assert fleet.detect_fleet(screen, expected_names=[target])[0] == expected
    assert fleet.detect_fleet(screen, expected_pool=[target])[0] == expected
    assert fleet._recognize_fleet_names_at_slots(screen, [0], expected_pool=[target])[0] == expected


@pytest.mark.parametrize(
    ('raw', 'actual', 'target'),
    [('U-12', 'U-1206', 'U-14'), ('U-30', 'U-3008', 'U-35')],
)
def test_truncated_number_requires_reread_before_accepting_fleet(
    raw: str,
    actual: str,
    target: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ocr, '_ship_name_match_confidence', OCRConfig().ship_name_match_confidence)
    ctrl, engine = MagicMock(), MagicMock()
    ctrl.screenshot.return_value = np.zeros((720, 1280, 3), np.uint8)
    fleet = BattlePreparationPage(GameContext(ctrl=ctrl, ocr=engine, config=MagicMock()))
    engine.recognize.side_effect = [
        [OCRResult(name, 0.98, (120, 2, 170, 20))] for name in (raw, actual)
    ]
    with (
        patch.object(
            DetectionMixin, 'detect_ship_damage', return_value={0: ShipDamageState.NORMAL}
        ),
        patch.object(fleet, '_recognize_fleet_ship_types', return_value={0: ShipType.SS}),
        patch.object(fleet, '_recognize_fleet_levels', return_value={0: 55}),
        patch.object(fleet, '_full_align', side_effect=InterruptedError) as align,
        pytest.raises(InterruptedError),
    ):
        fleet.change_fleet(None, exact_fleet_rules([target]))
    assert engine.recognize.call_count == 2
    assert align.call_args is not None
    assert align.call_args.args[0][0] == actual
    assert fleet.last_changed_fleet is None


def test_numeric_aliases_do_not_make_context_depend_on_pool_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ocr, '_ship_name_match_confidence', OCRConfig().ship_name_match_confidence)
    engine = MagicMock()
    fleet = BattlePreparationPage(GameContext(ctrl=MagicMock(), ocr=engine, config=MagicMock()))
    screen = np.zeros((720, 1280, 3), np.uint8)
    engine.recognize.return_value = [OCRResult('X-72', 0.98, (120, 2, 170, 20))]
    try:
        for short, long in [('胡德', 'U-1308'), ('U-1308', '胡德')]:
            assert set_user_ship_name_aliases({'X-721': short, 'X-7209': long}) == 2
            assert fleet.detect_fleet(screen, expected_pool=['U-96'])[0] is None
        for names in [('X-721', 'X-72091234'), ('X-72091234', 'X-721')]:
            assert set_user_ship_name_aliases(dict.fromkeys(names, '胡德')) == 2
            assert fleet.detect_fleet(screen, expected_pool=['U-96'])[0] == '胡德'
        assert set_user_ship_name_aliases({'X-72': 'U-96'}) == 1
        assert fleet.detect_fleet(screen)[0] == 'U-96'
        assert set_user_ship_name_aliases({}) == 0
        assert set_user_ship_name_corrections({'X-72': 'U-96'}) == 1
        assert fleet.detect_fleet(screen)[0] == 'U-96'
    finally:
        set_user_ship_name_aliases({})
        set_user_ship_name_corrections({})
