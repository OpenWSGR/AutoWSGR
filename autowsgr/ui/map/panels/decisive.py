"""决战面板 Mixin — 进入决战总览页。"""

from __future__ import annotations

import time

from autowsgr.infra.logger import get_logger
from autowsgr.types import PageName
from autowsgr.ui.map.base import BaseMapPage
from autowsgr.ui.map.data import CLICK_ENTER_DECISIVE, MapPanel
from autowsgr.ui.utils import click_and_wait_for_page


_log = get_logger('ui')


class DecisivePanelMixin(BaseMapPage):
    """Mixin: 决战面板操作 — 进入决战。"""

    def enter_decisive(self) -> None:
        """从地图页进入决战总览页。

        Raises
        ------
        NavigationError
            超时未到达决战页面。
        """
        from autowsgr.ui.decisive.battle_page import DecisiveBattlePage

        _log.info('[UI] 地图页面 → 决战页面')

        # 0. 等待一下，确保地图页面加载完成
        time.sleep(0.5)

        # 1. 确保在决战面板
        self.ensure_panel(MapPanel.DECISIVE)
        time.sleep(0.5)

        # 2. 点击进入
        click_and_wait_for_page(
            self._ctrl,
            click_coord=CLICK_ENTER_DECISIVE,
            checker=DecisiveBattlePage.is_current_page,
            retry_if=lambda s: self._on_panel(s, MapPanel.DECISIVE),
            stop_event=self._ctx.stop_event,
            source='地图-决战面板',
            target=PageName.DECISIVE_BATTLE,
        )
