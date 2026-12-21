"""macOS 模拟器进程管理。"""

from __future__ import annotations

import json
import os
import subprocess
from typing import TYPE_CHECKING

from autowsgr.infra import EmulatorError, EmulatorNotFoundError
from autowsgr.infra.logger import get_logger
from autowsgr.types import EmulatorType

from .base import EmulatorProcessManager, RunningInstance, local_restart_tool


if TYPE_CHECKING:
    from collections.abc import Callable


_log = get_logger('emulator')


class MacEmulatorManager(EmulatorProcessManager):
    """macOS 宿主下的模拟器进程管理。"""

    def is_running(self) -> bool:
        if not self._process_name:
            return False
        try:
            subprocess.check_output(['pgrep', '-f', self._process_name])  # noqa: S603, S607
        except subprocess.CalledProcessError:
            return False

        if self._emulator_type == EmulatorType.mumu:
            mumu_info = self._get_mumu_info()
            port = (self._serial or '').split(':')[-1]
            results = mumu_info.get('return', {}).get('results', [])
            return any(port == str(v.get('adb_port')) for v in results)
        return True

    def start(self) -> None:
        if not self._path:
            raise EmulatorNotFoundError('未设置模拟器路径，无法启动')

        try:
            subprocess.Popen(['open', '-a', self._path])  # noqa: S603, S607
            if self._emulator_type == EmulatorType.mumu:
                self._mumu_restart_instance()
            self.wait_until_online()
            _log.info('模拟器已启动')
        except EmulatorError:
            raise
        except Exception as exc:
            raise EmulatorError(f'启动模拟器失败: {exc}') from exc

    def stop(self) -> None:
        if self._emulator_type == EmulatorType.mumu:
            _log.info('MuMu macOS 版暂不支持 CLI 关闭')
            return
        if not self._process_name:
            raise EmulatorError('未设置进程名，无法停止')
        try:
            subprocess.Popen(['pkill', '-9', '-f', self._process_name])  # noqa: S603, S607
            _log.info('模拟器已停止')
        except Exception as exc:
            raise EmulatorError(f'停止模拟器失败: {exc}') from exc

    # ── MuMu macOS 辅助 ──

    @property
    def _mumu_tool(self) -> str:
        if not self._path:
            return ''
        return os.path.join(self._path, 'Contents/MacOS/mumutool')

    def _run_mumu(self, action: str, target: str) -> dict:
        tool = self._mumu_tool
        if self._config.auto_restart:
            tool = local_restart_tool(tool)
        elif not tool or not os.path.isabs(tool) or not os.path.isfile(tool):
            raise EmulatorNotFoundError('找不到 MuMu 的 mumutool，请检查模拟器绝对路径')
        try:
            proc = subprocess.run(  # noqa: S603
                [tool, action, target], capture_output=True, timeout=15, check=True
            )
            result = json.loads(proc.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise EmulatorError(f'mumutool {action} 执行失败') from exc
        if not isinstance(result, dict) or result.get('errcode', 0) != 0:
            raise EmulatorError(f'mumutool {action} 返回错误')
        return result

    def _get_mumu_info(self) -> dict:
        try:
            return self._run_mumu('info', 'all')
        except EmulatorError:
            _log.debug('无法读取 MuMu 实例列表', exc_info=True)
            return {}

    def _mumu_target(self) -> dict:
        if self._emulator_type != EmulatorType.mumu:
            raise EmulatorError('仅支持通过 mumutool 管理 MuMu 实例')
        port = self._config.local_adb_port
        if port is None:
            raise EmulatorError('MuMu 自动重启需要本地 ADB 端口')
        info = self._get_mumu_info().get('return')
        rows = info.get('results') if isinstance(info, dict) else None
        if not isinstance(rows, list):
            raise EmulatorError('无法读取 MuMu 实例列表')
        matches = [
            row
            for row in rows
            if isinstance(row, dict)
            and row.get('adb_host_ip', '127.0.0.1') == '127.0.0.1'
            and str(row.get('adb_port')) == str(port)
        ]
        if len(matches) != 1 or not str(matches[0].get('index')).isdecimal():
            raise EmulatorError('无法唯一确认 MuMu 实例编号')
        return matches[0]

    def running_instance(self) -> RunningInstance:
        row = self._mumu_target()
        pid = str(row.get('pid'))
        if row.get('state') != 'running' or not pid.isdecimal() or int(pid) <= 0:
            raise EmulatorError('无法确认 MuMu 实例正在运行')
        return RunningInstance(int(row['index']), int(pid))

    def request_restart(self, instance: RunningInstance, cancelled: Callable[[], bool]) -> None:
        if self.running_instance() != instance:
            raise EmulatorError('模拟器实例或进程已变化，取消自动重启')
        if cancelled():
            raise EmulatorError('已取消自动重启')
        self._run_mumu('restart', str(instance.index))

    def _mumu_restart_instance(self) -> None:
        """手动启动也按厂商编号操作，实例删除后列表下标可能已改变。"""
        try:
            row = self._mumu_target()
        except EmulatorError:
            _log.debug('未找到匹配的 MuMu 实例', exc_info=True)
            return
        self._run_mumu('restart', str(int(row['index'])))
