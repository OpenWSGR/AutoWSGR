"""连接模拟器并截图保存。

用法::

    python tools/screenshot.py                          # 自动检测模拟器, 保存 1 张
    python tools/screenshot.py -n 3 -i 0.5              # 连续 3 张, 间隔 0.5 秒
    python tools/screenshot.py -o screenshots/应对       # 指定输出目录
    python tools/screenshot.py --serial 127.0.0.1:16384  # 手动指定 ADB serial

截图走 scrcpy 视频流, 返回 RGB 数组; 落盘前转换为 BGR, 避免颜色颠倒。
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import cv2

from autowsgr.emulator import ScrcpyController
from autowsgr.infra import ConfigManager


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='连接模拟器并保存截图')
    parser.add_argument(
        '-c',
        '--config',
        default=None,
        help='用户配置文件路径, 默认自动检测当前目录的 usersettings.yaml',
    )
    parser.add_argument(
        '--serial',
        default=None,
        help='ADB serial (如 emulator-5554 / 127.0.0.1:16384), 覆盖配置中的值',
    )
    parser.add_argument(
        '-o',
        '--outdir',
        default='screenshots',
        help='截图保存目录 (默认 screenshots)',
    )
    parser.add_argument('-n', '--count', type=int, default=1, help='连续截图张数 (默认 1)')
    parser.add_argument(
        '-i',
        '--interval',
        type=float,
        default=0.5,
        help='多张截图之间的间隔秒数 (默认 0.5)',
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    config = ConfigManager.load(args.config)
    serial = args.serial or config.emulator.serial

    ctrl = ScrcpyController(serial=serial, config=config.emulator)
    info = ctrl.connect()
    width, height = info.resolution
    print(f'已连接: {info.serial}  {width}x{height}')

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    try:
        for index in range(args.count):
            if index:
                time.sleep(args.interval)
            frame = ctrl.screenshot()
            name = f'screenshot_{time.strftime("%Y%m%d-%H%M%S")}_{index:02d}.png'
            path = outdir / name
            bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
            # 使用 imencode + write_bytes 避免 OpenCV C 层 ANSI 路径导致中文目录写入失败
            encoded, buf = cv2.imencode('.png', bgr)
            if not encoded:
                raise RuntimeError(f'无法编码截图: {path}')
            path.write_bytes(buf.tobytes())
            h, w = frame.shape[:2]
            print(f'[{index + 1}/{args.count}] {path}  {w}x{h}')
    finally:
        ctrl.disconnect()

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
