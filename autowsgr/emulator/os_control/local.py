"""只能从宿主进程和本地监听端口确认身份的模拟器。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from autowsgr.infra import EmulatorError

from .base import RunningInstance, local_restart_tool


if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from autowsgr.infra import EmulatorConfig


def _players(name: str) -> Iterator[psutil.Process]:
    """只检查模拟器候选进程。macOS 无需读取其他用户的网络连接。"""
    try:
        for proc in psutil.process_iter(['name']):
            if not (proc.info['name'] or '').casefold().startswith(name.casefold()):
                continue
            try:
                # process_iter 会缓存对象，必须重新获取当前 PID 对应的创建时间。
                yield psutil.Process(proc.pid)
            except psutil.NoSuchProcess:
                continue
    except psutil.Error as exc:
        raise EmulatorError('无法读取本机模拟器进程') from exc


def _listens(proc: psutil.Process, port: int) -> bool:
    return any(
        conn.status == psutil.CONN_LISTEN
        and conn.laddr.ip in ('127.0.0.1', '0.0.0.0')  # noqa: S104 - 只读取已有监听地址
        and conn.laddr.port == port
        for conn in proc.net_connections(kind='tcp4')
    )


def verify_ld_player(instance: RunningInstance, port: int) -> RunningInstance:
    """雷电与 AVD 可使用相同的序列号。还要确认虚拟机确实持有对应 ADB 端口。"""
    try:
        proc = psutil.Process(instance.pid)
        if not _listens(proc, port):
            raise EmulatorError('雷电虚拟机与本地 ADB 端口不匹配')
        return RunningInstance(instance.index, instance.pid, proc.create_time())
    except psutil.Error as exc:
        raise EmulatorError('无法核实雷电虚拟机的 ADB 端口') from exc


class AvdManager:
    """通过指定的 Google Android Emulator 控制台重启，不依赖 Android shell。"""

    def __init__(self, config: EmulatorConfig, run_adb: Callable[..., str]) -> None:
        port = config.avd_port
        if port is None or not config.serial:
            raise EmulatorError('Android Emulator 自动重启需要明确指定 emulator-端口')
        self._port = port
        self._serial = config.serial
        self._run_adb = run_adb

    def _console(self, *args: str) -> str:
        return self._run_adb('-s', self._serial, 'emu', *args)

    def running_instance(self) -> RunningInstance:
        # adb emu 直接连接本机控制台。先确认端口属于模拟器，再向该端口发送命令。
        try:
            owners = [
                proc
                for proc in _players('qemu-system-')
                if Path(proc.exe()).name.startswith('qemu-system-') and _listens(proc, self._port)
            ]
            if len(owners) != 1:
                raise EmulatorError('无法唯一确认 Android Emulator 控制台进程')
            proc = owners[0]
            lines = self._console('avd', 'name').splitlines()
            if len(lines) != 2 or lines[1] != 'OK' or not re.fullmatch(r'[\w.-]+', lines[0]):
                raise EmulatorError('无法确认 Android Emulator 实例名')
            return RunningInstance(lines[0], proc.pid, proc.create_time())
        except psutil.Error as exc:
            raise EmulatorError('无法核实 Android Emulator 进程') from exc

    def request_restart(self, instance: RunningInstance, cancelled: Callable[[], bool]) -> None:
        if self.running_instance() != instance:
            raise EmulatorError('AVD 实例或进程已变化，取消自动重启')
        if cancelled():
            raise EmulatorError('已取消自动重启')
        # adb emu 对控制台返回的 KO 也可能以 0 退出。
        response = self._console('restart')
        if any(line.startswith('KO') for line in response.splitlines()):
            raise EmulatorError('Android Emulator 控制台拒绝重启')


class BlueStacksManager:
    """只允许重启由指定程序以 --instance 启动并持有指定 ADB 端口的进程。"""

    def __init__(self, config: EmulatorConfig, platform: str) -> None:
        port = config.local_adb_port
        if port is None:
            raise EmulatorError('蓝叠自动重启需要本地 ADB 端口')
        self._port = port
        path = Path(config.path or '')
        if platform == 'darwin':
            path = path / 'Contents' / 'MacOS' / 'BlueStacks'
        elif platform != 'win32' or path.name.lower() != 'hd-player.exe':
            raise EmulatorError('蓝叠需要指定 HD-Player.exe')
        self._path = Path(local_restart_tool(str(path)))

    def _instances(self) -> Iterator[tuple[psutil.Process, str | None, bool]]:
        try:
            for proc in _players(self._path.name):
                if Path(proc.exe()) != self._path:
                    continue
                args = proc.cmdline()
                name = None
                if args.count('--instance') == 1:
                    index = args.index('--instance') + 1
                    if index < len(args) and re.fullmatch(r'\w[\w.-]*', args[index]):
                        name = args[index]
                yield proc, name, _listens(proc, self._port)
        except psutil.Error as exc:
            raise EmulatorError('无法核实蓝叠实例和 ADB 端口') from exc

    def running_instance(self) -> RunningInstance:
        players = list(self._instances())
        owners = [(proc, name) for proc, name, listens in players if listens]
        if len(owners) != 1:
            raise EmulatorError('无法唯一确认蓝叠 ADB 端口所属进程')
        proc, name = owners[0]
        if not name or sum(other == name for _, other, _ in players) != 1:
            raise EmulatorError('无法唯一确认蓝叠 --instance 实例名')
        return RunningInstance(name, proc.pid, proc.create_time())

    def request_restart(self, instance: RunningInstance, cancelled: Callable[[], bool]) -> None:
        try:
            if self.running_instance() != instance:
                raise EmulatorError('蓝叠实例或进程已变化，取消自动重启')
            proc = psutil.Process(instance.pid)
            if proc.create_time() != instance.created_at or cancelled():
                raise EmulatorError('蓝叠进程变化或已取消自动重启')
            proc.terminate()
            proc.wait(timeout=15)
        except psutil.Error as exc:
            raise EmulatorError('无法确认原蓝叠进程已退出，取消启动') from exc
        if any(listens or name == instance.index for _, name, listens in self._instances()):
            raise EmulatorError('蓝叠实例或端口已重新占用，取消启动')
        if cancelled():
            raise EmulatorError('已取消蓝叠启动')
        # 只传已核实的实例名，旧进程的应用启动参数不能重放。
        executable = local_restart_tool(str(self._path))
        subprocess.Popen([executable, '--instance', str(instance.index)])  # noqa: S603
