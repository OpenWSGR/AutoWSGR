"""战役交互式端到端测试。

直接运行此脚本即可自动连接设备并执行战役，适合快速手动验证。

用法::

    # 自动检测设备，困难驱逐 x1
    python tests/manual/ops/campaign.py

    # 指定设备 serial
    python tests/manual/ops/campaign.py 127.0.0.1:16384

    # 指定战役名和次数（serial 留空用自动检测）
    python tests/manual/ops/campaign.py "" 困难航母 3

    # 全参数
    python tests/manual/ops/campaign.py 127.0.0.1:16384 简单驱逐 2

可选参数::

    --formation   阵型名称（默认 double_column）
    --no-night    不进行夜战
    --log-dir     日志目录（默认 logs/interactive/campaign）

注意: 运行前请确保游戏处于任意正常页面（本脚本会自动导航到战役页面）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from loguru import logger

from autowsgr.ops.campaign import CAMPAIGN_NAME_MAP, CampaignRunner
from autowsgr.types import Formation, RepairMode

from tests.manual._cli import configure_console
from tests.manual.ops._framework import launch_for_test, log_combat_results, positive_count


# ── 默认值 ──────────────────────────────────────────────────────────────────
_DEFAULT_CAMPAIGN = '困难驱逐'
_DEFAULT_TIMES = 1
_DEFAULT_FORMATION = 'double_column'


# ─────────────────────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='战役交互式测试',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=('可选战役名称:\n  ' + '\n  '.join(sorted(CAMPAIGN_NAME_MAP))),
    )
    parser.add_argument(
        'serial',
        nargs='?',
        default=None,
        metavar='SERIAL',
        help='ADB serial（留空则自动检测唯一设备）',
    )
    parser.add_argument(
        'campaign',
        nargs='?',
        default=_DEFAULT_CAMPAIGN,
        metavar='CAMPAIGN',
        help=f'战役名称，默认: {_DEFAULT_CAMPAIGN}',
    )
    parser.add_argument(
        'times',
        nargs='?',
        type=positive_count,
        default=_DEFAULT_TIMES,
        metavar='TIMES',
        help=f'战役次数，默认: {_DEFAULT_TIMES}',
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
        '--log-dir',
        default=None,
        metavar='DIR',
        help='日志输出目录（默认: logs/interactive/campaign）',
    )
    return parser.parse_args()


def main() -> None:
    configure_console()
    args = _parse_args()

    log_dir = Path(args.log_dir) if args.log_dir else Path('logs/interactive/campaign')
    serial: str | None = args.serial or None
    campaign_name: str = args.campaign
    times: int = args.times
    formation = Formation[args.formation]
    night = not args.no_night

    logger.info('=' * 50)
    logger.info('战役交互式测试')
    logger.info('  战役: {}', campaign_name)
    logger.info('  次数: {}', times)
    logger.info('  阵型: {}', formation.name)
    logger.info('  夜战: {}', night)
    logger.info('  日志: {}', log_dir)
    logger.info('=' * 50)

    # ── 初始化战役执行器 ──────────────────────────────────────────────────────
    with launch_for_test(serial, log_dir=log_dir, with_ocr=True) as ctx:
        runner = CampaignRunner(
            ctx=ctx,
            campaign_name=campaign_name,
            times=times,
            formation=formation,
            night=night,
            repair_mode=RepairMode.moderate_damage,
        )
        results = runner.run()

    log_combat_results(results)


if __name__ == '__main__':
    main()
