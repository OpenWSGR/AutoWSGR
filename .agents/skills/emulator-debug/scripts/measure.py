"""只测指定实例的连接、截图读取和 Shell 耗时，输出不含设备地址的 JSON。"""

# ruff: noqa: INP001 -- 按路径运行的 Skill 脚本，目录不作为 Python 包导入。
from __future__ import annotations

import argparse
import json
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


# tools 属于源码仓库，不在安装的 autowsgr 包内。
_ROOT = str(Path(__file__).resolve().parents[4])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def main() -> None:
    from autowsgr.emulator import ScrcpyController

    from tools.benchmark_emulator import bench_connect, bench_screenshot, bench_shell_rtt

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True, help='已核实的 ADB 序列号或地址')
    parser.add_argument('--samples', type=int, default=20, help='每项正式采样次数')
    args = parser.parse_args()
    if not args.serial.strip() or args.samples < 1:
        parser.error('需要非空序列号和正整数采样次数')

    # 使用独立的允许列表。旧 CLI 默认会点击和滑动，连预热也会操作设备。
    ctrl = ScrcpyController(serial=args.serial.strip())
    try:
        with redirect_stdout(StringIO()):
            connection = bench_connect(ctrl)
            screenshot = bench_screenshot(ctrl, n=args.samples)['screenshot']
            shell = bench_shell_rtt(ctrl, n=args.samples)['shell_rtt']
        # 读取缓存可能重复拿到同一帧，不能从调用频率推断画面帧率。
        screenshot.pop('fps')
        shell.pop('fps')
        result = {
            'connect_ms': connection['connect_ms'],
            'resolution': connection['resolution'],
            'screenshot': screenshot,
            'shell_rtt': shell,
        }
    finally:
        ctrl.disconnect()
    sys.stdout.write(json.dumps(result, allow_nan=False) + '\n')


if __name__ == '__main__':
    main()
