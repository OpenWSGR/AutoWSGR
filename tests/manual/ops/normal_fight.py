"""常规战 7-4 6SS 交互式端到端测试。

直接运行此脚本即可自动连接设备并执行 7-4 地图 6 潜艇战斗，适合快速手动验证。

用法::

    # 自动检测设备，默认 5 次
    python tests/manual/ops/normal_fight.py

    # 指定设备 serial 和次数
    python tests/manual/ops/normal_fight.py 127.0.0.1:16384 3

    # 使用自定义 YAML 计划
    python tests/manual/ops/normal_fight.py --plan 7-4周常

可选参数::

    --plan        自定义 YAML 计划文件 (默认使用内置 7-4 6SS 计划)
    --log-dir     日志目录 (默认 logs/interactive/normal_fight)

注意: 运行前请确保游戏处于任意正常页面 (本脚本会自动导航到出征地图页面)。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from loguru import logger

from autowsgr.combat import CombatMode, CombatPlan, NodeDecision, RuleEngine
from autowsgr.combat.fleet import resolve_fleet_selection
from autowsgr.infra.file_utils import resolve_plan_path
from autowsgr.ops import NormalFightRunner
from autowsgr.types import FightCondition, Formation, RepairMode

from tests.manual._cli import configure_console
from tests.manual.ops._framework import launch_for_test, log_combat_results, positive_count


# ── 默认值 ──
_DEFAULT_TIMES = 5


def _build_7_4_6ss_plan() -> CombatPlan:
    """构建内置的 7-4 6SS 战斗计划。

    6 潜艇编队打 7-4 周常，选择节点 B/E/D/L/M/K。
    """
    # 默认节点: 梯形阵، 不夜战, 前进, 中破停
    default_rules = RuleEngine.from_legacy_rules(
        [
            ['DD + CL <= 1', '4'],
            ['CVL == 1 and CV == 0', '4'],
        ]
    )
    default_node = NodeDecision(
        formation=Formation.double_column,
        night=False,
        proceed=True,
        proceed_stop=[RepairMode.severe_damage] * 6,
        enemy_rules=default_rules,
    )

    b_rules = RuleEngine.from_legacy_rules(
        [
            ['CL >= 3', 'retreat'],
        ]
    )
    node_b = NodeDecision(
        formation=Formation.single_column,
        night=False,
        proceed=True,
        proceed_stop=[RepairMode.severe_damage] * 6,
        enemy_rules=b_rules,
    )

    # M 节点: 单纵阵, 夜战
    m_rules = RuleEngine.from_legacy_rules(
        [
            ['DD + CL <= 1', '4'],
            ['CVL == 1 and CV == 0', '4'],
        ]
    )
    node_m = NodeDecision(
        formation=Formation.single_column,
        night=True,
        proceed=True,
        proceed_stop=[RepairMode.severe_damage] * 6,
        enemy_rules=m_rules,
    )

    return CombatPlan(
        name='7-4-6SS-交互测试',
        mode=CombatMode.NORMAL,
        chapter=7,
        map_id=4,
        fleet_id=2,
        repair_mode=RepairMode.moderate_damage,
        fight_condition=FightCondition(4),
        selected_nodes=['B', 'E', 'D', 'L', 'M', 'K'],
        default_node=default_node,
        nodes={
            'B': node_b,
            'M': node_m,
        },
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='7-4 6SS 常规战交互式测试',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        'serial',
        nargs='?',
        default=None,
        metavar='SERIAL',
        help='ADB serial (留空则自动检测唯一设备)',
    )
    parser.add_argument(
        'times',
        nargs='?',
        type=positive_count,
        default=_DEFAULT_TIMES,
        metavar='TIMES',
        help=f'战斗次数, 默认: {_DEFAULT_TIMES}',
    )
    parser.add_argument(
        '--plan',
        default=None,
        metavar='YAML',
        help='自定义 YAML 计划文件 (默认使用内置 7-4 6SS)',
    )
    parser.add_argument(
        '--log-dir',
        default=None,
        metavar='DIR',
        help='日志输出目录 (默认: logs/interactive/normal_fight)',
    )
    return parser.parse_args()


def main() -> None:
    configure_console()
    args = _parse_args()

    log_dir = Path(args.log_dir) if args.log_dir else Path('logs/interactive/normal_fight')
    serial: str | None = args.serial or None
    times: int = args.times
    plan = (
        CombatPlan.from_yaml(resolve_plan_path(args.plan)) if args.plan else _build_7_4_6ss_plan()
    )

    logger.info('=' * 50)
    logger.info('常规战交互式测试')
    logger.info('  地图: {}-{}', plan.chapter, plan.map_id)
    logger.info('  节点: {}', plan.selected_nodes)
    logger.info('  次数: {}', times)
    logger.info('  日志: {}', log_dir)
    logger.info('=' * 50)

    # ── 初始化引擎 ──
    with launch_for_test(serial, log_dir=log_dir, with_ocr=True) as ctx:
        runner = NormalFightRunner(ctx, plan, resolve_fleet_selection(plan))
        results = runner.run_for_times(times)

    log_combat_results(results)


if __name__ == '__main__':
    main()
