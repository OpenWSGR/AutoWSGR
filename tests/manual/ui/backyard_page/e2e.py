"""后院页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/backyard_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **后院页面** (主页面 → 🏛 主页图标)

测试内容：
    1. 验证初始状态 (后院页面识别)
    2. 后院 → 浴室 → ◁ 后院
    3. 后院 → 食堂 → ◁ 后院
    4. 后院 → ◁ 主页面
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
    from autowsgr.ui.backyard_page import BackyardPage
    from autowsgr.ui.bath_page import BathPage
    from autowsgr.ui.canteen_page import CanteenPage
    from autowsgr.ui.main_page import MainPage

    backyard_page = BackyardPage(runner.ctx)
    bath_page = BathPage(runner.ctx)
    canteen_page = CanteenPage(runner.ctx)

    # Step 0: 验证初始
    runner.verify_current('初始验证: 后院页面', '后院页面', BackyardPage.is_current_page)
    if runner.aborted:
        return

    # Step 1: 后院 → 浴室
    runner.execute_step(
        '后院 → 浴室页面',
        '浴室页面',
        BathPage.is_current_page,
        backyard_page.go_to_bath,
    )
    if runner.aborted:
        return

    # Step 2: 浴室 → ◁ 后院
    runner.execute_step(
        '浴室 → ◁ 后院页面',
        '后院页面',
        BackyardPage.is_current_page,
        bath_page.go_back,
    )
    if runner.aborted:
        return

    # Step 3: 后院 → 食堂
    runner.execute_step(
        '后院 → 食堂页面',
        '食堂页面',
        CanteenPage.is_current_page,
        backyard_page.go_to_canteen,
    )
    if runner.aborted:
        return

    # Step 4: 食堂 → ◁ 后院
    runner.execute_step(
        '食堂 → ◁ 后院页面',
        '后院页面',
        BackyardPage.is_current_page,
        canteen_page.go_back,
    )
    if runner.aborted:
        return

    # Step 5: 后院 → ◁ 主页面
    runner.execute_step(
        '后院 → ◁ 主页面',
        '主页面',
        MainPage.is_current_page,
        backyard_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到后院页面。"""
    import time

    from autowsgr.ui.main_page import MainPage

    if not reset_to_main_page(ctx, pause):
        return
    screen = ctx.ctrl.screenshot()
    if MainPage.is_current_page(screen):
        MainPage(ctx).navigate_to(MainPage.Target.HOME)
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.backyard_page import BackyardPage

    args = parse_e2e_args(
        '后院页面 (BackyardPage) e2e 测试',
        precondition='游戏位于后院页面 (主页面 → 🏛)',
        default_log_dir='logs/e2e/backyard_page',
    )
    run_page_test(
        args,
        controller_name='后院页面',
        checker=BackyardPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
