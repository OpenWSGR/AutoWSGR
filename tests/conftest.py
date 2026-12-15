"""测试公共 fixtures。"""

import sys

import pytest

from autowsgr.types import OSType


# 显式传入 tests/ 时同样不收集需要设备的脚本。
collect_ignore = ['manual']


@pytest.fixture(autouse=True)
def _default_linux_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """仅为普通 Linux CI 提供配置默认值，保留可直接测试的系统检测逻辑。"""
    if sys.platform.startswith('linux') and not OSType._is_wsl():
        monkeypatch.setenv('WSL_DISTRO_NAME', 'test')
