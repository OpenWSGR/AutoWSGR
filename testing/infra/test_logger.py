"""截图存储目录的空值处理。"""

from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

import autowsgr.infra.logger as log_module


def test_save_image_without_configured_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(log_module, '_image_dir', None)
    image = np.zeros((2, 2, 3), dtype=np.uint8)

    assert log_module.save_image(image) is None
    assert not any(tmp_path.iterdir())

    path = log_module.save_image(image, img_dir=tmp_path / 'explicit')
    assert path is not None
    assert path.parent == tmp_path / 'explicit'
    assert path.is_file()


def test_disabling_screenshots_clears_previous_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(log_module, 'logger', Mock())
    monkeypatch.setattr(log_module, '_channel_levels', {})
    monkeypatch.setattr(log_module, '_image_dir', None)
    image = np.zeros((2, 2, 3), dtype=np.uint8)

    log_module.setup_logger(tmp_path / 'old', save_images=True)
    path = log_module.save_image(image, 'enabled')
    assert path is not None
    assert path.is_file()

    log_module.setup_logger(tmp_path / 'new', save_images=False)
    assert log_module.save_image(image, 'disabled') is None
    assert list(tmp_path.rglob('*.png')) == [path]
