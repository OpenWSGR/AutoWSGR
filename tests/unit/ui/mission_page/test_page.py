"""任务分页中的重复行与滚动终止。"""

from unittest.mock import MagicMock, patch

from autowsgr.ui.mission_page.data import MissionInfo, MissionPanel
from autowsgr.ui.mission_page.page import MissionPage


def test_repeated_page_stops_scrolling_without_losing_order() -> None:
    ctx = MagicMock()
    page = MissionPage(ctx)
    first, second, third = [MissionInfo(name, name, 0, False, 1.0) for name in 'ABC']
    frames = [[first, second], [second, third], [second, third]]
    with (
        patch.object(page, 'switch_panel') as switch,
        patch.object(page, 'recognize_missions', side_effect=frames),
        patch('autowsgr.ui.mission_page.page.time.sleep'),
    ):
        results = page.recognize_all_missions(panel=MissionPanel.WEEKLY)
    switch.assert_called_once_with(MissionPanel.WEEKLY)
    assert results == [first, second, third]
    assert ctx.ctrl.swipe.call_count == 2
