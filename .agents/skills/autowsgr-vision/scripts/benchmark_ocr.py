"""用仓库中的三张截图离线测量单行和完整检测。无需设备，不下载模型。"""

from __future__ import annotations

import argparse
from pathlib import Path
from time import perf_counter

import numpy as np

from autowsgr.vision import ROI, OCREngine
from debug_screenshot import read_rgb


_IMAGES = Path(__file__).resolve().parents[4] / 'tests/fixtures/intensify-navigation'
# 标注使用 560x315 预览坐标。前两张为完整强化页和素材页，第三张为子菜单。
_LINES = [
    (0, '强化', 80, 4, 125, 25),
    (0, '改造', 153, 4, 195, 25),
    (0, '技能', 224, 4, 270, 25),
    (0, '清空列表', 455, 214, 521, 235),
    (0, '强化', 466, 248, 511, 270),
    (0, '火力', 450, 50, 476, 68),
    (0, '鱼雷', 450, 88, 476, 105),
    (0, '装甲', 450, 126, 476, 143),
    (0, '对空', 450, 163, 476, 181),
    (0, '添加舰船', 40, 174, 80, 188),
    (1, '确定', 490, 274, 531, 295),
    (1, '排列顺序', 485, 151, 534, 169),
    (1, '类型', 493, 194, 525, 210),
    (1, '全部', 494, 210, 527, 224),
    (1, '详情', 485, 123, 515, 142),
    (1, '关', 516, 123, 538, 142),
    (2, '改造', 210, 149, 247, 166),
    (2, '工程局', 204, 181, 249, 199),
]


def _samples() -> list[tuple[str, np.ndarray]]:
    screens = [
        read_rgb(_IMAGES / f'cetus-{name}.png')
        for name in ('intensify-home-empty', 'material-selector', 'intensify-submenu')
    ]
    return [
        (label, ROI(x / 560, y / 315, r / 560, b / 315).crop(screens[i]))
        for i, label, x, y, r, b in _LINES
    ]


def _benchmark(engine: OCREngine, rounds: int) -> None:
    samples = _samples()
    for recognize in (engine.recognize_line, engine.recognize):
        recognize(samples[0][1])  # 预热，忽略模型首次推理开销
        times = []
        errors = []
        for _ in range(rounds):
            for label, crop in samples:
                start = perf_counter()
                text = ''.join(result.text for result in recognize(crop)).strip()
                times.append((perf_counter() - start) * 1000)
                if text != label:
                    errors.append((label, text))
        p50, p95 = np.percentile(times, (50, 95))
        print(
            type(engine).__name__,
            recognize.__name__,
            f'{len(times) - len(errors)}/{len(times)}',
            f'P50 / P95 = {p50:.2f} / {p95:.2f} ms',
            '误读',
            sorted(set(errors)),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=3, help='每种模式的重复轮数')
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error('--rounds 须为正整数')
    _benchmark(OCREngine.create(), args.rounds)


if __name__ == '__main__':
    main()
