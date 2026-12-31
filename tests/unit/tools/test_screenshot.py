"""截图保存工具的中文路径与颜色回归测试。"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import Mock

import cv2
import numpy as np

from tools import screenshot as screenshot_tool


if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_main_saves_rgb_as_bgr_png_in_chinese_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """输出目录含中文时仍能落盘，且保存为 BGR 排列的 PNG。"""
    frame = np.full((4, 6, 3), (255, 0, 0), dtype=np.uint8)  # RGB 红色
    ctrl = Mock()
    ctrl.connect.return_value = SimpleNamespace(serial='emulator-5554', resolution=(1280, 720))
    ctrl.screenshot.return_value = frame
    monkeypatch.setattr(
        screenshot_tool,
        'ConfigManager',
        SimpleNamespace(
            load=lambda _path: SimpleNamespace(emulator=SimpleNamespace(serial='emulator-5554'))
        ),
    )
    monkeypatch.setattr(screenshot_tool, 'ScrcpyController', lambda **_kwargs: ctrl)

    outdir = tmp_path / '截图目录'
    monkeypatch.setattr(sys, 'argv', ['screenshot.py', '-o', str(outdir), '-n', '2', '-i', '0'])

    assert screenshot_tool.main() == 0
    files = sorted(outdir.glob('*.png'))
    assert len(files) == 2
    for file in files:
        bgr = cv2.imdecode(np.frombuffer(file.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
        assert bgr is not None
        assert bgr.shape == (4, 6, 3)
        assert tuple(bgr[0, 0]) == (0, 0, 255)  # BGR 蓝色 → 原 RGB 红色
    ctrl.disconnect.assert_called_once_with()
    assert '2/2' in capsys.readouterr().out
