"""游戏启动、登录等待和每日浮层处理的无设备单元测试。"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, call

import numpy as np
import pytest

import autowsgr.ui.utils as ui_utils
from autowsgr.context import GameContext
from autowsgr.emulator import AndroidController
from autowsgr.image_resources import Templates
from autowsgr.ops import startup
from autowsgr.types import PageName
from autowsgr.ui.start_screen_page import CLICK_ENTER, PAGE_SIGNATURE


_TODAY = date(2026, 8, 8)


def _make_ctx(*, handled_on: date | None = None) -> MagicMock:
    """构造浮层处理所需的最小游戏上下文。"""
    return MagicMock(
        spec=GameContext, ctrl=MagicMock(spec=AndroidController), daily_overlay_date=handled_on
    )


def _freeze_today(monkeypatch: pytest.MonkeyPatch) -> None:
    """固定游戏使用的本地日期，避免测试受真实日期变化影响。"""
    date_type = MagicMock()
    date_type.today.return_value = _TODAY
    monkeypatch.setattr(startup, 'date', date_type)


@pytest.fixture
def startup_clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """让轮询只推进虚拟时间，不执行真实等待。"""
    now = [0.0]
    monkeypatch.setattr(startup.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(startup.time, 'sleep', lambda seconds: now.__setitem__(0, now[0] + seconds))
    return now


def _mock_pages(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """用可读状态替代像素图，保留启动函数本身的状态转换与轮询。"""
    title = MagicMock()
    title.is_current_page.side_effect = lambda screen: screen == 'title'
    monkeypatch.setattr(startup, 'StartScreenPage', title)
    monkeypatch.setattr(
        startup,
        'get_current_page',
        {'main': PageName.MAIN, 'news': PageName.MAIN, 'map': PageName.MAP}.get,
    )
    return title


@pytest.mark.parametrize('screen', ['title', 'main', 'news', 'map'])
def test_wait_for_game_ui_accepts_title_and_known_game_pages(
    monkeypatch: pytest.MonkeyPatch,
    screen: str,
) -> None:
    """主页面、主页面浮层和其他已注册页面都可结束初始加载等待。"""
    _mock_pages(monkeypatch)
    ctrl = MagicMock()
    ctrl.screenshot.return_value = screen

    assert startup.wait_for_game_ui(ctrl)
    ctrl.screenshot.assert_called_once()


@pytest.mark.usefixtures('startup_clock')
def test_wait_after_enter_does_not_accept_title_or_try_game_page_signatures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """点击后仍停留在标题页时，即使其他识别器宽松命中也不能报登录成功。"""
    _mock_pages(monkeypatch)
    registered_page = MagicMock(return_value=PageName.MAP)
    monkeypatch.setattr(startup, 'get_current_page', registered_page)
    ctrl = MagicMock()
    ctrl.screenshot.return_value = 'title'

    assert not startup.wait_for_game_ui(ctrl, timeout=2.0, interval=1.0, allow_start_screen=False)
    assert ctrl.screenshot.call_count == 2
    registered_page.assert_not_called()


@pytest.mark.usefixtures('startup_clock')
def test_start_game_waits_through_title_and_loading_after_enter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """一次点击后需要等到游戏页面，标题页和加载背景都不能提前结束。"""
    title = _mock_pages(monkeypatch)
    ctrl = MagicMock()
    ctrl.screenshot.side_effect = ['title', 'title', 'title', 'loading', 'news']

    startup.start_game(ctrl, 'test.package')

    ctrl.start_app.assert_called_once_with('test.package')
    title.return_value.click_enter.assert_called_once()
    assert ctrl.screenshot.call_count == 5


@pytest.mark.usefixtures('startup_clock')
def test_start_game_times_out_when_enter_does_not_leave_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """进入按钮无效时必须抛出超时，而不是把原来的标题页当成成功。"""
    title = _mock_pages(monkeypatch)
    ctrl = MagicMock()
    ctrl.screenshot.return_value = 'title'

    with pytest.raises(TimeoutError, match='点击启动画面后超时'):
        startup.start_game(ctrl)

    title.return_value.click_enter.assert_called_once()


@pytest.mark.parametrize('already_running', [False, True])
def test_login_can_take_more_than_thirty_seconds(
    monkeypatch: pytest.MonkeyPatch,
    startup_clock: list[float],
    *,
    already_running: bool,
) -> None:
    """正常登录加载耗时超过 30 秒时，冷启动和运行中登录均遵守显式指定的等待时间。"""
    title = _mock_pages(monkeypatch)
    title.return_value.click_enter.side_effect = lambda **_: startup.time.sleep(2.0)
    ctrl = MagicMock()

    def screenshot() -> str:
        if not title.return_value.click_enter.called:
            return 'title'
        return 'main' if startup_clock[0] >= 45.0 else 'loading'

    ctrl.screenshot.side_effect = screenshot
    if already_running:
        monkeypatch.setattr(startup, 'go_main_page', MagicMock())
        ctx = _make_ctx()
        ctx.ctrl = ctrl
        startup.recover_to_main_or_restart(ctx, timeout=60.0)
    else:
        startup.start_game(ctrl, startup_timeout=60.0)

    title.return_value.click_enter.assert_called_once()
    assert startup_clock[0] == 45.0


def test_cold_start_shares_total_timeout_between_loading_and_entering(
    monkeypatch: pytest.MonkeyPatch,
    startup_clock: list[float],
) -> None:
    """启动画面加载和点击后等待共用预算，点击后的稳定等待也计入总时长。"""
    title = _mock_pages(monkeypatch)
    title.return_value.click_enter.side_effect = lambda **_: startup.time.sleep(2.0)
    ctrl = MagicMock()

    def screenshot() -> str:
        if startup_clock[0] < 10.0 or title.return_value.click_enter.called:
            return 'loading'
        return 'title'

    ctrl.screenshot.side_effect = screenshot

    with pytest.raises(TimeoutError, match='点击启动画面后超时'):
        startup.start_game(ctrl, startup_timeout=20.0)

    title.return_value.click_enter.assert_called_once()
    assert startup_clock[0] == 20.0


def test_start_game_accepts_existing_game_page_without_clicking_enter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """应用直接恢复游戏页面时不点标题页坐标。"""
    title = _mock_pages(monkeypatch)
    ctrl = MagicMock()
    ctrl.screenshot.return_value = 'main'

    startup.start_game(ctrl)

    title.return_value.click_enter.assert_not_called()


@pytest.mark.usefixtures('startup_clock')
def test_late_title_frame_does_not_trigger_a_click_after_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    title = _mock_pages(monkeypatch)
    ctrl = MagicMock()

    def slow_capture() -> str:
        startup.time.sleep(2.0)
        return 'title'

    ctrl.screenshot.side_effect = slow_capture
    with pytest.raises(TimeoutError, match='未点击进入'):
        startup.start_game(ctrl, startup_timeout=1.0)

    title.return_value.click_enter.assert_not_called()


@pytest.mark.usefixtures('startup_clock')
def test_restart_game_stops_then_enters_and_waits_for_game_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """异常恢复使用的强制重启走同一套登录等待，仍需离开启动页才完成。"""
    title = _mock_pages(monkeypatch)
    ctrl = MagicMock()
    ctrl.screenshot.side_effect = ['title', 'title', 'title', 'main']

    startup.restart_game(ctrl, 'test.package')

    assert ctrl.method_calls[:2] == [call.stop_app('test.package'), call.start_app('test.package')]
    title.return_value.click_enter.assert_called_once()
    assert ctrl.screenshot.call_count == 4


def test_handle_daily_overlays_skips_after_today_is_handled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """当天已经处理过时，不再创建页面控制器或截图。"""
    _freeze_today(monkeypatch)
    page_type = MagicMock()
    monkeypatch.setattr(startup, 'MainPage', page_type)
    ctx = _make_ctx(handled_on=_TODAY)

    startup.handle_daily_overlays(ctx)

    page_type.assert_not_called()


def test_startup_can_handle_overlays_again_on_same_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """游戏重新登录后仍会处理浮层，不受调度器当天已经处理过的标记影响。"""
    _freeze_today(monkeypatch)
    page = MagicMock()
    page.dismiss_current_overlay.return_value = False
    monkeypatch.setattr(startup, 'MainPage', MagicMock(return_value=page))
    monkeypatch.setattr(ui_utils, 'confirm_operation', MagicMock(return_value=False))
    ctx = _make_ctx(handled_on=_TODAY)

    startup.handle_daily_overlays(ctx, force=True)

    page.dismiss_current_overlay.assert_called_once_with()


def test_handle_daily_overlays_processes_overlay_and_confirm_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """已知浮层和无签名确认框按出现顺序处理，画面干净后结束。"""
    _freeze_today(monkeypatch)
    page = MagicMock()
    page.dismiss_current_overlay.side_effect = [True, False, False]
    monkeypatch.setattr(startup, 'MainPage', MagicMock(return_value=page))

    confirm = MagicMock(side_effect=[True, False])
    monkeypatch.setattr(ui_utils, 'confirm_operation', confirm)
    sleep = MagicMock()
    monkeypatch.setattr(startup.time, 'sleep', sleep)
    ctx = _make_ctx()

    startup.handle_daily_overlays(ctx)

    assert ctx.daily_overlay_date == _TODAY
    assert page.dismiss_current_overlay.call_count == 3
    assert confirm.call_args_list == [
        call(ctx.ctrl, must_confirm=False, timeout=startup._OVERLAY_CONFIRM_TIMEOUT),
        call(ctx.ctrl, must_confirm=False, timeout=startup._OVERLAY_CONFIRM_TIMEOUT),
    ]
    assert sleep.call_args_list == [
        call(startup._OVERLAY_DISMISS_WAIT),
        call(startup._OVERLAY_DISMISS_WAIT),
    ]


def test_handle_daily_overlays_stops_at_attempt_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """浮层持续出现时最多处理固定次数，防止异常画面导致死循环。"""
    _freeze_today(monkeypatch)
    page = MagicMock()
    page.dismiss_current_overlay.return_value = True
    monkeypatch.setattr(startup, 'MainPage', MagicMock(return_value=page))
    sleep = MagicMock()
    monkeypatch.setattr(startup.time, 'sleep', sleep)

    ctx = _make_ctx()
    startup.handle_daily_overlays(ctx)

    assert page.dismiss_current_overlay.call_count == startup._OVERLAY_DISMISS_MAX
    assert sleep.call_count == startup._OVERLAY_DISMISS_MAX
    assert ctx.daily_overlay_date is None


@pytest.mark.parametrize(
    ('dismiss_overlays', 'expected_calls'),
    [(True, 1), (False, 0)],
)
def test_go_main_page_handles_overlays_after_navigation(
    monkeypatch: pytest.MonkeyPatch,
    *,
    dismiss_overlays: bool,
    expected_calls: int,
) -> None:
    """主页面导航完成后按开关决定是否执行每日浮层处理。"""
    goto = MagicMock()
    handle = MagicMock()
    monkeypatch.setattr(startup, 'goto_page', goto)
    monkeypatch.setattr(startup, 'handle_daily_overlays', handle)
    wait = MagicMock()
    monkeypatch.setattr(startup, 'wait_for_page', wait)
    ctx = _make_ctx()

    startup.go_main_page(ctx, dismiss_overlays=dismiss_overlays)

    goto.assert_called_once_with(ctx, PageName.MAIN, dismiss_user_info=dismiss_overlays)
    assert handle.call_count == expected_calls
    assert wait.call_count == expected_calls
    if dismiss_overlays:
        handle.assert_called_once_with(ctx, force=False)


@pytest.mark.usefixtures('startup_clock')
def test_go_main_page_verifies_clean_base_after_overlay_dismissal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """导航认为已在主页面时仍须等到基础界面，不能把尚未消失的浮层当成就绪。"""
    monkeypatch.setattr(startup, 'goto_page', MagicMock())
    monkeypatch.setattr(startup, 'handle_daily_overlays', MagicMock())
    monkeypatch.setattr(startup.MainPage, 'is_base_page', lambda screen: screen != 'loading')
    monkeypatch.setattr(
        startup.MainPage, 'detect_overlay', lambda screen: 'news' if screen == 'news' else None
    )
    monkeypatch.setattr(
        'autowsgr.ui.page.get_current_page', lambda _screen, **_kwargs: PageName.MAIN
    )
    ctx = _make_ctx()
    ctx.ctrl.screenshot.side_effect = ['news', 'loading', 'main']

    startup.go_main_page(ctx)

    assert ctx.ctrl.screenshot.call_count == 3


@pytest.mark.usefixtures('startup_clock')
def test_go_main_page_rejects_overlay_that_did_not_dismiss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """处理浮层后若仍未到干净主页，启动失败且不会交付可运行任务的假就绪状态。"""
    monkeypatch.setattr(startup, 'goto_page', MagicMock())
    monkeypatch.setattr(startup, 'handle_daily_overlays', MagicMock())
    monkeypatch.setattr(startup.MainPage, 'is_base_page', lambda _screen: True)
    monkeypatch.setattr(startup.MainPage, 'detect_overlay', lambda _screen: 'news')
    monkeypatch.setattr(
        'autowsgr.ui.page.get_current_page', lambda _screen, **_kwargs: PageName.MAIN
    )
    monkeypatch.setattr('autowsgr.infra.logger.save_image', MagicMock())
    ctx = _make_ctx(handled_on=_TODAY)
    ctx.ctrl.screenshot.return_value = 'news'

    with pytest.raises(ui_utils.NavigationError, match='等待超时'):
        startup.go_main_page(ctx)

    assert ctx.daily_overlay_date is None


@pytest.mark.usefixtures('startup_clock')
def test_login_reaches_main_with_real_page_recognition(monkeypatch: pytest.MonkeyPatch) -> None:
    """用标题页特征点和主页模板组装两帧，走真实页面注册、导航和浮层检查。"""
    _freeze_today(monkeypatch)
    monkeypatch.setattr(startup, '_OVERLAY_CONFIRM_TIMEOUT', 0.0)
    title = np.zeros((540, 960, 3), dtype=np.uint8)
    for rule in PAGE_SIGNATURE.rules:
        title[int(rule.y * 540), int(rule.x * 960)] = rule.color.as_rgb_tuple()
    home = np.zeros_like(title)
    template = Templates.MainPage.MAIN.image
    h, w = template.shape[:2]
    home[200 : 200 + h, 450 : 450 + w] = template
    ctrl = MagicMock(spec=AndroidController)
    ctrl.is_app_running.return_value = True
    ctrl.screenshot.side_effect = lambda: home if ctrl.click.called else title
    ctx = GameContext(ctrl=ctrl, config=MagicMock(), ocr=None)

    startup.ensure_game_ready(ctx, 'test.package')

    ctrl.click.assert_called_once_with(*CLICK_ENTER)
    ctrl.stop_app.assert_not_called()
    ctrl.start_app.assert_not_called()
    assert ctx.current_page == PageName.MAIN
    assert ctx.daily_overlay_date == _TODAY


def test_running_game_navigates_once_without_repeating_daily_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _freeze_today(monkeypatch)
    _mock_pages(monkeypatch)
    goto = MagicMock()
    monkeypatch.setattr(startup, 'goto_page', goto)
    ctx = _make_ctx(handled_on=_TODAY)
    ctx.ctrl.is_app_running.return_value = True
    ctx.ctrl.screenshot.return_value = 'map'

    startup.ensure_game_ready(ctx, app='test.package')

    ctx.ctrl.is_app_running.assert_called_once_with('test.package')
    goto.assert_called_once_with(ctx, PageName.MAIN, dismiss_user_info=True)
    ctx.ctrl.screenshot.assert_called_once_with()
    ctx.ctrl.start_app.assert_not_called()


def test_ensure_game_ready_navigates_to_main_after_cold_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """冷启动结束后统一执行主页面导航和浮层校验。"""
    start = MagicMock()
    main = MagicMock()
    monkeypatch.setattr(startup, 'start_game', start)
    monkeypatch.setattr(startup, 'go_main_page', main)
    ctx = _make_ctx()
    ctx.ctrl.is_app_running.return_value = False

    startup.ensure_game_ready(ctx, 'test.package', startup_timeout=45.0)

    start.assert_called_once_with(ctx.ctrl, 'test.package', startup_timeout=45.0)
    main.assert_called_once_with(ctx, dismiss_overlays=True, after_login=True)


@pytest.mark.parametrize('dismiss_overlays', [True, False])
@pytest.mark.parametrize('initial', [[], ['loading']])
@pytest.mark.usefixtures('startup_clock')
def test_running_game_enters_title_once_and_rechecks_overlays_after_login(
    monkeypatch: pytest.MonkeyPatch,
    initial: list[str],
    *,
    dismiss_overlays: bool,
) -> None:
    """恢复时可能尚在加载，标题页出现后直接登录，当天已处理过的公告也可能重现。"""
    title = _mock_pages(monkeypatch)
    goto = MagicMock()
    handle = MagicMock()
    wait = MagicMock()
    monkeypatch.setattr(startup, 'goto_page', goto)
    monkeypatch.setattr(startup, 'handle_daily_overlays', handle)
    monkeypatch.setattr(startup, 'wait_for_page', wait)
    ctx = _make_ctx(handled_on=_TODAY)
    ctx.ctrl.is_app_running.return_value = True
    ctx.ctrl.screenshot.side_effect = [*initial, 'title', 'title', 'main']

    startup.ensure_game_ready(ctx, 'test.package', dismiss_overlays=dismiss_overlays)

    title.return_value.click_enter.assert_called_once_with(deadline=20.0)
    ctx.ctrl.stop_app.assert_not_called()
    goto.assert_called_once_with(ctx, PageName.MAIN, dismiss_user_info=dismiss_overlays)
    if dismiss_overlays:
        handle.assert_called_once_with(ctx, force=True)
        wait.assert_called_once()
    else:
        handle.assert_not_called()
        wait.assert_not_called()


@pytest.mark.parametrize('loading', [0.0, 2.0])
def test_stuck_title_exhausts_only_remaining_recovery_time_then_restarts_once(
    monkeypatch: pytest.MonkeyPatch, startup_clock: list[float], loading: float
) -> None:
    """标题页卡住后按恢复期限重启一次，重启后使用独立的冷启动期限。"""
    title = _mock_pages(monkeypatch)
    main = MagicMock()
    monkeypatch.setattr(startup, 'go_main_page', main)
    ctx = _make_ctx()
    ctrl = ctx.ctrl
    ctrl.is_app_running.return_value = True
    stopped_at = []
    ctrl.stop_app.side_effect = lambda _package: stopped_at.append(startup_clock[0])

    def screenshot() -> str:
        if startup_clock[0] < loading:
            return 'loading'
        if not ctrl.start_app.called or title.return_value.click_enter.call_count < 2:
            return 'title'
        return 'main'

    ctrl.screenshot.side_effect = screenshot

    startup.ensure_game_ready(ctx, 'test.package', startup_timeout=45.0)

    assert stopped_at == [20.0]
    ctrl.stop_app.assert_called_once_with('test.package')
    ctrl.start_app.assert_called_once_with('test.package')
    # force-stop 后等待两秒，再从 22 秒起算 45 秒。
    assert title.return_value.click_enter.call_args_list == [
        call(deadline=20.0),
        call(deadline=67.0),
    ]
    main.assert_called_once_with(ctx, dismiss_overlays=True, after_login=True)


def test_click_settle_and_polling_do_not_extend_recovery_timeout(
    monkeypatch: pytest.MonkeyPatch, startup_clock: list[float]
) -> None:
    """剩余时间短于点击后的默认等待时长，也要准时进入重启分支。"""
    monkeypatch.setattr(
        startup.StartScreenPage, 'is_current_page', lambda screen: screen == 'title'
    )
    monkeypatch.setattr(startup, 'get_current_page', lambda _screen: None)
    restart = MagicMock()
    main = MagicMock()
    monkeypatch.setattr(startup, 'restart_game', restart)
    monkeypatch.setattr(startup, 'go_main_page', main)
    ctx = _make_ctx()
    ctx.ctrl.screenshot.side_effect = ['loading', 'title']

    startup.recover_to_main_or_restart(ctx, 'test.package', timeout=1.25, dismiss_overlays=False)

    assert startup_clock[0] == 1.25
    ctx.ctrl.click.assert_called_once()
    restart.assert_called_once_with(ctx.ctrl, 'test.package', startup_timeout=120.0)
    main.assert_called_once_with(ctx, dismiss_overlays=False, after_login=True)


def test_recovery_fails_if_restart_also_times_out(
    monkeypatch: pytest.MonkeyPatch, startup_clock: list[float]
) -> None:
    _mock_pages(monkeypatch)
    main = MagicMock()
    monkeypatch.setattr(startup, 'go_main_page', main)
    ctx = _make_ctx()
    ctx.ctrl.screenshot.return_value = 'unknown'

    with pytest.raises(TimeoutError, match='游戏启动超时'):
        startup.recover_to_main_or_restart(ctx, 'test.package', timeout=1.5, startup_timeout=2.25)

    ctx.ctrl.stop_app.assert_called_once_with('test.package')
    ctx.ctrl.start_app.assert_called_once_with('test.package')
    assert startup_clock[0] == 1.5 + 2 + 2.25
    main.assert_not_called()


@pytest.mark.usefixtures('startup_clock')
def test_recovery_retries_navigation_before_restarting(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_pages(monkeypatch)
    goto = MagicMock(side_effect=[ui_utils.NavigationError('页面切换中'), None])
    monkeypatch.setattr(startup, 'goto_page', goto)
    ctx = _make_ctx()
    ctx.ctrl.screenshot.return_value = 'map'

    startup.recover_to_main_or_restart(ctx, 'test.package', dismiss_overlays=False)

    assert goto.call_args_list == [call(ctx, PageName.MAIN, dismiss_user_info=False)] * 2
    ctx.ctrl.stop_app.assert_not_called()


@pytest.mark.usefixtures('startup_clock')
def test_navigation_retry_after_login_still_checks_todays_overlays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """登录后首次导航暂时失败，第二次识别已是游戏内页面，也要处理登录浮层。"""
    _freeze_today(monkeypatch)
    title = _mock_pages(monkeypatch)
    goto = MagicMock(side_effect=[ui_utils.NavigationError('页面切换中'), None])
    monkeypatch.setattr(startup, 'goto_page', goto)
    page = MagicMock()
    page.dismiss_current_overlay.return_value = False
    monkeypatch.setattr(startup, 'MainPage', MagicMock(return_value=page))
    monkeypatch.setattr(ui_utils, 'confirm_operation', MagicMock(return_value=False))
    monkeypatch.setattr(startup, 'wait_for_page', MagicMock())
    ctx = _make_ctx(handled_on=_TODAY)
    ctx.ctrl.screenshot.side_effect = ['title', 'news', 'news']

    startup.recover_to_main_or_restart(ctx)

    title.return_value.click_enter.assert_called_once()
    page.dismiss_current_overlay.assert_called_once_with()
    ctx.ctrl.stop_app.assert_not_called()
