"""启动器配置、OCR 选择与上下文初始化。"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from autowsgr.infra import AccountConfig, EmulatorConfig, OCRConfig, UserConfig
from autowsgr.scheduler.launcher import Launcher
from autowsgr.types import GameAPP
from autowsgr.vision import OCREngine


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


@pytest.mark.parametrize(
    ('settings', 'error'),
    [
        (
            'destroy_ship_work_mode: 拆解舰种\ndestroy_ship_type: [驱逐]',
            'destroy_ship_type.*destroy_ship_types',
        ),
        (
            'destroy_ship_work_mod: 保留舰种\ndestroy_ship_types: [航母]',
            'destroy_ship_work_mod.*destroy_ship_work_mode',
        ),
        (
            'destroy_ship_work_mode: destroy_only\ndestroy_ship_types: [驱逐, 其他]',
            '其他没有对应的解装筛选按钮',
        ),
        (
            'destroy_ship_work_mode: keep_only\ndestroy_ship_types: [其他]',
            '其他没有对应的解装筛选按钮',
        ),
        ('destroy_ship_types: [无效]', 'destroy_ship_types'),
        ('remove_equipment: false', 'remove_equipment_mode'),
    ],
)
def test_invalid_destroy_config_fails_before_connect(
    tmp_path: Path, settings: str, error: str
) -> None:
    path = tmp_path / 'settings.yaml'
    path.write_text(
        'emulator: {serial: offline, path: /offline}\ndock_full_mode: 1\n' + settings,
        encoding='utf-8',
    )
    launcher = Launcher(path)
    with (
        patch('autowsgr.scheduler.launcher.setup_logger'),
        patch.object(launcher, 'connect', side_effect=AssertionError('不应连接设备')) as connect,
        pytest.raises(ValidationError, match=error),
    ):
        launcher.launch()
    connect.assert_not_called()


@pytest.mark.parametrize('channel', list(GameAPP))
@pytest.mark.parametrize('limit', [0, 30])
def test_connect_follows_configured_channel_display(channel: GameAPP, limit: int) -> None:
    config = UserConfig(
        emulator=EmulatorConfig(serial='test-device', path='test', max_fps=limit),
        account=AccountConfig(game_app=channel),
    )
    launcher = Launcher()
    launcher.set_config(config)
    with patch('autowsgr.scheduler.launcher.ScrcpyController') as controller:
        assert launcher.connect() is controller.return_value
    controller.assert_called_once_with(
        serial='test-device',
        config=config.emulator,
        max_fps=limit,
        package_name=channel.package_name,
    )
    controller.return_value.connect.assert_called_once_with()


def test_ctrl_not_connected_raises() -> None:
    """未连接设备时访问 ctrl 应抛出 RuntimeError。"""
    launcher = Launcher()
    with pytest.raises(RuntimeError, match='设备未连接'):
        _ = launcher.ctrl


def test_build_context_creates_game_context() -> None:
    """复用已注入的 OCR 引擎。"""
    launcher = Launcher()
    cfg = MagicMock(ocr=OCRConfig())
    ctrl = MagicMock()
    ocr = MagicMock()
    launcher.set_config(cfg)
    launcher._ctrl = ctrl
    launcher._ocr = ocr

    with patch('autowsgr.scheduler.launcher.OCREngine.create') as create:
        ctx = launcher.build_context()

    create.assert_not_called()
    assert ctx.ctrl is ctrl
    assert ctx.config is cfg
    assert ctx.ocr is ocr


def test_launch_sequence() -> None:
    """launch 应按正确顺序调用各步骤。"""
    launcher = Launcher(config_path='dummy.yaml')
    with (
        patch.object(launcher, 'load_config') as mock_load,
        patch.object(launcher, 'connect') as mock_connect,
        patch.object(launcher, 'build_context') as mock_build,
        patch.object(launcher, 'ensure_ready') as mock_ready,
    ):
        mock_build.return_value = MagicMock()
        assert launcher.launch(ensure_game=True) is mock_build.return_value
        mock_load.assert_called_once()
        mock_connect.assert_called_once()
        mock_build.assert_called_once()
        mock_ready.assert_called_once_with(mock_build.return_value)
        mock_connect.return_value.disconnect.assert_not_called()


def test_setting_new_config_reapplies_ocr_settings():
    launcher = Launcher()
    launcher._ctrl = MagicMock()
    launcher.set_config(UserConfig(emulator=EmulatorConfig(serial='test', path='test')))
    with (
        patch.object(OCREngine, 'create') as create,
        patch('autowsgr.vision.ocr.set_ship_name_match_confidence') as set_confidence,
    ):
        assert launcher.build_context().ocr is create.return_value
        set_confidence.assert_called_once_with(0.65)
        launcher.set_config(MagicMock(ocr=OCRConfig(ship_name_match_confidence=0.8)))
        assert launcher.build_context().ocr is create.return_value
        set_confidence.assert_called_with(0.8)


@pytest.mark.parametrize('error_type', [RuntimeError, OSError])
def test_ocr_failure_releases_device(error_type: type[Exception]):
    launcher = Launcher()
    launcher.set_config(MagicMock(ocr=OCRConfig()))
    with (
        patch.object(launcher, 'load_config'),
        patch('autowsgr.scheduler.launcher.ScrcpyController') as controller,
        patch.object(OCREngine, 'create', side_effect=error_type('模型不可用')),
        pytest.raises(error_type, match='模型不可用'),
    ):
        launcher.launch(ensure_game=False)
    controller.return_value.disconnect.assert_called_once()
    with pytest.raises(RuntimeError, match='设备未连接'):
        _ = launcher.ctrl


@pytest.mark.parametrize('stage', ['connect', 'ensure_ready'])
@pytest.mark.parametrize('disconnect_fails', [False, True])
def test_launch_failure_releases_controller_and_preserves_cause(
    stage: str, disconnect_fails: bool
) -> None:
    launcher = Launcher()
    launcher.set_config(MagicMock())
    original = RuntimeError(stage)
    with (
        patch.object(launcher, 'load_config'),
        patch('autowsgr.scheduler.launcher.ScrcpyController') as controller,
        patch.object(launcher, 'build_context'),
        patch.object(launcher, 'ensure_ready') as ready,
    ):
        ctrl = controller.return_value
        failing_step = ctrl.connect if stage == 'connect' else ready
        failing_step.side_effect = original
        if disconnect_fails:
            ctrl.disconnect.side_effect = OSError('disconnect failed')

        with pytest.raises(RuntimeError) as error:
            launcher.launch()

    assert error.value is original
    ctrl.disconnect.assert_called_once_with()
    with pytest.raises(RuntimeError, match='设备未连接'):
        _ = launcher.ctrl
