"""测试 autowsgr.infra.logger。"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

import autowsgr.infra.logger as log_module
from autowsgr.infra.logger import (
    _make_channel_filter,
    _resolve_channel_level,
    caller_info,
    get_logger,
    save_image,
    setup_logger,
)

from tests.images import read_rgb


def test_get_logger_returns_bound_logger() -> None:
    """get_logger 应返回绑定了 ch 的 logger。"""
    with patch.object(log_module, 'logger') as logger:
        assert get_logger('test.channel') is logger.bind.return_value
    logger.bind.assert_called_once_with(ch='test.channel')


def _helper_for_caller_info() -> str:
    """辅助函数，用于验证 caller_info 能正确追踪调用者。"""
    return caller_info()


def test_caller_info_returns_string() -> None:
    """caller_info 应返回包含文件名与函数名的字符串。"""
    info = _helper_for_caller_info()
    assert isinstance(info, str)
    assert 'test_logger.py' in info
    assert 'test_caller_info_returns_string' in info


@pytest.mark.parametrize(
    ('channel', 'level', 'passes'),
    [
        ('', 10, False),
        ('', 20, True),
        ('other', 20, True),
        ('vision', 10, False),  # 通道允许 DEBUG 也不能降低输出端的 INFO 门槛
        ('vision.ocr', 20, False),
        ('vision.ocr.name', 30, True),
        ('vision.ocr.name', 20, False),
        ('vision.ocr2', 20, True),
    ],
)
def test_sink_and_longest_channel_prefix_both_apply(channel: str, level: int, passes: bool) -> None:
    with patch.object(log_module, '_channel_levels', {'vision': 10, 'vision.ocr': 30}):
        accept = _make_channel_filter(20)
        assert accept({'level': MagicMock(no=level), 'extra': {'ch': channel}}) is passes


@pytest.fixture
def isolated_logger(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    logger = MagicMock()
    monkeypatch.setattr(log_module, 'logger', logger)
    monkeypatch.setattr(log_module, 'logging', MagicMock())
    monkeypatch.setattr(log_module, '_image_dir', None)
    monkeypatch.setattr(log_module, '_channel_levels', {})
    return logger


@pytest.mark.usefixtures('isolated_logger')
class TestSetupLogger:
    def test_with_log_dir(self, tmp_path: Path) -> None:
        directory = tmp_path / 'logs' / 'sub'
        setup_logger(log_dir=directory, save_images=True, channels={'vision': 'debug'})
        assert (directory / 'images').is_dir()
        assert log_module._image_dir == directory / 'images'
        assert _resolve_channel_level('vision.ocr') == 10
        setup_logger(log_dir=None)
        assert log_module._image_dir is None
        assert _resolve_channel_level('vision.ocr') is None

    def test_unknown_channel_level(self) -> None:
        with pytest.raises(ValueError, match='无效的日志级别'):
            setup_logger(channels={'vision': 'invalid'})

    def test_source_paths_and_bound_channels(
        self, isolated_logger: MagicMock, tmp_path: Path
    ) -> None:
        setup_logger(log_dir=None)
        patch_record = isolated_logger.configure.call_args.kwargs['patcher']
        internal = Path(log_module.__file__)
        record = {'file': MagicMock(path=str(internal)), 'line': 7, 'extra': {'ch': 'ui'}}
        patch_record(record)
        assert record['extra'] == {'src': 'infra/logger.py:7', 'ch': 'ui'}

        external = MagicMock(path=str(tmp_path / 'ext.py'))
        external.name = 'ext.py'
        record = {'file': external, 'line': 2, 'extra': {}}
        patch_record(record)
        assert record['extra'] == {'src': 'ext.py:2', 'ch': ''}


def test_save_image_preserves_rgb_channels(tmp_path: Path) -> None:
    image = np.full((3, 5, 3), (11, 88, 216), dtype=np.uint8)
    directory = tmp_path / '截图'
    path = save_image(image, tag='test', img_dir=str(directory))
    assert path is not None
    assert path.parent == directory
    assert path.name.startswith('test_')
    assert path.suffix == '.png'
    np.testing.assert_array_equal(read_rgb(path), image)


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


@pytest.mark.usefixtures('isolated_logger')
def test_disabling_screenshots_clears_previous_directory(tmp_path: Path) -> None:
    image = np.zeros((2, 2, 3), dtype=np.uint8)
    setup_logger(tmp_path / 'old', save_images=True)
    path = save_image(image, 'enabled')
    assert path is not None
    assert path.parent == tmp_path / 'old' / 'images'
    assert path.is_file()

    setup_logger(tmp_path / 'new', save_images=False)
    assert save_image(image, 'disabled') is None
    assert list(tmp_path.rglob('*.png')) == [path]
