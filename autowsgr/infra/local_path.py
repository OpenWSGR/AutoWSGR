"""校验由本机配置选定的路径，防止远程共享进入宿主命令执行路径。"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _check_local(path: Path) -> None:
    # 在解析符号链接或检查文件是否存在前拒绝 UNC 和 Windows 设备命名空间。
    if str(path).replace('\\', '/').startswith('//'):
        raise ValueError('不允许使用网络共享或设备路径')
    if sys.platform == 'darwin' and path.parts[:2] in (('/', 'Volumes'), ('/', 'Network')):
        raise ValueError('不允许使用挂载卷或网络目录')
    if os.name == 'nt':
        import ctypes

        # GetDriveTypeW 的 DRIVE_FIXED 为 3，映射的网络盘也不能用。
        if ctypes.windll.kernel32.GetDriveTypeW(path.absolute().anchor) != 3:
            raise ValueError('必须使用本机固定磁盘路径')


def resolve_local_path(value: str | Path) -> Path:
    """既检查输入所在的磁盘，也检查跟随符号链接、目录联接后的实际位置。"""
    path = Path(value)
    _check_local(path)
    resolved = path.resolve()
    _check_local(resolved)
    return resolved
