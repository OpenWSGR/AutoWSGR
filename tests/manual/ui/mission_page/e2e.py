"""任务页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/mission_page/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **任务页面** (主页面 → 任务)

测试内容：
    1. 验证初始状态 (任务页面识别)
    2. 任务页面 → ◁ 主页面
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
    from autowsgr.ui.main_page import MainPage
    from autowsgr.ui.mission_page import MissionPage

    mission_page = MissionPage(runner.ctx)

    runner.verify_current('初始验证: 任务页面', '任务页面', MissionPage.is_current_page)
    if runner.aborted:
        return

    runner.execute_step(
        '任务页面 → ◁ 主页面',
        '主页面',
        MainPage.is_current_page,
        mission_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float) -> None:
    """从任意已知页面导航到任务页面。"""
    import time

    from autowsgr.ui.main_page import MainPage

    if not reset_to_main_page(ctx, pause):
        return
    screen = ctx.ctrl.screenshot()
    if MainPage.is_current_page(screen):
        MainPage(ctx).navigate_to(MainPage.Target.TASK)
        time.sleep(pause)


def main() -> None:
    from autowsgr.ui.mission_page import MissionPage

    args = parse_e2e_args(
        '任务页面 (MissionPage) e2e 测试',
        precondition='游戏位于任务页面 (主页面 → 任务)',
        default_log_dir='logs/e2e/mission_page',
    )
    run_page_test(
        args,
        controller_name='任务页面',
        checker=MissionPage.is_current_page,
        navigate=_navigate_to,
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
