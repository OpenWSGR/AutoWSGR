"""手动脚本共用的终端与参数处理。"""

import argparse
import math
import sys
from contextlib import suppress


def configure_console() -> None:
    """在 Windows 终端和重定向日志中保留中文，导入模块时不修改全局流。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if callable(reconfigure):
            with suppress(OSError, ValueError):
                reconfigure(encoding='utf-8', errors='replace')


def pause_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError('等待时间必须是非负有限数字')
    return seconds
