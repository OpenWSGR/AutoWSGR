"""通过真实启动器和内置模型离线识别截图，只替换设备连接。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING
from unittest.mock import patch

from autowsgr.scheduler import launch
from autowsgr.vision import ROI, FastOCREngine, OCREngine

from tests.images import FIXTURES, read_rgb


if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_general_fastocr_reads_a_real_screen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config = tmp_path / 'offline.yaml'
    config.write_text(
        'emulator: {serial: offline, path: offline}\nocr: {engine: fastocr}\n',
        encoding='utf-8',
    )
    monkeypatch.setenv('AUTOWSGR_FASTOCR_USER_DIR', str(tmp_path))
    monkeypatch.delenv('AUTOWSGR_FASTOCR_MODEL_DIR', raising=False)
    monkeypatch.delenv('AUTOWSGR_FASTOCR_THRESHOLD', raising=False)
    monkeypatch.setattr(OCREngine, '_instances', {})
    with (
        patch('autowsgr.scheduler.launcher.setup_logger'),
        patch('autowsgr.scheduler.launcher.ScrcpyController') as controller,
    ):
        ctx = launch(config, ensure_game=False)
        controller.return_value.start_app.assert_not_called()
        assert ctx.ctrl is controller.return_value
        assert isinstance(ctx.ocr, FastOCREngine)
        assert ctx.ship_ocr is ctx.ocr

    screen = read_rgb(FIXTURES / 'intensify-navigation/cetus-intensify-home-empty.png')
    tab = ROI(80 / 560, 4 / 315, 125 / 560, 25 / 315).crop(screen)
    skill = ROI(224 / 560, 4 / 315, 270 / 560, 25 / 315).crop(screen)
    with ThreadPoolExecutor(2) as pool:
        full = pool.submit(ctx.ocr.recognize, tab)
        line = pool.submit(ctx.ocr.recognize_line, skill)
        assert full.result()[0].text == '强化'
        assert line.result()[0].text == '技能'
    batch = ctx.ocr.recognize_batch([skill, tab, skill], allowlist='强')
    assert [[result.text for result in slot] for slot in batch] == [[], ['强'], []]
    assert ctx.ocr.recognize_batch([]) == []
