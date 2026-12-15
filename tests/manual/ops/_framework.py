"""手动操作测试共用的启动、确认与设备清理。"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from autowsgr.scheduler.launcher import Launcher
from autowsgr.types import ConditionFlag

from tests.manual._cli import configure_console
from tests.manual._device import connect_device


if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from autowsgr.combat import CombatResult
    from autowsgr.context import GameContext


@contextmanager
def launch_for_test(
    serial: str | None,
    log_dir: Path,
    *,
    with_ocr: bool = False,
) -> Generator[GameContext]:
    """按用户配置连接并进入主页面，退出测试时断开连接。"""
    with connect_device(serial, log_dir) as ctx:
        launcher = Launcher()
        launcher.set_config(ctx.config)
        if with_ocr:
            ctx.ocr = launcher.create_ocr()
            ctx.ship_ocr = launcher.create_ship_ocr()
        launcher.ensure_ready(ctx)
        yield ctx


def operation_parser(description: str) -> argparse.ArgumentParser:
    configure_console()
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('serial', nargs='?', help='ADB 设备序列号')
    return parser


def run_operation(
    name: str,
    description: str,
    operation: Callable[[GameContext], object],
    serial: str | None,
) -> None:
    """执行需要先由用户确认的一次性操作。"""
    print(f'{description}（设备 {serial or "自动检测"}）')
    input('按 Enter 开始运行...')
    with launch_for_test(serial, Path('logs/e2e') / name) as ctx:
        result = operation(ctx)
        logger.info('{} 完成，返回值 {}', description, result)


def positive_count(value: str) -> int:
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError('执行次数必须大于零')
    return count


def log_combat_results(results: Sequence[CombatResult]) -> None:
    for index, result in enumerate(results, 1):
        logger.info(
            '[{}] 状态={} 节点数={} 舰船血量={}',
            index,
            result.flag.value,
            result.node_count,
            result.ship_stats,
        )
    successes = sum(result.flag == ConditionFlag.OPERATION_SUCCESS for result in results)
    logger.info('成功完成 {}/{} 场', successes, len(results))
