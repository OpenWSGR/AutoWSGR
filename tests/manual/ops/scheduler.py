"""调度器端到端测试 — 活动战 + 定时远征。

用法::

    # 默认: H5 x30, 远征间隔 15min
    python tests/manual/ops/scheduler.py

    # 指定设备和次数
    python tests/manual/ops/scheduler.py 127.0.0.1:16384 --times 10

    # 使用自定义 YAML
    python tests/manual/ops/scheduler.py --plan H5A夜战 --times 50

前置要求: 游戏处于任意正常页面。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from loguru import logger

from autowsgr.combat import CombatPlan
from autowsgr.combat.fleet import resolve_fleet_selection
from autowsgr.infra.file_utils import resolve_plan_path
from autowsgr.ops.event_fight import EventFightRunner
from autowsgr.scheduler import FightTask, TaskScheduler
from autowsgr.types import ConditionFlag

from tests.manual._cli import configure_console
from tests.manual.ops._framework import launch_for_test, positive_count


# ── 默认值 ──
_DEFAULT_PLAN_YAML = 'H5ACD夜战'
_DEFAULT_TIMES = 30
_DEFAULT_EXPEDITION_INTERVAL = 900  # 15 分钟


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='调度器端到端测试 — 活动战 + 定时远征',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        'serial',
        nargs='?',
        default=None,
        metavar='SERIAL',
        help='ADB serial（留空则自动检测唯一设备）',
    )
    parser.add_argument(
        '--plan',
        default=_DEFAULT_PLAN_YAML,
        metavar='YAML',
        help='战斗计划 YAML（默认: H5ACD夜战.yaml）',
    )
    parser.add_argument(
        '--map-code',
        type=str.upper,
        choices=[f'{level}{i}' for level in 'EH' for i in range(1, 7)],
        metavar='CODE',
        help='覆盖计划中的活动地图代号',
    )
    parser.add_argument(
        '--times',
        type=positive_count,
        default=_DEFAULT_TIMES,
        metavar='N',
        help=f'战斗次数（默认: {_DEFAULT_TIMES}）',
    )
    parser.add_argument(
        '--expedition-interval',
        type=int,
        default=_DEFAULT_EXPEDITION_INTERVAL,
        metavar='SEC',
        help=f'远征检查间隔秒数（默认: {_DEFAULT_EXPEDITION_INTERVAL}）',
    )
    parser.add_argument(
        '--log-dir',
        default=None,
        metavar='DIR',
        help='日志输出目录（默认: logs/interactive/scheduler）',
    )
    return parser.parse_args()


def main() -> None:
    configure_console()
    args = _parse_args()

    log_dir = Path(args.log_dir) if args.log_dir else Path('logs/interactive/scheduler')

    serial = args.serial or None

    logger.info('=' * 60)
    logger.info('调度器 E2E 测试 — 活动战 + 远征')
    logger.info('  计划: {}', args.plan)
    logger.info('  次数: {}', args.times)
    logger.info('  远征: 每 {}s', args.expedition_interval)
    logger.info('=' * 60)

    # ── 加载计划 ──
    plan = CombatPlan.from_yaml(resolve_plan_path(args.plan, category='event'))
    logger.info('已加载计划: {} ({})', plan.name, args.plan)

    # Runner 直接读取计划中的章节和地图。仅在显式指定时覆盖 YAML。
    if args.map_code:
        plan.chapter = args.map_code[0]
        plan.map_id = int(args.map_code[1:])
    # ── 构建 Runner ──
    with launch_for_test(serial, log_dir=log_dir, with_ocr=True) as ctx:
        runner = EventFightRunner(
            ctx,
            plan,
            resolve_fleet_selection(plan, fleet_id=2),
        )

        # ── 构建调度器 ──
        scheduler = TaskScheduler(
            ctx,
            expedition_interval=float(args.expedition_interval),
        )
        scheduler.add(
            FightTask(
                runner=runner,
                times=args.times,
                name=f'{plan.name}-{plan.chapter}{plan.map_id}',
            )
        )

        # ── 运行 ──
        logger.info('开始调度...')
        try:
            tasks = scheduler.run()
        except Exception as exc:
            logger.exception('调度异常: {}', exc)
            sys.exit(1)

    # ── 结果 ──
    task = tasks[0]
    success = sum(1 for r in task.results if r.flag == ConditionFlag.OPERATION_SUCCESS)
    logger.info('=' * 60)
    logger.info('完成: {}/{} 成功', success, task.completed)
    logger.info('=' * 60)


if __name__ == '__main__':
    main()
