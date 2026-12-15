"""好友页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/friend_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **好友页面** (侧边栏 → 好友)

测试内容：
    1. 验证初始状态
    2. 好友页面 → ◁ 侧边栏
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
    from autowsgr.ui.friend_page import FriendPage
    from autowsgr.ui.sidebar_page import SidebarPage

    friend_page = FriendPage(runner.ctx)

    runner.verify_current('初始验证: 好友页面', '好友页面', FriendPage.is_current_page)
    if runner.aborted:
        return

    runner.execute_step(
        '好友页面 → ◁ 侧边栏',
        '侧边栏',
        SidebarPage.is_current_page,
        friend_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到好友页面。"""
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
        SidebarPage(ctx).go_to_friend()
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.friend_page import FriendPage

    args = parse_e2e_args(
        '好友页面 (FriendPage) e2e 测试',
        precondition='游戏位于好友页面 (侧边栏 → 好友)',
        default_log_dir='logs/e2e/friend_page',
    )
    run_page_test(
        args,
        controller_name='好友页面',
        checker=FriendPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
