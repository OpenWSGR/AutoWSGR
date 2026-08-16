"""出征准备页面 UI 控制器端到端测试。

运行方式::

    python tests/manual/ui/battle_preparation/e2e.py [serial] [--auto] [--debug]

前置条件：
    游戏位于 **出征准备页面** (地图 → 普通关卡 → 选择关卡后进入)

测试内容：
    1. 验证初始状态（当前舰队、当前面板、自动补给）
    2. 依次切换舰队: 1 → 2 → 3 → 4 → 1
    3. 依次切换底部面板: QUICK_SUPPLY → QUICK_REPAIR → EQUIPMENT → STATS
    4. 拨动「自动补给」两次（开 → 关，或 关 → 开 → 关）
    5. 出征准备页面 → ◁ 地图/上级页面
"""

from __future__ import annotations

import argparse
import sys
from functools import partial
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
    from autowsgr.ui.battle.preparation import BattlePreparationPage, Panel

    bp_page = BattlePreparationPage(runner.ctx)

    runner.verify_current(
        '初始验证: 出征准备页面', '出征准备页面', BattlePreparationPage.is_current_page
    )
    if runner.aborted:
        return

    runner.read_state(
        '出征准备页面',
        readers={
            '当前舰队': BattlePreparationPage.get_selected_fleet,
            '当前面板': BattlePreparationPage.get_active_panel,
            '自动补给': BattlePreparationPage.is_auto_supply_enabled,
        },
    )

    # 舰队切换
    for fleet_id in [2, 3, 4, 1]:
        runner.execute_step(
            f'切换舰队 → 第{fleet_id}舰队',
            '出征准备页面',
            BattlePreparationPage.is_current_page,
            lambda fid=fleet_id: bp_page.select_fleet(fid),
        )
        if runner.aborted:
            return

    # 面板切换
    for panel in [Panel.QUICK_SUPPLY, Panel.QUICK_REPAIR, Panel.EQUIPMENT, Panel.STATS]:
        runner.execute_step(
            f'切换面板 → {panel.value}',
            '出征准备页面',
            BattlePreparationPage.is_current_page,
            lambda p=panel: bp_page.select_panel(p),
        )
        if runner.aborted:
            return

    # 自动补给拨动两次
    for i in range(1, 3):
        runner.execute_step(
            f'拨动自动补给 (第{i}次)',
            '出征准备页面',
            BattlePreparationPage.is_current_page,
            bp_page.toggle_auto_supply,
        )
        if runner.aborted:
            return

    runner.execute_step(
        '出征准备页面 → ◁ 返回',
        '未知页面',  # 返回目标页面因地图层级不同而变化，跳过严格验证
        lambda _: True,
        bp_page.go_back,
    )


def _navigate_to(ctx: GameContext, pause: float, *, chapter: int = 1, map_node: int = 1) -> None:
    """从任意已知页面导航到出征准备页面。

    流程: reset → 主页面 → 地图（出征面板） → 章节导航 → 点击地图节点 → 再次点击确认进入
    """
    import time

    from autowsgr.ui.main_page import MainPage
    from autowsgr.ui.map.data import MAP_NODE_POSITIONS, TOTAL_CHAPTERS, MapPanel
    from autowsgr.ui.map.page import MapPage

    if not reset_to_main_page(ctx, pause):
        return

    # 主页面 → 地图
    screen = ctx.ctrl.screenshot()
    if not MainPage.is_current_page(screen):
        return
    MainPage(ctx).navigate_to(MainPage.Target.SORTIE)
    time.sleep(pause)

    # 确认在地图并切换到出征面板
    screen = ctx.ctrl.screenshot()
    if not MapPage.is_current_page(screen):
        return
    if MapPage.get_active_panel(screen) != MapPanel.SORTIE:
        MapPage(ctx).switch_panel(MapPanel.SORTIE)
        time.sleep(pause)

    # 章节导航 (无 OCR)。先向前滑到第 1 章，再向后到目标章
    map_page = MapPage(ctx)
    for _ in range(TOTAL_CHAPTERS):
        map_page.click_chapter(-1)
        time.sleep(pause * 0.4)
    for _ in range(chapter - 1):
        map_page.click_chapter(1)
        time.sleep(pause * 0.4)
    time.sleep(pause * 0.5)

    # 点击地图节点（两次：第一次选中，第二次确认进入）
    pos = MAP_NODE_POSITIONS[map_node]
    ctx.ctrl.click(*pos)
    time.sleep(pause * 0.5)
    ctx.ctrl.click(*pos)
    time.sleep(pause)


def main() -> None:
    from autowsgr.ui.battle.preparation import BattlePreparationPage
    from autowsgr.ui.map.data import MAP_NODE_POSITIONS, TOTAL_CHAPTERS

    parser = argparse.ArgumentParser()
    parser.add_argument('--chapter', type=int, default=1, choices=range(1, TOTAL_CHAPTERS + 1))
    parser.add_argument('--map-node', type=int, default=1, choices=MAP_NODE_POSITIONS)
    args = parse_e2e_args(
        '出征准备页面 (BattlePreparationPage) e2e 测试',
        precondition='游戏位于出征准备页面 (地图 → 普通关卡 → 选择关卡)',
        default_log_dir='logs/e2e/battle_preparation',
        parser=parser,
    )
    run_page_test(
        args,
        controller_name='出征准备页面',
        checker=BattlePreparationPage.is_current_page,
        navigate=partial(_navigate_to, chapter=args.chapter, map_node=args.map_node),
        run_test=run_test,
    )


if __name__ == '__main__':
    main()
