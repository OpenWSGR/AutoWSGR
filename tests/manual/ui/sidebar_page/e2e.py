"""侧边栏页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/sidebar_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **侧边栏** (主页面 → ≡ 菜单)

测试内容：
    1. 验证初始状态 (侧边栏识别)
    2. 侧边栏 → 建造页面 (4 标签切换) → ◁ 侧边栏
    3. 侧边栏 → 强化页面 (3 标签切换) → ◁ 侧边栏
    4. 侧边栏 → 好友页面 → ◁ 侧边栏
    5. 侧边栏 → close → 主页面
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


def run_test(runner: UIControllerTestRunner) -> None:  # noqa: PLR0911
    from autowsgr.ui.build_page import BuildPage, BuildTab
    from autowsgr.ui.friend_page import FriendPage
    from autowsgr.ui.intensify_page import IntensifyPage, IntensifyTab
    from autowsgr.ui.main_page import MainPage
    from autowsgr.ui.sidebar_page import SidebarPage, SidebarTarget

    sidebar_page = SidebarPage(runner.ctx)
    build_page = BuildPage(runner.ctx)
    intensify_page = IntensifyPage(runner.ctx)
    friend_page = FriendPage(runner.ctx)

    # Step 0: 验证初始
    runner.verify_current('初始验证: 侧边栏', '侧边栏', SidebarPage.is_current_page)
    if runner.aborted:
        return

    # Step 1: 侧边栏 → 建造
    runner.execute_step(
        '侧边栏 → 建造页面',
        '建造页面',
        BuildPage.is_current_page,
        lambda: sidebar_page.navigate_to(SidebarTarget.BUILD),
    )
    if runner.aborted:
        return

    # Step 2-4: 建造页面内标签切换
    for tab in [BuildTab.DESTROY, BuildTab.DEVELOP, BuildTab.DISCARD, BuildTab.BUILD]:
        runner.execute_step(
            f'建造: 切换标签 → {tab.value}',
            '建造页面',
            BuildPage.is_current_page,
            lambda t=tab: build_page.switch_tab(t),
        )
        if runner.aborted:
            return

    # Step 5: 建造 → ◁ 侧边栏
    runner.execute_step(
        '建造页面 → ◁ 侧边栏',
        '侧边栏',
        SidebarPage.is_current_page,
        build_page.go_back,
    )
    if runner.aborted:
        return

    # Step 6: 侧边栏 → 强化
    runner.execute_step(
        '侧边栏 → 强化页面',
        '强化页面',
        IntensifyPage.is_current_page,
        lambda: sidebar_page.navigate_to(SidebarTarget.INTENSIFY),
    )
    if runner.aborted:
        return

    # Step 7-8: 强化页面内标签切换
    for tab in [IntensifyTab.REMAKE, IntensifyTab.SKILL, IntensifyTab.INTENSIFY]:
        runner.execute_step(
            f'强化: 切换标签 → {tab.value}',
            '强化页面',
            IntensifyPage.is_current_page,
            lambda t=tab: intensify_page.switch_tab(t),
        )
        if runner.aborted:
            return

    # Step 9: 强化 → ◁ 侧边栏
    runner.execute_step(
        '强化页面 → ◁ 侧边栏',
        '侧边栏',
        SidebarPage.is_current_page,
        intensify_page.go_back,
    )
    if runner.aborted:
        return

    # Step 10: 侧边栏 → 好友
    runner.execute_step(
        '侧边栏 → 好友页面',
        '好友页面',
        FriendPage.is_current_page,
        lambda: sidebar_page.navigate_to(SidebarTarget.FRIEND),
    )
    if runner.aborted:
        return

    # Step 11: 好友 → ◁ 侧边栏
    runner.execute_step(
        '好友页面 → ◁ 侧边栏',
        '侧边栏',
        SidebarPage.is_current_page,
        friend_page.go_back,
    )
    if runner.aborted:
        return

    # Step 12: 侧边栏 → close → 主页面
    runner.execute_step(
        '侧边栏 → close → 主页面',
        '主页面',
        MainPage.is_current_page,
        sidebar_page.close,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到侧边栏。"""
    import time

    from autowsgr.ui.main_page import MainPage

    if not reset_to_main_page(ctx, pause):
        return
    screen = ctx.ctrl.screenshot()
    if MainPage.is_current_page(screen):
        MainPage(ctx).navigate_to(MainPage.Target.SIDEBAR)
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.sidebar_page import SidebarPage

    args = parse_e2e_args(
        '侧边栏 (SidebarPage) e2e 测试',
        precondition='游戏位于侧边栏 (主页面 → ≡)',
        default_log_dir='logs/e2e/sidebar_page',
    )
    run_page_test(
        args,
        controller_name='侧边栏',
        checker=SidebarPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
