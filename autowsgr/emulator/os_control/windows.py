"""Windows 模拟器进程管理。"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

from autowsgr.infra import EmulatorError, EmulatorNotFoundError
from autowsgr.infra.logger import get_logger
from autowsgr.types import EmulatorType

from .base import EmulatorProcessManager, local_restart_tool


if TYPE_CHECKING:
    from collections.abc import Callable


_log = get_logger('emulator')


@dataclass(frozen=True, slots=True)
class WindowsInstance:
    """厂商报告的实例编号与虚拟机进程，供重启前复核。"""

    index: int
    pid: int


def _ld_index(serial: str) -> int:
    """雷电的控制台端口为偶数，对应的本地 ADB 端口大一。"""
    match = re.fullmatch(r'(emulator-|127\.0\.0\.1:)([1-9][0-9]{3,4})', serial)
    if match:
        port = int(match[2])
        base = 5554 if match[1] == 'emulator-' else 5555
        if base <= port <= 65535 and (port - base) % 2 == 0:
            return (port - base) // 2
    raise EmulatorError('无法从本地 ADB 序列号确定雷电实例')


class WindowsEmulatorManager(EmulatorProcessManager):
    """Windows 宿主下的模拟器进程管理。

    针对不同厂商使用对应 CLI 工具：

    - 雷电 → ``ldconsole.exe``
    - MuMu → ``MuMuManager.exe``
    - 其他 → ``taskkill``
    """

    def is_running(self) -> bool:
        match self._emulator_type:
            case EmulatorType.leidian:
                raw = self._ldconsole('isrunning')
                _log.debug('雷电模拟器状态: {}', raw)
                return raw.strip() == 'running'
            case EmulatorType.mumu:
                raw = self._mumuconsole('is_android_started')
                try:
                    result = json.loads(raw)
                    is_started = result.get('is_android_started', False)
                except (json.JSONDecodeError, KeyError):
                    _log.debug('[Emulator] MuMu 状态查询解析失败', exc_info=True)
                    is_started = False
                _log.debug('MuMu 模拟器状态: {}', is_started)
                return bool(is_started)
            case EmulatorType.yunshouji:
                return True  # 云手机始终在线
            case _:
                return self._tasklist_check()

    def start(self) -> None:
        if self._emulator_type == EmulatorType.yunshouji:
            _log.info('云手机无需启动')
            return

        if self._path is None:
            raise EmulatorNotFoundError('未设置模拟器路径，无法启动')

        try:
            match self._emulator_type:
                case EmulatorType.leidian:
                    self._ldconsole('launch')
                case EmulatorType.mumu:
                    self._mumuconsole('launch')
                case _:
                    subprocess.Popen([self._path])  # noqa: S603

            self.wait_until_online()
            _log.info('模拟器已启动')
        except EmulatorError:
            raise
        except Exception as exc:
            raise EmulatorError(f'启动模拟器失败: {exc}') from exc

    def stop(self) -> None:
        if (
            self._emulator_type
            not in {
                EmulatorType.leidian,
                EmulatorType.mumu,
                EmulatorType.yunshouji,
            }
            and not self._process_name
        ):
            raise EmulatorError('未设置进程名，无法停止模拟器')
        try:
            match self._emulator_type:
                case EmulatorType.leidian:
                    self._ldconsole('quit')
                case EmulatorType.mumu:
                    self._mumuconsole('shutdown')
                case EmulatorType.yunshouji:
                    _log.info('云手机无需关闭')
                    return
                case _:
                    assert self._process_name is not None
                    subprocess.run(  # noqa: S603
                        ['taskkill', '-f', '-im', self._process_name],  # noqa: S607
                        check=True,
                        capture_output=True,
                    )
            _log.info('模拟器已停止')
        except EmulatorError:
            raise
        except Exception as exc:
            raise EmulatorError(f'停止模拟器失败: {exc}') from exc

    def running_instance(self) -> WindowsInstance:
        """自动重启只接受厂商确认的单个本地实例，不按进程名操作。"""
        if not self._serial or not self._path or not os.path.isabs(self._path):
            raise EmulatorError('自动重启需要指定本地序列号和模拟器绝对路径')
        if self._emulator_type == EmulatorType.leidian:
            index = _ld_index(self._serial)
            rows = self._run_cmd([self._console('ldconsole.exe'), 'list2'])
            # list2 的前七列是编号、名称、两个窗口句柄、启动状态、前端和虚拟机 PID。
            matches = [
                WindowsInstance(index, int(fields[6]))
                for line in rows.splitlines()
                if len(fields := line.split(',')) in (7, 10)
                and fields[0] == str(index)
                and fields[4] == '1'
                and fields[6].isdecimal()
            ]
        elif self._emulator_type == EmulatorType.mumu:
            matches = self._mumu_instances(self._serial)
        else:
            raise EmulatorError('仅支持按实例自动重启雷电或 MuMu')
        if len(matches) != 1 or matches[0].pid <= 0:
            raise EmulatorError('无法唯一确认运行中的模拟器实例')
        return matches[0]

    def request_restart(self, instance: WindowsInstance, cancelled: Callable[[], bool]) -> None:
        """仅向指定实例发一次重启请求。由控制器检查 Android 和新视频流。"""
        if self.running_instance() != instance:
            raise EmulatorError('模拟器实例或进程已变化，取消自动重启')
        if cancelled():
            raise EmulatorError('已取消自动重启')
        if self._emulator_type == EmulatorType.leidian:
            self._ldconsole('reboot')
        else:
            self._run_cmd([self._mumu_tool(), 'control', '-v', str(instance.index), 'restart'])

    def _console(self, name: str) -> str:
        if not self._path:
            raise EmulatorNotFoundError('未设置模拟器路径')
        console = os.path.join(os.path.dirname(self._path), name)
        if self._config.auto_restart:
            return local_restart_tool(console)
        if not os.path.isfile(console):
            raise EmulatorNotFoundError(f'找不到 {name}: {console}')
        return console

    # ── 雷电 CLI ──

    def _ldconsole(self, command: str, command_arg: str = '') -> str:
        """调用 ldconsole.exe 控制雷电模拟器。"""
        console = self._console('ldconsole.exe')
        emulator_index = _ld_index(self._serial or 'emulator-5554')

        cmd: list[str] = [console, command, '--index', str(emulator_index)]
        if command_arg:
            cmd.append(command_arg)

        return self._run_cmd(cmd)

    # ── MuMu CLI ──

    def _mumu_tool(self) -> str:
        try:
            return self._console('MuMuManager.exe')
        except EmulatorNotFoundError:
            return self._console('mumu-cli.exe')

    def _mumu_instances(self, serial: str) -> list[WindowsInstance]:
        # 多开端口可以自定义，以厂商实际报告的端口对应实例编号。
        if (
            not re.fullmatch(r'127\.0\.0\.1:[1-9][0-9]{0,4}', serial)
            or int(serial.split(':')[1]) > 65535
        ):
            raise EmulatorError('MuMu 自动重启需要本地 ADB 端口')
        raw = self._run_cmd([self._mumu_tool(), 'info', '-v', 'all'])
        try:
            info = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise EmulatorError('无法解析 MuMu 实例列表') from exc
        if not isinstance(info, dict):
            raise EmulatorError('MuMu 实例列表格式错误')
        rows = [info] if 'index' in info else info.values()
        return [
            WindowsInstance(int(row['index']), int(row['headless_pid']))
            for row in rows
            if isinstance(row, dict)
            and f'{row.get("adb_host_ip")}:{row.get("adb_port")}' == serial
            and row.get('error_code', 0) == 0
            and row.get('is_process_started') is True
            and str(row.get('index')).isdecimal()
            and str(row.get('headless_pid')).isdecimal()
        ]

    def _mumuconsole(self, command: str, command_arg: str = '') -> str:
        """调用 MuMuManager.exe 控制 MuMu 模拟器。"""
        console = self._console('MuMuManager.exe')

        serial = self._serial or '127.0.0.1:16384'
        num_match = re.search(r'[:-]\s*(\d+)', serial)
        if num_match:
            num = int(num_match.group(1))
            emulator_index = (num - 16384) // 32 if num >= 16384 else (num - 5555) // 2
        else:
            emulator_index = 0

        order = 'info' if command == 'is_android_started' else 'control'
        cmd: list[str] = [console, order, '-v', str(emulator_index), command]
        if command_arg:
            cmd.append(command_arg)

        return self._run_cmd(cmd)

    # ── 通用进程检测 ──

    def _tasklist_check(self) -> bool:
        """通过 tasklist 检查进程是否存在。"""
        if not self._process_name:
            return False
        try:
            raw = subprocess.check_output(  # noqa: S603
                ['tasklist', '/fi', f'ImageName eq {self._process_name}'],  # noqa: S607
            ).decode('gbk', errors='replace')
        except subprocess.CalledProcessError:
            return False
        else:
            return 'PID' in raw

    @staticmethod
    def _run_cmd(cmd: list[str]) -> str:
        """执行外部命令并返回 stdout。"""
        try:
            proc = subprocess.run(cmd, capture_output=True, check=True, timeout=15)  # noqa: S603
        except (OSError, subprocess.SubprocessError) as exc:
            raise EmulatorError(f'模拟器管理命令失败: {exc}') from exc
        return (proc.stdout or proc.stderr).decode('utf-8', errors='replace')
