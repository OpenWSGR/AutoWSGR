"""浴室页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/bath_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **浴室页面** (后院 → 浴室)

测试内容：
    1. 验证初始状态
    2. 读取页面状态（当前修理槽信息）
    3. 浴室页面 → ◁ 后院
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

    bath_page = BathPage(runner.ctx)

    runner.verify_current('初始验证: 浴室页面', '浴室页面', BathPage.is_current_page)
    if runner.aborted:
        return

    runner.read_state(
        '浴室页面',
        readers={'修理中船舰数': lambda _s: '（需手动读取）'},
    )

    runner.execute_step(
        '浴室页面 → ◁ 后院',
        '后院',
        BackyardPage.is_current_page,
        bath_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到浴室页面。"""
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
        BackyardPage(ctx).go_to_bath()
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.bath_page import BathPage

    args = parse_e2e_args(
        '浴室页面 (BathPage) e2e 测试',
        precondition='游戏位于浴室页面 (后院 → 浴室)',
        default_log_dir='logs/e2e/bath_page',
    )
    run_page_test(
        args,
        controller_name='浴室页面',
        checker=BathPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
