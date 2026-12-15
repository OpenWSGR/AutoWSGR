"""启动器配置、OCR 选择与上下文初始化。"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autowsgr.infra import OCRConfig
from autowsgr.scheduler.launcher import Launcher


def test_launcher_init_with_path() -> None:
    """构造时应正确存储配置路径。"""
    launcher = Launcher(config_path='settings.yaml')
    assert launcher._config_path == Path('settings.yaml')


def test_launcher_init_without_path() -> None:
    """未传入路径时 _config_path 应为 None。"""
    launcher = Launcher()
    assert launcher._config_path is None


def test_config_not_loaded_raises() -> None:
    """未加载配置时访问 config 应抛出 RuntimeError。"""
    launcher = Launcher()
    with pytest.raises(RuntimeError, match='配置未加载'):
        _ = launcher.config


def test_set_config() -> None:
    """set_config 应允许手动注入配置。"""
    launcher = Launcher()
    cfg = MagicMock()
    launcher.set_config(cfg)
    assert launcher.config is cfg


def test_load_config_patches() -> None:
    """load_config 应调用 ConfigManager.load 并初始化日志。"""
    launcher = Launcher(config_path='dummy.yaml')
    cfg = MagicMock()
    cfg.log.dir = Path('/tmp/log')
    cfg.log.level = 'INFO'
    cfg.log.effective_channels = None

    with (
        patch(
            'autowsgr.scheduler.launcher.ConfigManager.load',
            return_value=cfg,
        ),
        patch('autowsgr.scheduler.launcher.setup_logger') as mock_setup,
    ):
        result = launcher.load_config()
        assert result is cfg
        mock_setup.assert_called_once_with(
            Path('/tmp/log'),
            'INFO',
            save_images=False,
            channels=None,
        )


def test_ctrl_not_connected_raises() -> None:
    """未连接设备时访问 ctrl 应抛出 RuntimeError。"""
    launcher = Launcher()
    with pytest.raises(RuntimeError, match='设备未连接'):
        _ = launcher.ctrl


def test_build_context_creates_game_context() -> None:
    """默认同时注入通用 OCR 和增强船只 OCR。"""
    launcher = Launcher()
    cfg = MagicMock(ocr=OCRConfig())
    ctrl = MagicMock()
    ocr = MagicMock()
    launcher.set_config(cfg)
    launcher._ctrl = ctrl
    launcher._ocr = ocr

    with patch('autowsgr.scheduler.launcher.OCREngine.create') as create:
        ctx = launcher.build_context()

    create.assert_called_once_with(engine='fastocr', gpu=False)
    assert ctx.ctrl is ctrl
    assert ctx.config is cfg
    assert ctx.ocr is ocr
    assert ctx.ship_ocr is create.return_value


def test_launch_sequence() -> None:
    """launch 应按正确顺序调用各步骤。"""
    launcher = Launcher(config_path='dummy.yaml')
    with (
        patch.object(launcher, 'load_config') as mock_load,
        patch.object(launcher, 'connect') as mock_connect,
        patch.object(launcher, 'build_context') as mock_build,
        patch.object(launcher, 'ensure_ready'),
    ):
        mock_build.return_value = MagicMock()
        launcher.launch(ensure_game=True)
        mock_load.assert_called_once()
        mock_connect.assert_called_once()
        mock_build.assert_called_once()


def _launcher_with_enhanced_ship_ocr(enabled: bool) -> Launcher:
    launcher = Launcher()
    launcher.set_config(MagicMock(ocr=OCRConfig(enhanced_ship_ocr=enabled)))
    return launcher


def test_create_ship_ocr_disabled_uses_default_easyocr():
    launcher = _launcher_with_enhanced_ship_ocr(False)

    with patch('autowsgr.scheduler.launcher.OCREngine.create') as create:
        assert launcher.create_ship_ocr() is None

    create.assert_not_called()


def test_create_ship_ocr_enabled_uses_fastocr():
    launcher = _launcher_with_enhanced_ship_ocr(True)
    fastocr = MagicMock()

    with patch(
        'autowsgr.scheduler.launcher.OCREngine.create',
        return_value=fastocr,
    ) as create:
        assert launcher.create_ship_ocr() is fastocr

    create.assert_called_once_with(engine='fastocr', gpu=False)


@pytest.mark.parametrize('error_type', [ImportError, OSError, RuntimeError])
def test_fastocr_init_failure_keeps_easyocr(error_type: type[Exception]) -> None:
    launcher = _launcher_with_enhanced_ship_ocr(True)
    launcher._ctrl = MagicMock()
    easyocr = MagicMock()
    launcher._ocr = easyocr
    error = error_type('模型加载失败')
    with (
        patch('autowsgr.scheduler.launcher.OCREngine.create', side_effect=error),
        patch('autowsgr.scheduler.launcher._log') as log,
    ):
        ctx = launcher.build_context()

    assert ctx.ocr is easyocr
    assert ctx.ship_ocr is None
    assert ctx.config.ocr.enhanced_ship_ocr is True
    log.warning.assert_called_once()
    message, *args = log.warning.call_args.args
    warning = message.format(*args)
    assert 'EasyOCR' in warning
    assert str(error) in warning


def test_easyocr_init_failure_still_stops_startup() -> None:
    launcher = _launcher_with_enhanced_ship_ocr(True)
    launcher._ctrl = MagicMock()
    with (
        patch(
            'autowsgr.scheduler.launcher.EasyOCREngine.create', side_effect=RuntimeError('EasyOCR')
        ),
        pytest.raises(RuntimeError, match='EasyOCR'),
    ):
        launcher.build_context()


def test_fastocr_init_does_not_swallow_interrupts() -> None:
    launcher = _launcher_with_enhanced_ship_ocr(True)
    with (
        patch('autowsgr.scheduler.launcher.OCREngine.create', side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        launcher.create_ship_ocr()
