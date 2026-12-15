"""独立运行手动测试时的用户配置与设备连接。"""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from loguru import logger

from autowsgr.context import GameContext
from autowsgr.emulator import ScrcpyController
from autowsgr.infra import ConfigManager, EmulatorConfig, UserConfig, setup_logger


def configure_device(serial: str | None, log_dir: Path, level: str = 'DEBUG') -> UserConfig:
    """保留现有配置的校验，命令行只覆盖 serial。无配置时使用已运行的 ADB 设备。"""
    if Path('usersettings.yaml').exists():
        cfg = ConfigManager.load()
        if serial:
            emulator = cfg.emulator.model_copy(update={'serial': serial})
            cfg = cfg.model_copy(update={'emulator': emulator})
    else:
        # 空值让设备检测器选择在线设备，避免在 macOS / WSL 上推断 Windows 模拟器路径。
        cfg = UserConfig(emulator=EmulatorConfig(serial=serial or '', path=''))
    setup_logger(
        log_dir=log_dir,
        level=level,
        save_images=True,
        channels=cfg.log.effective_channels or None,
    )
    return cfg


@contextmanager
def connect_device(
    serial: str | None, log_dir: Path, level: str = 'DEBUG'
) -> Generator[GameContext]:
    """连接设备，不切换游戏页面。首帧超时等连接失败也要释放设备。"""
    cfg = configure_device(serial, log_dir, level)
    ctrl = ScrcpyController(serial=cfg.emulator.serial, config=cfg.emulator, screenshot_timeout=15)
    try:
        device = ctrl.connect()
        logger.info('已连接 {}，分辨率 {}', device.serial, device.resolution)
        yield GameContext(ctrl=ctrl, config=cfg)
    finally:
        ctrl.disconnect()
