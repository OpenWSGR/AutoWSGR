"""面板切换沿用原来的三次上限，补点前须确认仍在原面板。"""

from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.ui import NavigationError
from autowsgr.ui.map.data import CLICK_PANEL, MapPanel
from autowsgr.ui.map.page import MapPage

from ._helpers import map_screen


@pytest.mark.parametrize(
    ('after_timeout', 'clicks'),
    [(MapPanel.BATTLE, 1), (MapPanel.EXERCISE, 1), (MapPanel.SORTIE, 3)],
)
def test_switch_panel_rechecks_active_tab(
    panel_ctx: MagicMock, after_timeout: MapPanel, clicks: int
) -> None:
    ctrl = panel_ctx.ctrl
    initial = map_screen(MapPanel.SORTIE)
    final = map_screen(after_timeout)
    ctrl.screenshot.side_effect = lambda: final if ctrl.capture_frame.call_count > 1 else initial
    page = MapPage(panel_ctx)
    with (
        patch('autowsgr.ui.page.get_current_page', return_value=None),
        patch('autowsgr.infra.logger.save_image') as save,
    ):
        if after_timeout is MapPanel.BATTLE:
            page.switch_panel(MapPanel.BATTLE)
            save.assert_not_called()
        else:
            with pytest.raises(NavigationError):
                page.switch_panel(MapPanel.BATTLE)
            save.assert_called_once_with(final, tag='NavError')
    assert ctrl.click.call_args_list == [call(*CLICK_PANEL[MapPanel.BATTLE])] * clicks
