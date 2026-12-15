"""游戏重启交互式端到端测试。

直接运行此脚本即可自动连接设备并测试游戏重启流程，适合快速手动验证重启功能。

用法::

    # 自动检测设备
    python tests/manual/ops/startup.py

    # 指定设备 serial
    python tests/manual/ops/startup.py 127.0.0.1:16384

可选参数::

    --log-dir     日志目录 (默认 logs/interactive/restart_game)
    --package     覆盖用户配置中的游戏包名

注意: 运行此脚本将会强制关闭并重启游戏，该过程大约需要 30-60 秒。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from loguru import logger

from autowsgr.ops.startup import restart_game

from tests.manual._cli import configure_console
from tests.manual._device import connect_device


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='游戏重启交互式端到端测试',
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
        '--log-dir',
        default=None,
        metavar='DIR',
        help='日志输出目录 (默认: logs/interactive/restart_game)',
    )
    parser.add_argument(
        '--package',
        default=None,
        metavar='PKG',
        help='覆盖用户配置中的游戏包名（无配置时为官服）',
    )
    return parser.parse_args()


def main() -> None:
    configure_console()
    args = _parse_args()

    log_dir = Path(args.log_dir) if args.log_dir else Path('logs/interactive/restart_game')
    with connect_device(args.serial, log_dir) as ctx:
        package = args.package or ctx.config.account.package_name
        logger.info('开始重启游戏 {}', package)
        restart_game(ctx.ctrl, package=package)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            try:
                screen = ctx.ctrl.screenshot()
                if screen is not None and screen.size > 0:
                    logger.info('重启后已获得有效截图')
                    return
            except Exception as exc:
                logger.debug('等待重启后恢复截图 {}', exc)
            time.sleep(2)
        raise SystemExit('重启后 90 秒仍未获取到有效截图')


if __name__ == '__main__':
    main()
