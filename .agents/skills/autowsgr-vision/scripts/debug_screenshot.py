"""从已有图片或指定模拟器提取像素、识别页面、裁剪并测试 OCR。

离线分析使用 ``--image``。省略该参数会连接设备并保存整屏截图。
参数见 ``--help``，操作见
``.agents/skills/autowsgr-vision/references/screenshots.md``。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np


if TYPE_CHECKING:
    from autowsgr.scheduler import Launcher
    from autowsgr.vision import OCREngine


DEFAULT_OUTPUT_DIR = Path('logs/debug_screenshot')


def read_rgb(path: Path) -> np.ndarray:
    """让 Python 处理中文路径，供截图诊断和 OCR 基准共用。"""
    data = path.read_bytes()
    bgr = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR) if data else None
    if bgr is None:
        raise ValueError(f'无法加载图片 {path}')
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def _save(img: np.ndarray, name: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / name
    bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    # 支持 Windows 上带中文的目录。
    path.write_bytes(cv2.imencode('.png', bgr)[1].tobytes())
    print(f'  保存: {path}')
    return path


def _crop(screen: np.ndarray, x1: float, y1: float, x2: float, y2: float) -> np.ndarray:
    h, w = screen.shape[:2]
    return screen[int(y1 * h) : int(y2 * h), int(x1 * w) : int(x2 * w)].copy()


def _draw_roi(
    screen: np.ndarray,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: tuple[int, int, int] = (255, 0, 0),
    label: str = '',
) -> np.ndarray:
    vis = screen.copy()
    h, w = vis.shape[:2]
    cv2.rectangle(vis, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)), color, 2)
    if label:
        cv2.putText(
            vis, label, (int(x1 * w), int(y1 * h) - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1
        )
    return vis


def _print_pixel_info(screen: np.ndarray, rx: float, ry: float) -> None:
    h, w = screen.shape[:2]
    px, py = int(rx * w), int(ry * h)
    if 0 <= px < w and 0 <= py < h:
        r, g, b = screen[py, px]
        print(f'  像素 ({rx:.4f}, {ry:.4f}) → ({px}, {py}) → RGB({r}, {g}, {b})')


def capture_screenshot(launcher: Launcher) -> np.ndarray:
    """只连接和截图，不启动游戏或 OCR。"""
    print('连接模拟器...')
    ctrl = launcher.connect()
    try:
        return ctrl.screenshot()
    finally:
        ctrl.disconnect()


def _registered_page(value: str) -> str:
    from autowsgr.types import PageName
    from autowsgr.ui import get_registered_pages

    registered = get_registered_pages()
    if value in registered:
        return value
    aliases: dict[str, str] = {p.name.lower(): p.value for p in PageName if p.value in registered}
    if value.lower() not in aliases:
        msg = f'页面未注册，可用名称有 {", ".join(aliases)}'
        raise argparse.ArgumentTypeError(msg)
    return aliases[value.lower()]


def check_page_signatures(screen: np.ndarray, page_name: str | None = None) -> None:
    """使用与导航相同的识别器。有目标时仅评估该页面。"""
    from autowsgr.ui import get_current_page

    matched = get_current_page(screen, candidates={page_name} if page_name else None)
    if page_name:
        print(f'页面检测 {page_name} → {"匹配" if matched else "不匹配"}')
    else:
        print(f'当前页面 → {matched or "未识别"}')


def run_ocr_on_roi(
    screen: np.ndarray,
    roi: tuple[float, float, float, float],
    ocr: OCREngine,
    allowlist: str = '',
    out_dir: Path = DEFAULT_OUTPUT_DIR,
) -> None:
    """对指定 ROI 区域执行 OCR 测试。"""
    x1, y1, x2, y2 = roi
    cropped = _crop(screen, x1, y1, x2, y2)
    print(f'\nROI: ({x1:.3f}, {y1:.3f}, {x2:.3f}, {y2:.3f})')
    print(f'裁切尺寸: {cropped.shape[1]}x{cropped.shape[0]}')

    _save(cropped, 'roi_crop.png', out_dir)
    enlarged = cv2.resize(cropped, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
    _save(enlarged, 'roi_crop_4x.png', out_dir)
    vis = _draw_roi(screen, x1, y1, x2, y2, label='ROI')
    _save(vis, 'annotated.png', out_dir)

    print('\n=== OCR: 无白名单 ===')
    results = ocr.recognize(cropped)
    for r in results:
        print(f"  '{r.text}' (conf={r.confidence:.3f})")
    if not results:
        print('  [无结果]')

    if allowlist:
        print(f'\n=== OCR: allowlist={allowlist!r} ===')
        results = ocr.recognize(cropped, allowlist=allowlist)
        for r in results:
            print(f"  '{r.text}' (conf={r.confidence:.3f})")
        if not results:
            print('  [无结果]')

    print('\n=== OCR: 放大 4x 无白名单 ===')
    results = ocr.recognize(enlarged)
    for r in results:
        print(f"  '{r.text}' (conf={r.confidence:.3f})")
    if not results:
        print('  [无结果]')


def main() -> None:
    parser = argparse.ArgumentParser(
        description='通用游戏截图 + OCR 调试工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('-c', '--config', help='配置文件路径（连接设备时默认 usersettings.yaml）')
    parser.add_argument('-i', '--image', help='从本地图片加载 (跳过连接)')
    parser.add_argument('-o', '--output', default=str(DEFAULT_OUTPUT_DIR), help='输出目录')
    parser.add_argument('--roi', help='OCR 区域 (x1,y1,x2,y2 相对坐标)')
    parser.add_argument('--allowlist', default='', help='OCR 字符白名单')
    parser.add_argument(
        '--check-page', type=_registered_page, help='检查已注册页面，如 event_map 或 强化页面'
    )
    parser.add_argument('--pixel', action='append', help='查询像素点 (rx,ry)')
    args = parser.parse_args()

    if args.config is not None and not Path(args.config).is_file():
        parser.error('指定的配置文件不存在')
    launcher = None
    if args.image is None or args.config:
        from autowsgr.scheduler import Launcher

        launcher = Launcher(args.config or 'usersettings.yaml')
        launcher.load_config()
    out_dir = Path(args.output)

    if args.image is not None:
        if not Path(args.image).is_file():
            parser.error('指定的图片不存在')
        try:
            screen = read_rgb(Path(args.image))
        except ValueError as exc:
            parser.error(str(exc))
        print(f'从图片加载: {args.image}')
    else:
        assert launcher is not None
        screen = capture_screenshot(launcher)

    print(f'截图尺寸: {screen.shape[1]}x{screen.shape[0]}')
    _save(screen, 'screenshot.png', out_dir)

    # 像素查询
    if args.pixel:
        print('\n=== 像素查询 ===')
        for p in args.pixel:
            rx, ry = map(float, p.split(','))
            _print_pixel_info(screen, rx, ry)

    # 页面签名检测
    if args.check_page is not None:
        check_page_signatures(screen, args.check_page)

    # ROI OCR
    if args.roi:
        from autowsgr.vision import OCREngine

        parts = [float(x) for x in args.roi.split(',')]
        if len(parts) != 4:
            print('错误: --roi 需要 4 个逗号分隔的浮点数')
            sys.exit(1)
        run_ocr_on_roi(
            screen,
            (parts[0], parts[1], parts[2], parts[3]),
            ocr=launcher.create_ocr() if launcher is not None else OCREngine.create(),
            allowlist=args.allowlist,
            out_dir=out_dir,
        )

    if not args.roi and args.check_page is None and not args.pixel:
        print('\n提示: 使用 --roi / --check-page / --pixel 执行进一步分析')
        print(f'截图已保存到: {out_dir.resolve()}')
        check_page_signatures(screen)


if __name__ == '__main__':
    main()
