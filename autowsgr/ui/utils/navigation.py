"""UI 截图-判断-等待 工具函数。

从 ``autowsgr.ui.page`` 迁移而来，提供:

- **NavigationError** — 导航验证失败异常
- **NavConfig / DEFAULT_NAV_CONFIG** — 导航操作参数
- **wait_for_page / wait_leave_page** — 底层截图轮询
- **click_and_wait_for_page / click_and_wait_leave_page** — 带重试的一步导航
- **confirm_operation** — 确认弹窗点击
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from autowsgr.infra.logger import get_logger
from autowsgr.vision import ImageChecker


if TYPE_CHECKING:
    from collections.abc import Callable
    from threading import Event

    import numpy as np

    from autowsgr.emulator import AndroidController
    from autowsgr.emulator.frame import CapturedFrame
    from autowsgr.vision import PageMatch


_log = get_logger('ui')

# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------


class NavigationError(Exception):
    """页面导航验证失败 - 超时未到达目标页面，或重试耗尽。"""

    def __init__(self, msg: str = '', screen: np.ndarray | None = None) -> None:
        if screen is not None:
            from autowsgr.infra.logger import save_image

            save_image(screen, tag='NavError')
        super().__init__(msg)


class NavigationClickTimeoutError(NavigationError):
    """单步点击已经复核或耗尽次数，跨页导航不能从原页再发起同一动作。"""


# ---------------------------------------------------------------------------
# 导航配置
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NavConfig:
    """导航操作参数配置。

    Attributes
    ----------
    max_retries:
        点击重试最大次数 (含首次)。
    retry_delay:
        每轮到达超时后，复核页面再点击前的等待 (秒)。
    timeout:
        每轮验证的超时 (秒)。
    interval:
        验证循环中两次截图的间隔 (秒)。
    handle_overlays:
        是否自动处理游戏浮层 (新闻公告等)。
    """

    max_retries: int = 2
    retry_delay: float = 1.0
    timeout: float = 5.0
    interval: float = 0.5
    handle_overlays: bool = True


DEFAULT_NAV_CONFIG = NavConfig()


# ---------------------------------------------------------------------------
# 底层验证
# ---------------------------------------------------------------------------


def check_stop(stop_event: Event | None) -> None:
    """在下一次截屏或触摸前响应任务停止请求。"""
    if stop_event is not None and stop_event.is_set():
        raise InterruptedError('收到停止请求')


def wait_for_page(
    ctrl: AndroidController,
    checker: Callable[[np.ndarray], bool | PageMatch],
    *,
    timeout: float = DEFAULT_NAV_CONFIG.timeout,
    interval: float = DEFAULT_NAV_CONFIG.interval,
    handle_overlays: bool = True,
    source: str = '',
    target: str = '',
    candidates: set[str] | None = None,
    stop_event: Event | None = None,
    timeout_error: type[Exception] = NavigationError,
) -> np.ndarray:
    """反复截图，直到 ``checker`` 返回 ``True``。

    Parameters
    ----------
    stop_event:
        停止信号。可打断截图间隔，在下一次截图前检查。
    timeout_error:
        超时异常类型。自定义时保留原始 NavigationError 异常链和截图。
    candidates:
        当前页识别的候选页面名集合 (来自 UIStack), 收缩轮询日志中
        全量识别的搜索空间;``None`` 时全量识别。

    Raises
    ------
    InterruptedError
        收到停止请求。
    NavigationError
        超时仍未匹配。传入 timeout_error 时改用该异常报告超时。
    """
    return _wait_for_arrival(
        ctrl,
        checker,
        config=NavConfig(timeout=timeout, interval=interval, handle_overlays=handle_overlays),
        source=source,
        target=target,
        candidates=candidates,
        stop_event=stop_event,
        timeout_error=timeout_error,
    )


def _pause(seconds: float, stop_event: Event | None) -> None:
    if stop_event is None:
        time.sleep(seconds)
    else:
        stop_event.wait(seconds)
        check_stop(stop_event)


def has_blocking_dialog(screen: np.ndarray) -> bool:
    """底页特征可能透过弹窗可见，不能据此重复点击。"""
    from autowsgr.image_resources import Templates

    return ImageChecker.template_exists(
        screen, [*Templates.Error.network_and_login(), *Templates.Confirm.all()]
    )


def _wait_for_arrival(
    ctrl: AndroidController,
    checker: Callable[[np.ndarray], bool | PageMatch],
    *,
    config: NavConfig,
    source: str,
    target: str,
    candidates: set[str] | None,
    stop_event: Event | None,
    timeout_error: type[Exception],
    click_coord: tuple[float, float] | None = None,
    retry_if: Callable[[np.ndarray], bool | PageMatch] | None = None,
    before_click: CapturedFrame | None = None,
) -> np.ndarray:
    """共用到达验证。只有最后一次失败才保存截图并转换超时异常。"""
    from autowsgr.ui.page import get_current_page

    route = f'{source or "?"} -> {target or "?"}'
    shots = 0
    clicks = 0
    while True:
        check_stop(stop_event)
        started = time.monotonic()
        if click_coord is not None:
            ctrl.click(*click_coord)
            clicks += 1

        deadline = time.monotonic() + config.timeout
        _log.debug('[UI] 等待到达: {} (超时 {:.1f}s)', route, config.timeout)
        while True:
            check_stop(stop_event)
            screen = ctrl.screenshot()
            check_stop(stop_event)
            shots += 1
            if checker(screen):
                _log.debug('[UI] 已到达: {} (第 {} 次截图)', route, shots)
                return screen

            current = get_current_page(screen, candidates=candidates)
            _log.debug('[UI] 等待 #{}: {}, 当前={}', shots, route, current or '未知')
            if time.monotonic() >= deadline:
                break
            _pause(config.interval, stop_event)

        if before_click is None or retry_if is None or clicks >= config.max_retries:
            break

        # 网络恢复时，最初的点击可能刚刚生效。必须先看目标，再确认原按钮仍可点。
        _pause(config.retry_delay, stop_event)
        frame = ctrl.capture_frame()
        check_stop(stop_event)
        if frame.captured_at < started or not frame.is_newer_than(before_click, allow_static=True):
            _log.warning('[UI] 复核仍是点击前的缓存帧，取消重试: {}', route)
            break
        shots += 1
        screen = frame.image
        if checker(screen):
            _log.debug('[UI] 重试前已到达: {}', route)
            return screen
        if (
            frame.stream_id != before_click.stream_id
            or not retry_if(screen)
            or has_blocking_dialog(screen)
        ):
            current = get_current_page(screen, candidates=candidates)
            _log.warning('[UI] 无法确认仍可点击，取消重试: {}', route)
            break
        before_click = frame
        _log.warning('[UI] 点击未生效，重试 {}/{}: {}', clicks + 1, config.max_retries, route)

    check_stop(stop_event)
    msg = f'等待超时: {route}, {shots} 次截图后仍未到达, 当前: {current or "未知"}'
    _log.error('[UI] {}', msg)
    error_type = NavigationClickTimeoutError if retry_if is not None else NavigationError
    error = error_type(msg, screen=screen)
    if timeout_error is NavigationError:
        raise error
    raise timeout_error(msg) from error


def wait_leave_page(
    ctrl: AndroidController,
    checker: Callable[[np.ndarray], bool | PageMatch],
    *,
    timeout: float = DEFAULT_NAV_CONFIG.timeout,
    interval: float = DEFAULT_NAV_CONFIG.interval,
    handle_overlays: bool = True,  # noqa: ARG001
    source: str = '',
    target: str = '',
    candidates: set[str] | None = None,
    probe: bool = False,
) -> np.ndarray | None:
    """反复截图，直到 ``checker`` 返回 ``False`` (已离开)。

    目标页面签名未采集时的降级方案。优先使用 :func:`wait_for_page`。

    Parameters
    ----------
    candidates:
        当前页识别的候选页面名集合 (来自 UIStack), 收缩轮询日志中
        全量识别的搜索空间;``None`` 时全量识别。
    probe:
        探测模式 — 超时是**预期结果之一** (如战役次数用尽的出征探测)。
        超时不抛异常、不保存 NavError 截图，返回 ``None`` 交由调用方判定；
        超时日志降为 debug，避免预期分支污染错误记录。

    Returns
    -------
    np.ndarray | None
        到达新页面时返回该帧;``probe=True`` 且超时时返回 ``None``。

    Raises
    ------
    NavigationError
        超时仍在原页面 (仅 ``probe=False`` 时)。
    """
    from autowsgr.ui.page import get_current_page

    deadline = time.monotonic() + timeout
    attempt = 0
    _log.debug('[UI] 等待离开: {} -> {} (超时 {:.1f}s)', source or '?', target or '?', timeout)

    while True:
        attempt += 1
        screen = ctrl.screenshot()

        if not checker(screen):
            current = get_current_page(screen, candidates=candidates)
            _log.debug(
                '[UI] 已离开: {} -> {} (第 {} 次截图, 到达={})',
                source or '?',
                target or '?',
                attempt,
                current or '未知',
            )
            return screen

        _log.debug('[UI] 等待离开 #{}: 仍在 {}', attempt, source or '?')

        if time.monotonic() >= deadline:
            if probe:
                _log.debug(
                    '[UI] 离开超时 (探测): {} -> {} ({} 次截图后仍在 {})',
                    source or '?',
                    target or '?',
                    attempt,
                    source or '?',
                )
                return None
            msg = (
                f'离开超时: {source or "?"} -> {target or "?"}, '
                f'{attempt} 次截图后仍在 {source or "?"}'
            )
            _log.error('[UI] {}', msg)
            raise NavigationError(msg, screen=screen)

        time.sleep(interval)


# ---------------------------------------------------------------------------
# 带重试的一步导航 - 推荐 API
# ---------------------------------------------------------------------------


def click_and_wait_for_page(
    ctrl: AndroidController,
    click_coord: tuple[float, float],
    checker: Callable[[np.ndarray], bool | PageMatch],
    *,
    source: str = '',
    target: str = '',
    config: NavConfig = DEFAULT_NAV_CONFIG,
    retry_if: Callable[[np.ndarray], bool | PageMatch] | None = None,
    verify_before_click: bool = False,
    candidates: set[str] | None = None,
    stop_event: Event | None = None,
    timeout_error: type[Exception] = NavigationError,
) -> np.ndarray:
    """点击并验证到达。仅在有明确的重试条件时才允许补点。

    Parameters
    ----------
    retry_if:
        每轮超时后等待 ``config.retry_delay`` 秒，重新取帧。若目标未到达，
        仅在此函数确认原操作仍可执行时才重试，含首次共至多
        ``config.max_retries`` 次。默认只点一次，避免重复提交确认类操作。
    verify_before_click:
        首次点击前也核对目标和 ``retry_if``。适用于切换难度等可能反转状态的操作。
    stop_event:
        停止信号。可中断轮询及重试间隔，在下一次截图和点击前检查。
    timeout_error:
        最终超时异常类型，保留 NavigationError 异常链和截图。

    Raises
    ------
    ValueError
        开启首次点击复核时未提供 ``retry_if``。
    InterruptedError
        收到停止请求。
    NavigationError
        首次点击前未确认操作条件，或点击后未到达目标页面。仅超时会转换为 timeout_error。

    """
    # 保存点击前的帧序号和视频流，以便在重连、换屏或画面未更新时阻止补点。
    before_click = None
    if verify_before_click and retry_if is None:
        raise ValueError('首次点击前复核需要提供 retry_if')
    if retry_if is not None and (verify_before_click or config.max_retries > 1):
        check_stop(stop_event)
        before_click = ctrl.capture_frame()
        check_stop(stop_event)
        if verify_before_click:
            screen = before_click.image
            if checker(screen):
                return screen
            if not retry_if(screen) or has_blocking_dialog(screen):
                raise NavigationError(f'点击前未确认操作条件: {source} -> {target}', screen=screen)

    return _wait_for_arrival(
        ctrl,
        checker,
        config=config,
        click_coord=click_coord,
        retry_if=retry_if,
        before_click=before_click,
        source=source,
        target=target,
        candidates=candidates,
        stop_event=stop_event,
        timeout_error=timeout_error,
    )


# ---------------------------------------------------------------------------
# 确认弹窗操作 (Legacy confirm_operation 风格)
# ---------------------------------------------------------------------------


def confirm_operation(
    ctrl: AndroidController,
    *,
    must_confirm: bool = False,
    delay: float = 0.5,
    confidence: float = 0.9,
    timeout: float = 0.0,
) -> bool:
    """等待并点击弹出在屏幕中央的各种确认按钮。

    与 Legacy ``Timer.confirm_operation`` 行为一致:
    在 *timeout* 时限内反复截图寻找任意确认按钮模板，
    找到后精确重定位并点击。

    Parameters
    ----------
    ctrl:
        Android 设备控制器实例。
    must_confirm:
        为 ``True`` 时，超时未找到确认按钮则抛出异常。
    delay:
        点击确认按钮后的睡眠延时 (秒)。
    confidence:
        模板匹配置信度阈值。
    timeout:
        等待确认弹窗出现的最大时限 (秒); <=0 仅检查当前帧。

    Returns
    -------
    bool
        ``True`` 为找到并点击了确认按钮，``False`` 为未找到。

    Raises
    ------
    NavigationError
        *must_confirm* 为 ``True`` 且超时仍未找到确认按钮。
    """
    from autowsgr.image_resources import Templates

    confirm_templates = Templates.Confirm.all()
    deadline = time.monotonic() + max(timeout, 0)

    while True:
        screen = ctrl.screenshot()
        detail = ImageChecker.find_any(
            screen,
            confirm_templates,
            confidence=confidence,
        )
        if detail is not None:
            # 精确重定位 (Legacy 二次匹配风格)
            screen2 = ctrl.screenshot()
            detail2 = ImageChecker.find_any(
                screen2,
                confirm_templates,
                confidence=confidence,
            )
            if detail2 is not None:
                detail = detail2
            ctrl.click(*detail.center)
            _log.info(
                "[UI] 确认操作: 点击 '{}' ({:.4f}, {:.4f})",
                detail.template_name,
                *detail.center,
            )
            time.sleep(delay)
            return True

        if time.monotonic() >= deadline:
            break
        time.sleep(0.3)

    if must_confirm:
        raise NavigationError('确认操作超时: 未找到确认按钮', screen=ctrl.screenshot())
    return False


def click_and_wait_leave_page(
    ctrl: AndroidController,
    click_coord: tuple[float, float],
    checker: Callable[[np.ndarray], bool | PageMatch],
    *,
    source: str = '',
    target: str = '',
    config: NavConfig = DEFAULT_NAV_CONFIG,
    candidates: set[str] | None = None,
) -> np.ndarray:
    """点击 + 等待离开当前页面，内置重试。

    目标页面签名未采集时的降级版本。
    优先使用 :func:`click_and_wait_for_page`。

    Raises
    ------
    NavigationError
        所有重试均超时。
    """
    last_err: NavigationError | None = None

    for attempt in range(1, config.max_retries + 1):
        if attempt > 1:
            _log.warning(
                '[UI] 离开重试 {}/{}: {} -> {} (等 {:.1f}s)',
                attempt,
                config.max_retries,
                source or '?',
                target or '?',
                config.retry_delay,
            )
            time.sleep(config.retry_delay)

        ctrl.click(*click_coord)

        try:
            screen = wait_leave_page(
                ctrl,
                checker,
                timeout=config.timeout,
                interval=config.interval,
                handle_overlays=config.handle_overlays,
                source=source,
                target=target,
                candidates=candidates,
            )
        except NavigationError as e:
            last_err = e
            _log.warning(
                '[UI] 点击后离开超时 ({}/{}): {} -> {}',
                attempt,
                config.max_retries,
                source or '?',
                target or '?',
            )

        else:
            assert screen is not None  # probe=False 时超时会抛出 NavigationError
            return screen

    raise NavigationError(
        f'离开失败 (已重试 {config.max_retries} 次): {source or "?"} -> {target or "?"}',
        screen=ctrl.screenshot(),
    ) from last_err
