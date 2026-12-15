"""强化页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/intensify_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **强化页面** (侧边栏 → 强化)

测试内容：
    1. 验证初始状态及当前标签
    2. 标签切换: 强化 → 改修 → 技能 → 强化
    3. 强化页面 → ◁ 侧边栏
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
    from autowsgr.ui.intensify_page import IntensifyPage, IntensifyTab
    from autowsgr.ui.sidebar_page import SidebarPage

    intensify_page = IntensifyPage(runner.ctx)

    runner.verify_current('初始验证: 强化页面', '强化页面', IntensifyPage.is_current_page)
    if runner.aborted:
        return

    runner.read_state(
        '强化页面',
        readers={'当前标签': IntensifyPage.get_active_tab},
    )

    for tab in [IntensifyTab.REMAKE, IntensifyTab.SKILL, IntensifyTab.INTENSIFY]:
        runner.execute_step(
            f'切换标签 → {tab.value}',
            '强化页面',
            IntensifyPage.is_current_page,
            lambda t=tab: intensify_page.switch_tab(t),
        )
        if runner.aborted:
            return

    runner.execute_step(
        '强化页面 → ◁ 侧边栏',
        '侧边栏',
        SidebarPage.is_current_page,
        intensify_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到强化页面。"""
    import time

    from autowsgr.ui.main_page import MainPage
    from autowsgr.ui.sidebar_page import SidebarPage

    if not reset_to_main_page(ctx, pause):
        return
    screen = ctx.ctrl.screenshot()
    if MainPage.is_current_page(screen):
        MainPage(ctx).navigate_to(MainPage.Target.SIDEBAR)
        time.sleep(pause)
        screen = ctx.ctrl.screenshot()
    if SidebarPage.is_current_page(screen):
        SidebarPage(ctx).go_to_intensify()
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.intensify_page import IntensifyPage

    args = parse_e2e_args(
        '强化页面 (IntensifyPage) e2e 测试',
        precondition='游戏位于强化页面 (侧边栏 → 强化)',
        default_log_dir='logs/e2e/intensify_page',
    )
    run_page_test(
        args,
        controller_name='强化页面',
        checker=IntensifyPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
