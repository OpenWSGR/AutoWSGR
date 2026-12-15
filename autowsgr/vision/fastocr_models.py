"""在载入 FastOCR 前检查模型，避免延迟到首次识别时才发现损坏的 ONNX 文件。"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path


_BUNDLED_SHA256 = {
    'det.onnx': '66c0f34caaf432553710fd9973a7134d8cf924db7109310c3d2562dcc39b209d',
    'rec.onnx': '7dcf6298d77d2a6eb44c1ebeed990826ca895a9c68d955a3eace00763d052949',
    'keys.txt': 'b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d',
}


def validate_models(model_dir: Path, *, bundled: bool) -> None:
    """内置模型按摘要校验。仅遇到内容不同的自定义模型时，才在子进程中试跑。"""
    missing = [name for name in _BUNDLED_SHA256 if not (model_dir / name).is_file()]
    if missing:
        raise RuntimeError(f'FastOCR 模型目录缺少文件: {", ".join(missing)}')
    for name, expected in _BUNDLED_SHA256.items():
        with (model_dir / name).open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() == expected:
                continue
        if bundled:
            raise RuntimeError(f'FastOCR 内置模型校验失败: {name}')

        _check_custom_models(model_dir)
        return


def _check_custom_models(model_dir: Path) -> None:
    # MaaFramework 可能在首次推理时直接终止进程，Python 的 try/except 无法拦截。
    if getattr(sys, 'frozen', False) or not sys.executable:
        raise RuntimeError('当前环境无法单独验证 FastOCR 自定义模型')
    result = subprocess.run(  # noqa: S603 — 固定解释器和模块，目录作为单独参数传递
        [sys.executable, '-m', 'autowsgr.vision.fastocr_models', str(model_dir)],
        capture_output=True,
        check=False,
        timeout=60,
    )
    if result.returncode:
        raise RuntimeError(f'FastOCR 自定义模型试运行失败，退出码 {result.returncode}')


def _probe(model_dir: Path) -> None:
    """在子进程内分别触发检测和单行识别。"""
    import cv2
    import numpy as np

    from autowsgr.vision.ocr import FastOCREngine

    engine = FastOCREngine(_probe_dir=model_dir)
    sample = np.zeros((48, 128, 3), dtype=np.uint8)
    cv2.putText(sample, '110', (12, 36), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
    engine.recognize(sample)
    engine.recognize_line(sample)


if __name__ == '__main__':
    _probe(Path(sys.argv[1]))
