"""启动游戏、等待登录、恢复到主页面并清理浮层。

``ensure_game_ready(ctx, app)`` 接受游戏渠道或包名。冷启动和恢复都会等待游戏
离开「点击进入」画面后再导航，已运行的应用无法恢复时再强制重启一次。
"""

from __future__ import annotations

import time
from datetime import date
from typing import TYPE_CHECKING, Literal

from autowsgr.infra.logger import get_logger
from autowsgr.ops.navigate import goto_page
from autowsgr.types import GameAPP, PageName
from autowsgr.ui.main_page import MainPage
from autowsgr.ui.page import get_current_page
from autowsgr.ui.start_screen_page import StartScreenPage
from autowsgr.ui.utils import NavigationError, wait_for_page


if TYPE_CHECKING:
    from autowsgr.context import GameContext
    from autowsgr.emulator import AndroidController

_log = get_logger('ops.startup')

# ═══════════════════════════════════════════════════════════════════════════════
# 常量
# ═══════════════════════════════════════════════════════════════════════════════

_GAME_PACKAGE_OFFICIAL = GameAPP.official.package_name
"""官服包名，作为默认值使用。"""

_STARTUP_TIMEOUT: float = 120.0
"""等待游戏加载完成的最大时间 (秒)。"""

_STARTUP_POLL_INTERVAL: float = 1.0
"""加载等待轮询间隔 (秒)。"""

_OVERLAY_DISMISS_TIMEOUT: float = 10.0
"""等待浮层出现并消除的超时 (秒)。"""

_OVERLAY_DISMISS_DELAY: float = 1.0
"""消除浮层后的等待时间 (秒)。"""

_OVERLAY_DISMISS_MAX: int = 5
"""每日浮层消除的最大尝试次数 (新闻 → 签到 → 确认 → 二次确认 → 兜底)。"""

_OVERLAY_DISMISS_WAIT: float = 1.5
"""消除每个浮层后的等待时间 (秒) — 弹窗按顺序逐个出现, 需要间隔等待。"""

_OVERLAY_CONFIRM_TIMEOUT: float = 3.0
"""确认弹窗兜底的最大等待时限 (秒) — 用于检测不到浮层签名但存在确认按钮的弹窗。"""

_RECOVERY_TO_MAIN_TIMEOUT: float = 20.0
"""页面异常恢复时，尝试回到主界面的超时 (秒)。"""


# ═══════════════════════════════════════════════════════════════════════════════
# 游戏状态检测
# ═══════════════════════════════════════════════════════════════════════════════


def is_game_running(ctrl: AndroidController, package: str = _GAME_PACKAGE_OFFICIAL) -> bool:
    """检查游戏进程是否存在。

    Parameters
    ----------
    ctrl:
        Android 设备控制器。
    package:
        游戏包名，默认为官服 ``com.huanmeng.zhanjian2``。

    Returns
    -------
    bool
        ``True`` 表示游戏进程存在（但不保证处于可操作的页面状态）。
    """
    running = ctrl.is_app_running(package)
    _log.debug('[Startup] 游戏运行状态: {}', '运行中' if running else '未运行')
    return running


def is_on_main_page(ctrl: AndroidController) -> bool:
    """截图并检测当前是否在主页面。

    Parameters
    ----------
    ctrl:
        Android 设备控制器。

    Returns
    -------
    bool
        ``True`` 表示当前在主页面。
    """
    screen = ctrl.screenshot()
    result = MainPage.is_current_page(screen)
    _log.debug('[Startup] 主页面检测: {}', '是' if result else '否')
    return bool(result)


def _wait_for_screen(
    ctrl: AndroidController,
    deadline: float,
    *,
    allow_start_screen: bool,
    interval: float = _STARTUP_POLL_INTERVAL,
) -> Literal['title', 'game'] | None:
    """用同一帧区分启动页与游戏页，避免在两次截图之间错过状态变化。"""
    while time.monotonic() < deadline:
        screen = ctrl.screenshot()
        if StartScreenPage.is_current_page(screen):
            # 即使宽松的游戏页签名也命中，仍在启动页就不能算登录成功。
            if allow_start_screen:
                return 'title'
        elif get_current_page(screen) is not None:
            return 'game'
        time.sleep(min(interval, max(0.0, deadline - time.monotonic())))
    return None


def wait_for_game_ui(
    ctrl: AndroidController,
    *,
    timeout: float = _STARTUP_TIMEOUT,
    interval: float = _STARTUP_POLL_INTERVAL,
    allow_start_screen: bool = True,
) -> bool:
    """轮询启动画面或已注册的游戏页面，超时返回 False。点击进入后应排除启动画面。"""
    return (
        _wait_for_screen(
            ctrl,
            time.monotonic() + timeout,
            interval=interval,
            allow_start_screen=allow_start_screen,
        )
        is not None
    )


def _wait_for_login(ctrl: AndroidController, deadline: float) -> bool:
    """等待游戏内页面，返回是否经过登录。加载和登录共用调用方的截止时间。"""
    screen = _wait_for_screen(ctrl, deadline, allow_start_screen=True)
    if screen == 'game':
        return False
    if screen is None:
        raise TimeoutError('游戏启动超时，未检测到任何已知页面')
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('识别到启动画面时等待时间已耗尽，未点击进入')
    _log.debug('[Startup] 检测到启动画面，剩余登录时间 {:.1f}s', remaining)
    StartScreenPage(ctrl).click_enter(deadline=deadline)
    if _wait_for_screen(ctrl, deadline, allow_start_screen=False) is None:
        raise TimeoutError('点击启动画面后超时，未进入游戏')
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# 启动流程
# ═══════════════════════════════════════════════════════════════════════════════


def start_game(
    ctrl: AndroidController,
    package: str = _GAME_PACKAGE_OFFICIAL,
    *,
    startup_timeout: float = _STARTUP_TIMEOUT,
) -> None:
    """冷启动游戏，直到进入可识别的游戏页面（可能含登录浮层）。

    流程::

        启动 App → 等待加载 → 若在启动画面则点击进入 → 等待游戏页面

    需要消除登录浮层并确认主页面时，使用 :func:`ensure_game_ready`。

    Parameters
    ----------
    ctrl:
        Android 设备控制器。
    package:
        游戏包名，默认官服。
    startup_timeout:
        启动 App 后等待启动画面及点击进入后的总等待预算 (秒)。

    Raises
    ------
    TimeoutError
        超时后游戏未进入可识别状态。
    """
    _log.info('[Startup] 启动游戏 (package={})', package)
    ctrl.start_app(package)
    _wait_for_login(ctrl, time.monotonic() + startup_timeout)
    _log.info('[Startup] 游戏加载完成')


def restart_game(
    ctrl: AndroidController,
    package: str = _GAME_PACKAGE_OFFICIAL,
    *,
    startup_timeout: float = _STARTUP_TIMEOUT,
) -> None:
    """强制重启游戏（先 force-stop，再冷启动）。

    Parameters
    ----------
    ctrl:
        Android 设备控制器。
    package:
        游戏包名。
    startup_timeout:
        冷启动等待超时 (秒)。
    """
    _log.info('[Startup] 强制重启游戏')
    ctrl.stop_app(package)
    time.sleep(2.0)
    start_game(ctrl, package, startup_timeout=startup_timeout)


def handle_daily_overlays(ctx: GameContext, *, force: bool = False) -> bool:
    """每日首次主页面浮层处理 (新闻公告 → 每日签到 → 活动预约)。

    当天已处理过时跳过检测并返回 False。实际检查过则返回 True。
    重新登录时使用 ``force=True``，处理同一天再次出现的浮层。

    触发时机 (启动 / 任务执行前 / 挂机等待) 均可安全调用:
    - 登录后弹出「新闻公告」→ 勾选「不再显示」+ 点左上角 X
    - 接着弹出「每日签到」→ 点领取 + 确认操作
    - 可能再弹出「活动预约」→ 点关闭 + 二次确认

    按弹窗出现顺序逐个消除, 最多尝试 :data:`_OVERLAY_DISMISS_MAX` 次,
    直到画面干净或无浮层可关为止。
    """
    today = date.today()  # noqa: DTZ011  # 本地墙上时钟 (游戏 0 点刷新)
    if not force and ctx.daily_overlay_date == today:
        return False

    # 同一天重新登录后若清理失败，保留下一次重试的机会。
    ctx.daily_overlay_date = None
    page = MainPage(ctx)
    for attempt in range(_OVERLAY_DISMISS_MAX):
        # ① 已知浮层 (新闻 / 签到 / 预约) 直接消除
        if page.dismiss_current_overlay():
            _log.info(
                '[Startup] 主页面浮层已消除 ({}/{})',
                attempt + 1,
                _OVERLAY_DISMISS_MAX,
            )
            time.sleep(_OVERLAY_DISMISS_WAIT)
            continue

        # ② 确认弹窗兜底: 检测不到浮层签名, 但可能有「确认」按钮
        #    (如签到奖励确认、二次确认) — 用确认模板轮子点掉
        from autowsgr.ui.utils import confirm_operation

        if confirm_operation(
            ctx.ctrl,
            must_confirm=False,
            timeout=_OVERLAY_CONFIRM_TIMEOUT,
        ):
            _log.info('[Startup] 确认弹窗兜底: 点击确认 ({}/{})', attempt + 1, _OVERLAY_DISMISS_MAX)
            time.sleep(_OVERLAY_DISMISS_WAIT)
            continue

        # ③ 既无浮层又无确认按钮 → 主页干净, 流程完成
        ctx.daily_overlay_date = today
        break
    return True


def go_main_page(
    ctx: GameContext, *, dismiss_overlays: bool = True, after_login: bool = False
) -> None:
    """导航到主页面。普通返回按日去重，登录后重新检查并确认浮层已消失。"""
    _log.info('[Startup] 导航到主页面')
    goto_page(ctx, PageName.MAIN, dismiss_user_info=dismiss_overlays)
    if not dismiss_overlays or not handle_daily_overlays(ctx, force=after_login):
        return
    try:
        wait_for_page(
            ctx.ctrl,
            lambda screen: (
                MainPage.is_base_page(screen) and MainPage.detect_overlay(screen) is None
            ),
            timeout=_OVERLAY_DISMISS_TIMEOUT,
            interval=_OVERLAY_DISMISS_DELAY,
            target=PageName.MAIN,
        )
    except NavigationError:
        ctx.daily_overlay_date = None
        raise


def recover_to_main_or_restart(
    ctx: GameContext,
    app: GameAPP | str = GameAPP.official,
    *,
    timeout: float = _RECOVERY_TO_MAIN_TIMEOUT,
    startup_timeout: float = _STARTUP_TIMEOUT,
    dismiss_overlays: bool = True,
) -> None:
    """限时恢复并回到主页面。失败后只重启一次，重启使用独立的冷启动预算。"""
    ctrl = ctx.ctrl
    package = app.package_name if isinstance(app, GameAPP) else app
    deadline = time.monotonic() + timeout
    after_login = False
    while time.monotonic() < deadline:
        try:
            # 重新导航时可能已经离开标题页，仍需处理本次登录产生的浮层。
            if _wait_for_login(ctrl, deadline):
                after_login = True
            go_main_page(ctx, dismiss_overlays=dismiss_overlays, after_login=after_login)
        except TimeoutError as exc:
            _log.warning('[Startup] 恢复时登录超时: {}', exc)
            break
        except NavigationError as exc:
            _log.debug('[Startup] 恢复主页面失败，继续重试: {}', exc)
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
        else:
            return

    _log.warning('[Startup] 页面恢复超时，执行强制重启游戏')
    restart_game(ctrl, package, startup_timeout=startup_timeout)
    go_main_page(ctx, dismiss_overlays=dismiss_overlays, after_login=True)


def ensure_game_ready(
    ctx: GameContext,
    app: GameAPP | str = GameAPP.official,
    *,
    startup_timeout: float = _STARTUP_TIMEOUT,
    dismiss_overlays: bool = True,
) -> None:
    """确保游戏已启动并位于主页面，默认清除登录浮层。

    这是最常用的顶层入口，适合脚本开头调用：

    - 游戏未运行 → 冷启动
    - 游戏已运行 → 处理启动页或恢复页面，再导航到主页面

    Parameters
    ----------
    ctx:
        游戏上下文。
    app:
        游戏渠道服 (``GameAPP`` 枚举) 或 Android 包名字符串。
        默认官服。
    startup_timeout:
        冷启动等待超时 (秒)。
    dismiss_overlays:
        是否消除登录浮层，默认 ``True``。

    Examples
    --------
    ::

        from autowsgr.scheduler import launch

        ctx = launch("user_settings.yaml")
        # 游戏已在主页面
    """
    ctrl = ctx.ctrl
    package = app.package_name if isinstance(app, GameAPP) else app
    _log.info('[Startup] 确保游戏就绪 (package={})', package)

    if not is_game_running(ctrl, package):
        _log.info('[Startup] 游戏未运行，正在启动…')
        start_game(ctrl, package, startup_timeout=startup_timeout)
        go_main_page(ctx, dismiss_overlays=dismiss_overlays, after_login=True)
    else:
        recover_to_main_or_restart(
            ctx, package, startup_timeout=startup_timeout, dismiss_overlays=dismiss_overlays
        )
    _log.info('[Startup] 游戏就绪')
