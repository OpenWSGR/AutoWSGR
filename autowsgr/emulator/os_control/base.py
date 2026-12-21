"""模拟器进程管理抽象基类。"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from autowsgr.infra import EmulatorConfig, EmulatorError, EmulatorNotFoundError
from autowsgr.infra.local_path import resolve_local_path


def local_restart_tool(value: str) -> str:
    """只运行本机安装目录内指定名称的工具，不跟随指向其他程序的链接。"""
    path = Path(value)
    if not path.is_absolute():
        raise EmulatorError('自动重启需要模拟器绝对路径')
    try:
        tool = resolve_local_path(value)
        if tool != resolve_local_path(path.parent) / path.name:
            raise EmulatorError('模拟器管理工具指向其他位置')
    except (OSError, RuntimeError, ValueError) as exc:
        raise EmulatorError('自动重启需要本机安装的模拟器管理工具') from exc
    if not tool.is_file():
        raise EmulatorNotFoundError(f'找不到模拟器管理工具 {path.name}')
    return str(tool)


@dataclass(frozen=True, slots=True)
class RunningInstance:
    """同一编号的实例重开后，进程标识也必须重新核实。"""

    index: int | str
    pid: int
    created_at: float | None = None


class EmulatorProcessManager(ABC):
    """模拟器进程管理抽象基类。

    仅负责在宿主 OS 上管理模拟器 **进程** 的生命周期。
    与 *设备内部* 的 ADB 操作（截图/点击等）无关。

    Parameters
    ----------
    config:
        模拟器配置，包含类型、路径、进程名等。
    """

    def __init__(self, config: EmulatorConfig) -> None:
        self._config = config
        self._emulator_type = config.type
        self._path = config.path
        self._process_name = config.process_name
        self._serial = config.serial

    # ── 公共接口 ──

    @abstractmethod
    def is_running(self) -> bool:
        """模拟器进程是否正在运行。"""
        ...

    @abstractmethod
    def start(self) -> None:
        """启动模拟器进程。

        Raises
        ------
        EmulatorError
            启动失败时抛出。
        """
        ...

    @abstractmethod
    def stop(self) -> None:
        """停止（强杀）模拟器进程。

        Raises
        ------
        EmulatorError
            停止失败时抛出。
        """
        ...

    def restart(self) -> None:
        """先停止再启动模拟器。"""
        self.stop()
        self.start()

    def wait_until_online(self, timeout: float = 120) -> None:
        """阻塞等待模拟器上线。

        Parameters
        ----------
        timeout:
            超时秒数，超过后抛出异常。

        Raises
        ------
        EmulatorError
            超时仍未上线。
        """
        start_time = time.monotonic()
        while not self.is_running():
            if time.monotonic() - start_time > timeout:
                raise EmulatorError(f'模拟器启动超时 ({timeout}s)')
            time.sleep(1)
