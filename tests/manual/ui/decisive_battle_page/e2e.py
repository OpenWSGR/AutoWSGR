"""决战页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/decisive_battle_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **决战总览页面** (地图 → 决战面板 → 点击进入)

测试内容：
    1. 验证初始状态
    2. 向前翻一章 (go_prev_chapter)，再向后翻一章还原 (go_next_chapter)
    3. 决战页面 → ◁ 主页面
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from tests.manual.ui._framework import (
    UIControllerTestRunner,
    parse_e2e_args,
    reset_to_main_page,
    run_page_test,
)


if TYPE_CHECKING:
    from autowsgr.context import GameContext


def run_test(runner: UIControllerTestRunner) -> None:
    from autowsgr.ui.decisive.battle_page import DecisiveBattlePage
    from autowsgr.ui.main_page import MainPage

    db_page = DecisiveBattlePage(runner.ctx)

    runner.verify_current('初始验证: 决战页面', '决战页面', DecisiveBattlePage.is_current_page)
    if runner.aborted:
        return

    runner.execute_step(
        '决战页面 → ◁ 前一章节',
        '决战页面',
        DecisiveBattlePage.is_current_page,
        db_page.go_prev_chapter,
    )
    if runner.aborted:
        return

    runner.execute_step(
        '决战页面 → ▷ 后一章节 (还原)',
        '决战页面',
        DecisiveBattlePage.is_current_page,
        db_page.go_next_chapter,
    )
    if runner.aborted:
        return

    runner.execute_step(
        '决战页面 → ◁ 主页面',
        '主页面',
        MainPage.is_current_page,
        db_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到决战总览。"""
    import time

    from autowsgr.ui.main_page import MainPage
    from autowsgr.ui.map.data import MapPanel
    from autowsgr.ui.map.page import MapPage

    if not reset_to_main_page(ctx, pause):
        return
    screen = ctx.ctrl.screenshot()
    if MainPage.is_current_page(screen):
        MainPage(ctx).navigate_to(MainPage.Target.SORTIE)
        time.sleep(pause)
        screen = ctx.ctrl.screenshot()
    if MapPage.is_current_page(screen):
        if MapPage.get_active_panel(screen) != MapPanel.DECISIVE:
            MapPage(ctx).switch_panel(MapPanel.DECISIVE)
            time.sleep(pause)
            screen = ctx.ctrl.screenshot()
        MapPage(ctx).enter_decisive()
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.decisive.battle_page import DecisiveBattlePage

    args = parse_e2e_args(
        '决战页面 (DecisiveBattlePage) e2e 测试',
        precondition='游戏位于决战总览页面 (地图 → 决战面板 → 点击进入)',
        default_log_dir='logs/e2e/decisive_battle_page',
    )
    run_page_test(
        args,
        controller_name='决战页面',
        checker=DecisiveBattlePage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
