"""auto_daily — 全天挂机 (战役 + 演习 + 远征 + 常规战)。

读取配置文件的 ``daily_automation`` 段, 用「触发器 + 优先级队列」调度器持续挂机,
支持跨日自动重置 (0 点刷新战役次数 / 演习时段 / 当日掉落上限)。
战斗操作失败后至少等 1 分钟再试，连续失败时延长至最多 10 分钟。等待期间仍会检查其他任务。

优先级: 远征(0) < 战役(5) < 演习(10) < 常规战(100, 空闲填充)。

用法::

    # 默认查找当前目录下的 user_settings.yaml / usersettings.yaml
    python examples/auto_daily.py

    # 显式指定配置 (推荐, 用户常用文件名带下划线)
    python examples/auto_daily.py --config /path/to/user_settings.yaml

停止:
    - 第一次 Ctrl+C → 设置停止信号, 等当前战斗结束后优雅退出。
    - 第二次 Ctrl+C → 强制退出 (KeyboardInterrupt)。
"""

from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from autowsgr.emulator import ScrcpyController
from autowsgr.ops.decisive.controller import DecisiveController, DecisiveResult
from autowsgr.scheduler import Launcher, TaskScheduler, build_daily_plan
from autowsgr.scheduler.launcher import disconnect_controller
from autowsgr.scheduler.session import DailySession


if TYPE_CHECKING:
    from autowsgr.context import GameContext


# 默认查找的配置文件名 (兼容带/不带下划线两种写法)
_DEFAULT_CONFIG_CANDIDATES = (
    'user_settings.yaml',
    'usersettings.yaml',
)


def _resolve_config(path: str | None) -> str | None:
    """解析配置文件路径; 未指定时按候选名在当前目录查找。"""
    if path:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f'配置文件不存在: {path}')
        return str(p)
    for name in _DEFAULT_CONFIG_CANDIDATES:
        if Path(name).is_file():
            return name
    return None  # 交由 launch() 自动检测或使用默认值


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='auto_daily 全天挂机 (战役+演习+远征+常规战)',
    )
    parser.add_argument(
        '--config',
        '-c',
        help='配置文件路径 (YAML); 未指定则查找 user_settings.yaml / usersettings.yaml',
    )
    parser.add_argument(
        '--expedition-interval',
        type=float,
        default=600.0,
        help='远征轮询间隔 (秒), 默认 600',
    )
    parser.add_argument(
        '--idle-sleep',
        type=float,
        default=5.0,
        help='队列空闲时的挂机轮询间隔 (秒), 默认 5',
    )
    args = parser.parse_args(argv)

    config_path = _resolve_config(args.config)
    if config_path is None:
        print(  # noqa: T201
            '[auto_daily] 未找到配置文件, 将使用默认值 '
            '(daily_automation 可能为空 → 不挂机)。'
            '可用 --config 指定。',
            file=sys.stderr,
        )

    # 1. 启动: 加载配置 → 连接模拟器 → 启动游戏 → 返回就绪 ctx
    launcher = Launcher(config_path)
    config = launcher.load_config()
    daily = config.daily_automation
    if daily is None:
        print(  # noqa: T201
            '[auto_daily] 配置中无 daily_automation 段, 退出。'
            '请在配置文件中添加 daily_automation 设置。',
            file=sys.stderr,
        )
        return 1

    if daily.auto_decisive and (
        config.decisive_battle is None or (daily.auto_normal_fight and daily.normal_fight_tasks)
    ):
        parser.error('日常决战需要 decisive_battle 配置，且不能同时安排常规战计划')
    if daily.remote_login_server and (
        not config_path or not config.emulator.serial or config.emulator.auto_restart
    ):
        parser.error('固定区服重连需要明确的配置文件、设备序列号并关闭模拟器自动重启')
    if daily.weekly_chapters:
        from autowsgr.scheduler.weekly import plan_for

        if (
            not config_path
            or daily.auto_normal_fight
            or config.dock_full_mode != 0
            or config.dock_full_destroy
        ):
            parser.error('周常需要独立配置，关闭常规出击与满仓处理')
        for chapter, fleet in daily.weekly_chapters.items():
            plan_for(chapter, fleet)
    args.config = config_path
    if sys.platform == 'darwin' and config_path:
        import fcntl

        with Path(config_path).open('rb') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                parser.error('该配置已在运行，请勿重复启动')
            return _connected(launcher, args, config_path)
    return _connected(launcher, args, config_path)


def _connected(launcher: Launcher, args: argparse.Namespace, config_path: str | None) -> int:
    daily = launcher.config.daily_automation
    if daily is None:
        return 1
    launcher.connect()
    try:
        ctx = launcher.build_context()
        session = None
        if daily.remote_login_server and config_path:
            if not isinstance(ctx.ctrl, ScrcpyController):
                raise RuntimeError('固定区服重连需要 scrcpy')
            path = Path(config_path).resolve()
            session = DailySession(
                ctx, path.with_name(path.name + '.session.sqlite3'), daily.remote_login_server
            )
            ctx.ctrl.before_input = session.before_input
            ctx.expedition_pending = session.expedition_pending
        try:
            return _run(launcher, ctx, args, session)
        finally:
            if session is not None:
                session.db.close()
    finally:
        disconnect_controller(launcher.ctrl)


def _run(
    launcher: Launcher, ctx: GameContext, args: argparse.Namespace, session: DailySession | None
) -> int:
    # 2. Ctrl+C → 优雅停止 (第一次) / 强制退出 (第二次)
    def _on_stop(signum: int, frame: object) -> None:  # noqa: ARG001
        if ctx.stop_event.is_set():
            print('\n[auto_daily] 再次收到停止信号, 强制退出。', file=sys.stderr)  # noqa: T201
            raise KeyboardInterrupt
        print('\n[auto_daily] 收到停止信号, 等当前任务结束后退出...', file=sys.stderr)  # noqa: T201
        ctx.stop_event.set()

    signal.signal(signal.SIGINT, _on_stop)
    if sys.platform != 'win32':
        signal.signal(signal.SIGTERM, _on_stop)

    # 3. 构建日常计划: 把 daily_automation 翻译成触发器
    #    expedition_interval=0: 关闭旧的顺序远征检查, 交给远征触发器
    if session:
        session.checkpoint()
        if ctx.stop_event.is_set():
            return 1
    launcher.ensure_ready(ctx)
    scheduler = TaskScheduler(
        ctx,
        expedition_interval=0,
        idle_sleep=args.idle_sleep,
        checkpoint=session.checkpoint if session else None,
    )
    daily = ctx.config.daily_automation
    if daily is None:
        return 1
    build_daily_plan(
        scheduler,
        ctx,
        expedition_interval=args.expedition_interval,
        decisive_session=daily.auto_decisive,
    )
    dc = ctx.config.decisive_battle
    if daily.auto_decisive:
        if dc is None:
            return 1
        results = DecisiveController(ctx, dc, scheduler=scheduler).run_for_times(dc.decisive_rounds)
        if not results or results[-1] not in (DecisiveResult.CHAPTER_CLEAR, DecisiveResult.LEAVE):
            return 1

    # 4. 触发器调度主循环 (持续挂机, 直到 stop_event)
    if daily.weekly_chapters and isinstance(args.config, str):
        from autowsgr.scheduler.daily_plan import _FunctionRunner
        from autowsgr.scheduler.triggers import TimerTrigger
        from autowsgr.scheduler.weekly import tick

        ledger = Path(args.config).resolve().with_suffix('.weekly.sqlite3')
        scheduler.register_trigger(
            TimerTrigger(
                name='章节周常',
                priority=100,
                interval=600,
                task_factory=lambda c: _FunctionRunner(lambda: tick(c, ledger), name='章节周常'),
            )
        )
    if daily.auto_decisive and dc is not None and isinstance(dc.disk_free_slots, int):
        from autowsgr.scheduler.daily_plan import _FunctionRunner
        from autowsgr.scheduler.triggers import TimerTrigger

        def revisit() -> None:
            result = DecisiveController(ctx, dc, scheduler=scheduler).run_for_times(
                dc.decisive_rounds
            )
            if not result or result[-1] not in (DecisiveResult.CHAPTER_CLEAR, DecisiveResult.LEAVE):
                ctx.stop_event.set()

        scheduler.register_trigger(
            TimerTrigger(
                name='决战磁盘',
                priority=110,
                interval=21600,
                delay_first=True,
                task_factory=lambda _: _FunctionRunner(revisit, name='决战磁盘'),
            )
        )
    scheduler.run_daily()
    if session and session.read()[0] != 'idle':
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
