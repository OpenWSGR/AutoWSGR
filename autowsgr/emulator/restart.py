"""已连接的本机模拟器失去响应时，按实例重启一次。"""

from __future__ import annotations

import subprocess
import sys
import time
from typing import TYPE_CHECKING, NamedTuple
from uuid import UUID

from autowsgr.emulator.os_control.macos import MacEmulatorManager
from autowsgr.emulator.os_control.windows import WindowsEmulatorManager
from autowsgr.infra import EmulatorConnectionError
from autowsgr.infra.logger import get_logger
from autowsgr.types import EmulatorType


if TYPE_CHECKING:
    from collections.abc import Callable

    from autowsgr.emulator.os_control.local import AvdManager, BlueStacksManager
    from autowsgr.infra import EmulatorConfig


_log = get_logger('emulator')
_PROBE_TIMEOUT = 3
_BOOT_TIMEOUT = 120
_BOOT_STATE = 'cat /proc/sys/kernel/random/boot_id && getprop sys.boot_completed'


class _AndroidBoot(NamedTuple):
    boot_id: UUID
    completed: bool


class EmulatorRestart:
    """仅在首帧成功后绑定实例。所有检查由控制器在重连锁内串行执行。"""

    def __init__(self, config: EmulatorConfig, serial: str) -> None:
        import adbutils

        if sys.platform not in ('darwin', 'win32') or adbutils.adb.host not in (
            'localhost',
            '127.0.0.1',
        ):
            raise EmulatorConnectionError('自动重启需要 Windows 或 macOS 本机的 ADB 服务')
        if serial != config.serial:
            raise EmulatorConnectionError('已连接设备与自动重启目标不一致')
        self.serial = serial
        self._adb = [adbutils.adb_path(), '-H', adbutils.adb.host, '-P', str(adbutils.adb.port)]
        self.manager = self._manager(config)
        self.instance = self.manager.running_instance()
        state = self._probe()
        if state is None or not state.completed:
            raise EmulatorConnectionError('启用自动重启前无法确认 Android 已就绪')
        self.boot_id = state.boot_id
        self.attempted = False
        self.last_check = time.monotonic()

    def _manager(
        self, config: EmulatorConfig
    ) -> WindowsEmulatorManager | MacEmulatorManager | AvdManager | BlueStacksManager:
        if config.type == EmulatorType.others:
            from autowsgr.emulator.os_control.local import AvdManager

            return AvdManager(config, self._run_adb)
        if config.type == EmulatorType.bluestacks:
            from autowsgr.emulator.os_control.local import BlueStacksManager

            return BlueStacksManager(config, sys.platform)
        if sys.platform == 'win32' and config.type in (EmulatorType.leidian, EmulatorType.mumu):
            return WindowsEmulatorManager(config)
        if sys.platform == 'darwin' and config.type == EmulatorType.mumu:
            return MacEmulatorManager(config)
        raise EmulatorConnectionError('当前平台不支持该模拟器自动重启')

    def _run_adb(self, *args: str) -> str:
        # 对整个命令设置超时，包含建立 transport 和等待 shell 响应的时间。
        result = subprocess.run(  # noqa: S603
            [*self._adb, *args], timeout=_PROBE_TIMEOUT, capture_output=True, check=True
        )
        return result.stdout.decode('utf-8', errors='replace').strip()

    def _probe(self) -> _AndroidBoot | None:
        """区分无响应、正在启动以及已就绪。权限错误不能触发重启。"""
        try:
            output = self._run_adb('-s', self.serial, 'shell', _BOOT_STATE)
        except subprocess.TimeoutExpired:
            return None
        except subprocess.CalledProcessError as exc:
            error = (exc.stderr or b'').lower()
            missing = f"device '{self.serial}' not found".encode()
            if any(msg in error for msg in (b'device offline', missing, b'error: closed')):
                return None
            raise EmulatorConnectionError('ADB 探测失败，无法确认设备失去响应') from exc
        lines = output.splitlines()
        try:
            return _AndroidBoot(UUID(lines[0]), lines[1:] == ['1'])
        except (ValueError, IndexError) as exc:
            raise EmulatorConnectionError('无法核实 Android 启动标识') from exc

    def _reconnect_tcp(self) -> None:
        if ':' in self.serial:
            try:
                self._run_adb('connect', self.serial)
            except subprocess.SubprocessError:
                _log.debug('[Emulator] 目标 TCP 端口尚不可用')

    def unresponsive(self, cancelled: Callable[[], bool]) -> bool:
        """先给目标设备机会自行恢复，排除 ADB 服务故障与主动停止。"""
        for attempt in range(3):
            if attempt:
                time.sleep(1)
            if cancelled():
                raise EmulatorConnectionError('已停止检查模拟器')
            if attempt:
                self._reconnect_tcp()
            state = self._probe()
            if cancelled():
                raise EmulatorConnectionError('已停止检查模拟器')
            if state is not None:
                if state.boot_id != self.boot_id or not state.completed:
                    raise EmulatorConnectionError('Android 启动状态已变化，请重新连接')
                self.last_check = time.monotonic()
                return False
        # 宿主端 ADB 服务不可用时，重启任何实例都没有依据。
        devices = self._run_adb('devices').splitlines()
        if not devices or devices[0].strip() != 'List of devices attached':
            raise EmulatorConnectionError('无法确认 ADB 服务状态')
        states = []
        for line in devices[1:]:
            fields = line.split(maxsplit=1)
            if len(fields) != 2:
                raise EmulatorConnectionError('无法解析 ADB 设备列表')
            if fields[0] == self.serial:
                states.append(fields[1])
        # 已脱机的设备可能从列表消失。授权、恢复模式或同名设备均不能触发重启。
        if states and states not in (['device'], ['offline']):
            raise EmulatorConnectionError('无法确认 ADB 目标设备状态')
        return True

    def restart(self, cancelled: Callable[[], bool]) -> UUID:
        """等待同一实例完成新的 Android 启动，不启动任何应用。"""
        if cancelled():
            raise EmulatorConnectionError('已取消自动重启')
        if self.attempted:
            raise EmulatorConnectionError('本次连接已尝试自动重启，请检查模拟器并重新连接')
        self.attempted = True
        _log.warning('[Emulator] 设备持续无响应，尝试重启实例 {}', self.instance.index)
        self.manager.request_restart(self.instance, cancelled)
        deadline = time.monotonic() + _BOOT_TIMEOUT
        while time.monotonic() < deadline:
            if cancelled():
                raise EmulatorConnectionError('已停止等待模拟器重启')
            self._reconnect_tcp()
            state = self._probe()
            if state is not None and state.boot_id != self.boot_id and state.completed:
                if self.manager.running_instance().index != self.instance.index:
                    raise EmulatorConnectionError('重启后实例编号不一致，拒绝重连')
                if cancelled():
                    raise EmulatorConnectionError('已停止等待模拟器重启')
                self.last_check = time.monotonic()
                return state.boot_id
            time.sleep(1)
        raise EmulatorConnectionError('模拟器重启超时，未确认新的 Android 系统已就绪')
