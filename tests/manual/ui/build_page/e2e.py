"""建造页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/build_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **建造页面** (侧边栏 → 建造)

测试内容：
    1. 验证初始状态及当前标签
    2. 标签切换: 建造 → 解体 → 开发 → 废弃 → 建造
    3. 建造页面 → ◁ 侧边栏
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
    from autowsgr.ui.build_page import BuildPage, BuildTab
    from autowsgr.ui.sidebar_page import SidebarPage

    build_page = BuildPage(runner.ctx)

    runner.verify_current('初始验证: 建造页面', '建造页面', BuildPage.is_current_page)
    if runner.aborted:
        return

    runner.read_state(
        '建造页面',
        readers={'当前标签': BuildPage.get_active_tab},
    )

    for tab in [BuildTab.DESTROY, BuildTab.DEVELOP, BuildTab.DISCARD, BuildTab.BUILD]:
        runner.execute_step(
            f'切换标签 → {tab.value}',
            '建造页面',
            BuildPage.is_current_page,
            lambda t=tab: build_page.switch_tab(t),
        )
        if runner.aborted:
            return

    runner.execute_step(
        '建造页面 → ◁ 侧边栏',
        '侧边栏',
        SidebarPage.is_current_page,
        build_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到建造页面。"""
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
        SidebarPage(ctx).go_to_build()
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.build_page import BuildPage

    args = parse_e2e_args(
        '建造页面 (BuildPage) e2e 测试',
        precondition='游戏位于建造页面 (侧边栏 → 建造)',
        default_log_dir='logs/e2e/build_page',
    )
    run_page_test(
        args,
        controller_name='建造页面',
        checker=BuildPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
