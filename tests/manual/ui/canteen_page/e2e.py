"""食堂页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/canteen_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **食堂页面** (后院 → 食堂)

测试内容：
    1. 验证初始状态
    2. 食堂页面 → ◁ 后院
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
    from autowsgr.ui.canteen_page import CanteenPage

    canteen_page = CanteenPage(runner.ctx)

    runner.verify_current('初始验证: 食堂页面', '食堂页面', CanteenPage.is_current_page)
    if runner.aborted:
        return

    runner.execute_step(
        '食堂页面 → ◁ 后院',
        '后院',
        BackyardPage.is_current_page,
        canteen_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到食堂页面。"""
    import time

    from autowsgr.ui.backyard_page import BackyardPage
    from autowsgr.ui.main_page import MainPage

    if not reset_to_main_page(ctx, pause):
        return
    screen = ctx.ctrl.screenshot()
    if MainPage.is_current_page(screen):
        MainPage(ctx).navigate_to(MainPage.Target.HOME)
        time.sleep(pause)
        screen = ctx.ctrl.screenshot()
    if BackyardPage.is_current_page(screen):
        BackyardPage(ctx).go_to_canteen()
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.canteen_page import CanteenPage

    args = parse_e2e_args(
        '食堂页面 (CanteenPage) e2e 测试',
        precondition='游戏位于食堂页面 (后院 → 食堂)',
        default_log_dir='logs/e2e/canteen_page',
    )
    run_page_test(
        args,
        controller_name='食堂页面',
        checker=CanteenPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
