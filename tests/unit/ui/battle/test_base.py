"""出征准备页面的面板和位置约定。"""

from unittest.mock import MagicMock

import pytest

from autowsgr.ui.battle.base import CLICK_PANEL, PANEL_PROBE, BaseBattlePreparation, Panel
from autowsgr.ui.battle.constants import CLICK_SHIP_SLOT


def test_each_panel_has_distinct_click_and_probe_coordinates() -> None:
    for positions in (CLICK_PANEL, PANEL_PROBE):
        assert set(positions) == set(Panel)
        assert len(set(positions.values())) == len(Panel)
        assert all(0 <= x <= 1 and 0 <= y <= 1 for x, y in positions.values())


@pytest.mark.parametrize('slot', [0, 5])
def test_click_ship_slot_uses_zero_based_positions(slot: int) -> None:
    ctx = MagicMock()
    BaseBattlePreparation(ctx).click_ship_slot(slot)
    ctx.ctrl.click.assert_called_once_with(*CLICK_SHIP_SLOT[slot])


@pytest.mark.parametrize('slot', [-1, 6])
def test_invalid_ship_slot_does_not_click(slot: int) -> None:
    ctx = MagicMock()
    with pytest.raises(ValueError, match='0-5'):
        BaseBattlePreparation(ctx).click_ship_slot(slot)
    ctx.ctrl.click.assert_not_called()
