"""活动战交互式端到端测试。

直接运行此脚本即可自动连接设备并执行活动战斗，适合快速手动验证。

用法::

    # 自动检测设备，默认打 H5 x 3 次
    python tests/manual/ops/event_fight.py

    # 指定设备 serial
    python tests/manual/ops/event_fight.py 127.0.0.1:16384

    # 指定 map_code 和次数
    python tests/manual/ops/event_fight.py "" H5 3

    # 全参数
    python tests/manual/ops/event_fight.py 127.0.0.1:16384 E2 2

可选参数::

    --entrance    仅用于支持双入口的旧活动计划
    --fleet       舰队编号 1-4（默认 1）
    --formation   阵型名称（默认 single_column）
    --no-night    不进行夜战
    --plan        使用 YAML 中的地图、舰队和节点设置（默认使用内置简易计划）
    --log-dir     日志目录（默认 logs/interactive/event_fight）

注意: 运行前请确保游戏处于任意正常页面（本脚本会自动导航到活动地图页面）。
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
from autowsgr.ops.event_fight import EventFightRunner
from autowsgr.types import FightCondition, Formation, RepairMode

from tests.manual._cli import configure_console
from tests.manual.ops._framework import launch_for_test, log_combat_results, positive_count


# ── 默认值 ──────────────────────────────────────────────────────────────────
_DEFAULT_MAP_CODE = 'H5'
_DEFAULT_TIMES = 3
_DEFAULT_FLEET_ID = 1
_DEFAULT_FORMATION = 'single_column'


def _build_default_plan(
    map_code: str,
    fleet_id: int = 1,
    formation: Formation = Formation.double_column,
    night: bool = True,
) -> CombatPlan:
    """构建内置的活动战简易计划。

    Parameters
    ----------
    map_code:
        活动地图代号，如 ``"H3"``。
    fleet_id:
        舰队编号。
    formation:
        默认阵型。
    night:
        是否进行夜战。
    """
    chapter = map_code[0]
    map_id = int(map_code[1:])

    default_node = NodeDecision(
        formation=formation,
        night=night,
        proceed=True,
        proceed_stop=RepairMode.moderate_damage,
        enemy_rules=RuleEngine.from_legacy_rules([]),
    )

    return CombatPlan(
        name=f'活动战-{map_code}-交互测试',
        mode=CombatMode.EVENT,
        event_name='20260930',
        chapter=chapter,
        map_id=map_id,
        fleet_id=fleet_id,
        repair_mode=RepairMode.moderate_damage,
        fight_condition=FightCondition(4),
        default_node=default_node,
    )


# ─────────────────────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='活动战交互式测试',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='map_code 格式: H1-H6 或 E1-E6 (H=困难, E=简单)',
    )
    parser.add_argument(
        'serial',
        nargs='?',
        default=None,
        metavar='SERIAL',
        help='ADB serial（留空则自动检测唯一设备）',
    )
    parser.add_argument(
        'map_code',
        nargs='?',
        type=str.upper,
        choices=[f'{level}{i}' for level in 'EH' for i in range(1, 7)],
        default=_DEFAULT_MAP_CODE,
        metavar='MAP_CODE',
        help=f'活动地图代号，默认: {_DEFAULT_MAP_CODE}',
    )
    parser.add_argument(
        'times',
        nargs='?',
        type=positive_count,
        default=_DEFAULT_TIMES,
        metavar='TIMES',
        help=f'战斗次数，默认: {_DEFAULT_TIMES}',
    )
    parser.add_argument(
        '--entrance',
        choices=['alpha', 'beta'],
        default=None,
        help='仅用于支持双入口的旧活动计划',
    )
    parser.add_argument(
        '--fleet',
        type=int,
        default=_DEFAULT_FLEET_ID,
        choices=[1, 2, 3, 4],
        help=f'舰队编号，默认: {_DEFAULT_FLEET_ID}',
    )
    parser.add_argument(
        '--formation',
        default=_DEFAULT_FORMATION,
        choices=[f.name for f in Formation],
        help=f'舰队阵型，默认: {_DEFAULT_FORMATION}',
    )
    parser.add_argument(
        '--no-night',
        action='store_true',
        help='不进行夜战（默认开启夜战）',
    )
    parser.add_argument(
        '--plan',
        default=None,
        metavar='YAML',
        help='使用 YAML 中的地图、舰队和节点设置（默认使用内置简易计划）',
    )
    parser.add_argument(
        '--log-dir',
        default=None,
        metavar='DIR',
        help='日志输出目录（默认: logs/interactive/event_fight）',
    )
    return parser.parse_args()


def main() -> None:
    configure_console()
    args = _parse_args()

    log_dir = Path(args.log_dir) if args.log_dir else Path('logs/interactive/event_fight')
    serial: str | None = args.serial or None
    times: int = args.times
    entrance = args.entrance
    if args.plan:
        plan_path = resolve_plan_path(args.plan, category='event')
        plan = CombatPlan.from_yaml(plan_path)
        logger.info('使用 YAML 计划: {}', plan_path)
    else:
        plan = _build_default_plan(
            map_code=args.map_code,
            fleet_id=args.fleet,
            formation=Formation[args.formation],
            night=not args.no_night,
        )
        logger.info('使用内置活动战计划: {}', plan.name)

    if plan.event_name == '20260930' and (entrance or plan.entrance):
        raise SystemExit('20260930 活动不支持 α/β 入口')
    logger.info('活动战 {}{}，舰队 {}，共 {} 次', plan.chapter, plan.map_id, plan.fleet_id, times)
    with launch_for_test(serial, log_dir=log_dir, with_ocr=True) as ctx:
        runner = EventFightRunner(
            ctx,
            plan,
            resolve_fleet_selection(plan),
            entrance=entrance,
        )
        results = runner.run_for_times(times)

    log_combat_results(results)


if __name__ == '__main__':
    main()
