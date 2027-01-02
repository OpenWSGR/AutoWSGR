"""离线验证日常调度边界和登录动作。"""

import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr import daily as auto_daily
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.ops.decisive.controller import DecisiveResult
from autowsgr.scheduler.session import DailySession


@pytest.fixture
def ctx() -> MagicMock:
    obj = MagicMock()
    obj.stop_event.is_set.return_value = False
    obj.stop_event.wait.return_value = False
    return obj


def test_session_reopen_and_recover(ctx: MagicMock, tmp_path: Path) -> None:
    path = tmp_path / 'retry.db'
    s = DailySession(ctx, path, '一区')
    s.change(s.read(), 'waiting', time.time() - 1)
    expected = s.read()
    s.db.close()
    s = DailySession(ctx, path, '一区')
    ctrl = ctx.ctrl
    ctrl.capture_frame.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        s.checkpoint()
    ctrl.click.assert_not_called()
    assert s.read() == expected
    image = np.zeros((8, 8, 3), np.uint8)
    first = CapturedFrame(image, 1, time.monotonic(), 3)
    ctrl.capture_frame.side_effect = None
    ctrl.capture_frame.return_value = first
    ctrl.wait_for_new_frame.return_value = first
    with pytest.raises(RuntimeError, match='双帧'):
        s.checkpoint()
    assert s.read() == expected
    ctrl.wait_for_new_frame.return_value = CapturedFrame(image, 2, time.monotonic(), 3)
    ctrl.click.side_effect = lambda *_: s.before_input()
    remote = ('remote', 0.5, 0.6)
    title = ('title', 0.9, 0.85)
    home = ('home', 0.0, 0.0)
    with patch.object(s, 'view', side_effect=[remote] * 3 + [title] * 3 + [home] * 2):
        s.checkpoint()
    assert s.read() == ('idle', 0)
    assert ctrl.click.call_count == 2
    s.db.close()


@pytest.mark.parametrize('state', ['interrupted', 'attempting'])
def test_block_replay(ctx: MagicMock, tmp_path: Path, state: str) -> None:
    s = DailySession(ctx, tmp_path / 'state', '一区')
    s.change(s.read(), state)
    with pytest.raises(RuntimeError, match='拒绝重放'):
        s.checkpoint()
    ctx.ctrl.click.assert_not_called()
    s.db.close()


def test_remote_stop_and_preserve(ctx: MagicMock, tmp_path: Path) -> None:
    s = DailySession(ctx, tmp_path / 'state', '一区')
    ctx.stop_event.wait.side_effect = lambda _: ctx.stop_event.is_set.configure_mock(
        return_value=True
    )
    with patch.object(s, 'remote', return_value=True):
        s.checkpoint()
    state, due = s.read()
    assert state == 'waiting'
    assert due > time.time() + 3590
    ctx.ctrl.click.assert_not_called()
    s.db.close()


@pytest.mark.parametrize('result', [DecisiveResult.ERROR, DecisiveResult.CHAPTER_CLEAR])
def test_daily_shared_scheduler(ctx: MagicMock, result: DecisiveResult) -> None:
    ctx.config.daily_automation.auto_decisive = True
    ctx.config.decisive_battle.decisive_rounds = 2
    with (
        patch.object(auto_daily.signal, 'signal'),
        patch.object(auto_daily, 'TaskScheduler') as scheduler,
        patch.object(auto_daily, 'build_daily_plan') as plan,
        patch.object(auto_daily, 'DecisiveController') as dc,
    ):
        dc.return_value.run_for_times.return_value = [result]
        code = auto_daily._run(MagicMock(), ctx, MagicMock(), None)
        dc.assert_called_once_with(
            ctx, ctx.config.decisive_battle, scheduler=scheduler.return_value
        )
        dc.return_value.run_for_times.assert_called_once_with(2)
        assert plan.call_args.kwargs['decisive_session']
        assert (
            scheduler.return_value.run_daily.called
            == (code == 0)
            == (result == DecisiveResult.CHAPTER_CLEAR)
        )


def test_login_views(ctx: MagicMock, tmp_path: Path) -> None:
    from autowsgr.scheduler import session as mod

    s = DailySession(ctx, tmp_path / 'state', '一区')
    image = np.zeros((720, 1280, 3), np.uint8)
    with (
        patch.object(mod.ImageChecker, 'template_exists', return_value=True) as hit,
        patch.object(mod.ImageChecker, 'find_template') as button,
        patch.object(mod.ImageChecker, 'find_any', return_value=None) as dialog,
        patch.object(mod.StartScreenPage, 'is_current_page', return_value=True) as title,
        patch.object(mod.MainPage, 'detect_overlay', return_value=None) as overlay,
        patch.object(mod.MainPage, 'is_base_page', return_value=True) as home,
    ):
        button.return_value.center = (0.5, 0.6)
        assert s.view(image) == ('remote', 0.5, 0.6)
        button.return_value = None
        with pytest.raises(RuntimeError, match='缺少确认'):
            s.view(image)
        hit.return_value = False
        dialog.return_value = True
        with pytest.raises(RuntimeError, match='弹窗'):
            s.view(image)
        dialog.return_value = None
        ctx.ocr.recognize.return_value = [MagicMock(text='一区', confidence=0.98)]
        assert s.view(image)[0] == 'title'
        ctx.ocr.recognize.return_value = [MagicMock(text='二区', confidence=0.99)]
        with pytest.raises(RuntimeError, match='选区无法'):
            s.view(image)
        ctx.ocr = None
        with pytest.raises(RuntimeError, match='缺少选区'):
            s.view(image)
        title.return_value = False
        assert s.view(image)[0] == 'home'
        overlay.return_value = mod.OverlayKind.NEWS
        assert s.view(image)[0] == 'news'
        home.return_value = False
        overlay.return_value = None
        with pytest.raises(RuntimeError, match='未确认'):
            s.view(image)
    s.db.close()


def test_input_interruption_never_replays(ctx: MagicMock, tmp_path: Path) -> None:
    s = DailySession(ctx, tmp_path / 'state', '一区')
    with (
        patch.object(s, 'remote', return_value=True),
        pytest.raises(RuntimeError, match='操作期间'),
    ):
        s.before_input()
    assert s.read()[0] == 'interrupted'
    ctx.stop_event.set.assert_called_once()

    with pytest.raises(RuntimeError, match='尚未完成'):
        s.before_input()
    with pytest.raises(RuntimeError, match='记录已变化'):
        s.change(('idle', 0), 'waiting')
    s.db.close()


def test_changed_page_before_click(ctx: MagicMock, tmp_path: Path) -> None:
    s = DailySession(ctx, tmp_path / 'state', '一区')
    frame = CapturedFrame(np.zeros((8, 8, 3), np.uint8), 1, time.monotonic(), 3)
    ctx.ctrl.capture_frame.return_value = frame
    s.change(s.read(), 'waiting', time.time() - 1)
    s._allowed = (('title', 0.9, 0.85), frame.captured_at, 3, s.read())
    with (
        patch.object(s, 'view', return_value=('home', 0.0, 0.0)),
        pytest.raises(RuntimeError, match='页面已变'),
    ):
        s.before_input()
    assert s.read()[0] == 'waiting'
    s.db.close()


def test_repeat_remote_resets_wait(ctx: MagicMock, tmp_path: Path) -> None:
    s = DailySession(ctx, tmp_path / 'state', '一区')
    s.change(s.read(), 'waiting', time.time() - 1)
    s._until = 0
    remote = ('remote', 0.5, 0.6)
    frame = CapturedFrame(np.zeros((8, 8, 3), np.uint8), 1, time.monotonic(), 3)
    ctx.ctrl.capture_frame.return_value = frame
    ctx.ctrl.click.side_effect = lambda *_: s.before_input()

    def wait(seconds: float) -> bool:
        if seconds > 5:
            ctx.stop_event.is_set.return_value = True
        return False

    ctx.stop_event.wait.side_effect = wait
    with (
        patch.object(s, 'view', return_value=remote),
        patch.object(s, 'pair', return_value=(remote, frame)),
    ):
        s.checkpoint()
    assert s.read()[0] == 'waiting'
    assert s.read()[1] > time.time() + 3590
    ctx.ctrl.click.assert_called_once()
    s.db.close()


def test_collection_requires_origin(ctx: MagicMock, tmp_path: Path) -> None:
    path = tmp_path / 'db'
    s = DailySession(ctx, path, '一区')
    s.expedition_pending(True)
    other = DailySession(ctx, path, '一区')
    with pytest.raises(RuntimeError, match='拒绝重放'):
        other.checkpoint()
    with pytest.raises(RuntimeError, match='无本次'):
        other.expedition_pending(False)
    s.expedition_pending(False)
    assert other.read() == ('idle', 0)
    s.db.close()
    other.db.close()
