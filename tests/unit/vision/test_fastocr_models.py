"""FastOCR 在进入原生库前检查模型，异常交给启动器回退。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from autowsgr.infra import OCRConfig
from autowsgr.scheduler.launcher import Launcher
from autowsgr.vision import fastocr_models
from autowsgr.vision.ocr import FastOCREngine, OCREngine


if TYPE_CHECKING:
    from pathlib import Path


def test_bundled_models_match_without_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FastOCREngine._MODEL_DIR_ENV, raising=False)
    with patch.object(subprocess, 'run') as run:
        assert FastOCREngine._checked_model_dir() == FastOCREngine._BUNDLED_MODEL_DIR
    run.assert_not_called()


@pytest.mark.parametrize('name', ['det.onnx', 'rec.onnx', 'keys.txt'])
def test_damaged_bundled_model_falls_back_before_native_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    directory = shutil.copytree(FastOCREngine._BUNDLED_MODEL_DIR, tmp_path / 'models')
    with (directory / name).open('r+b') as f:
        first = f.read(1)
        f.seek(0)
        f.write(bytes([first[0] ^ 1]))
    monkeypatch.setattr(FastOCREngine, '_BUNDLED_MODEL_DIR', directory)
    monkeypatch.delenv(FastOCREngine._MODEL_DIR_ENV, raising=False)
    monkeypatch.setattr(OCREngine, '_instances', {})
    launcher = Launcher()
    launcher.set_config(MagicMock(ocr=OCRConfig()))
    launcher._ctrl = MagicMock()
    launcher._ocr = MagicMock()

    with patch.object(subprocess, 'run') as run, patch('autowsgr.scheduler.launcher._log') as log:
        ctx = launcher.build_context()

    run.assert_not_called()
    assert ctx.ship_ocr is None
    assert ctx.ocr is launcher._ocr
    assert not OCREngine._instances
    log.warning.assert_called_once()
    assert name in str(log.warning.call_args)


def test_missing_file_is_reported_before_probe(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match=r'缺少文件: det\.onnx, rec\.onnx, keys\.txt'):
        fastocr_models.validate_models(tmp_path, bundled=False)


def test_custom_models_are_probed_once_in_separate_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / '自定义 模型'
    directory.mkdir()
    for name in ('det.onnx', 'rec.onnx', 'keys.txt'):
        (directory / name).write_bytes(b'custom')
    monkeypatch.setenv(FastOCREngine._MODEL_DIR_ENV, str(directory))
    with patch.object(subprocess, 'run') as run:
        run.return_value.returncode = 0
        assert FastOCREngine._checked_model_dir() == directory.resolve()
    run.assert_called_once()
    assert run.call_args.args[0] == [
        sys.executable,
        '-m',
        'autowsgr.vision.fastocr_models',
        str(directory.resolve()),
    ]
    assert run.call_args.kwargs['timeout'] > 0

    with patch.object(subprocess, 'run') as run:
        run.return_value.returncode = -6
        with pytest.raises(RuntimeError, match=r'试运行失败.*-6'):
            FastOCREngine._checked_model_dir()


def test_frozen_program_does_not_launch_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    with patch.object(subprocess, 'run') as run, pytest.raises(RuntimeError, match='无法单独验证'):
        fastocr_models._check_custom_models(tmp_path)
    run.assert_not_called()


def test_probe_exercises_detection_and_line_recognition(tmp_path: Path) -> None:
    with patch('autowsgr.vision.ocr.FastOCREngine') as engine:
        fastocr_models._probe(tmp_path)
    engine.assert_called_once_with(_probe_dir=tmp_path)
    engine.return_value.recognize.assert_called_once()
    engine.return_value.recognize_line.assert_called_once()


def test_fastocr_shares_one_cpu_model_across_callers(monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setattr(OCREngine, '_instances', {})
    with patch('autowsgr.vision.ocr.FastOCREngine') as engine, ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(lambda gpu: OCREngine.create('fastocr', gpu=gpu), [True, False] * 4)
        )
    engine.assert_called_once_with()
    assert all(item is results[0] for item in results)
