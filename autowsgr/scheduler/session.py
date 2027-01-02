"""日常任务间的顶号恢复。只接回已登录的固定区服，不重做中断的任务。"""

from __future__ import annotations

import sqlite3
import time
from typing import TYPE_CHECKING

from autowsgr.image_resources import Templates
from autowsgr.ui.main_page import MainPage
from autowsgr.ui.main_page.constants import DismissCoord, OverlayKind
from autowsgr.ui.start_screen_page import StartScreenPage
from autowsgr.vision import ImageChecker


if TYPE_CHECKING:
    from pathlib import Path

    import numpy as np

    from autowsgr.context import GameContext
    from autowsgr.emulator.frame import CapturedFrame


class DailySession:
    """一个配置对应一条持久状态。只在输入前提交尝试，重启不清除未决操作。"""

    def __init__(self, ctx: GameContext, path: Path, server: str) -> None:
        self.ctx = ctx
        self.server = server
        self.db = sqlite3.connect(path)
        with self.db:
            self.db.execute(
                'CREATE TABLE IF NOT EXISTS retry (id INTEGER PRIMARY KEY, state TEXT, due REAL)'
            )
            self.db.execute("INSERT OR IGNORE INTO retry VALUES (1,'idle',0)")
        self._allowed: (
            tuple[tuple[str, float, float], float, int | None, tuple[str, float]] | None
        ) = None
        self._until = 0.0
        self._collecting = False

    def expedition_pending(self, pending: bool) -> None:
        """仅本进程可以继续它刚登记的收取操作。"""
        if pending:
            self.change(('idle', 0), 'collecting')
        else:
            if not self._collecting:
                raise RuntimeError('无本次远征记录')
            self.change(('collecting', 0), 'idle')
        self._collecting = pending

    def read(self) -> tuple[str, float]:
        state, due = self.db.execute('SELECT state,due FROM retry WHERE id=1').fetchone()
        return state, due

    def change(self, old: tuple[str, float], state: str, due: float = 0) -> None:
        with self.db:
            updated = self.db.execute(
                'UPDATE retry SET state=?,due=? WHERE id=1 AND state=? AND due=?',
                (state, due, *old),
            )
            if updated.rowcount != 1:
                raise RuntimeError('重连记录已变化')
        if state == 'waiting':
            self._until = time.monotonic() + 3600

    def remote(self, image: np.ndarray) -> bool:
        return ImageChecker.template_exists(image, Templates.Error.REMOTE_LOGIN, confidence=0.92)

    def view(self, image: np.ndarray) -> tuple[str, float, float]:
        if self.remote(image):
            hit = ImageChecker.find_template(
                image, Templates.Error.REMOTE_LOGIN_CONFIRM, confidence=0.92
            )
            if hit and 0.25 < hit.center[0] < 0.75 and 0.45 < hit.center[1] < 0.8:
                return 'remote', *hit.center
            raise RuntimeError('顶号提示缺少确认控件')
        if ImageChecker.find_any(image, Templates.Confirm.all()) or ImageChecker.find_any(
            image, Templates.Error.network_and_login()
        ):
            raise RuntimeError('登录界面有未识别弹窗')
        if StartScreenPage.is_current_page(image):
            if self.ctx.ocr is None:
                raise RuntimeError('缺少选区识别')
            h, w = image.shape[:2]
            labels = [
                v.text.strip()
                for v in self.ctx.ocr.recognize(
                    image[int(0.7 * h) : int(0.76 * h), int(0.79 * w) : int(0.94 * w)]
                )
                if v.confidence >= 0.91
            ]
            if labels == [self.server]:
                return 'title', 0.9, 0.85
            raise RuntimeError('选区无法核实')
        overlay = MainPage.detect_overlay(image)
        if overlay is OverlayKind.NEWS:
            return 'news', *DismissCoord.NEWS_CLOSE.xy
        if MainPage.is_base_page(image) and overlay in (None, OverlayKind.SIGN):
            return 'home', 0.0, 0.0
        raise RuntimeError('未确认母港或登录页')

    def pair(self) -> tuple[tuple[str, float, float], CapturedFrame]:
        ctrl = self.ctx.ctrl
        first = ctrl.capture_frame()
        second = ctrl.wait_for_new_frame(first, timeout=4, stop_event=self.ctx.stop_event)
        if (
            second is None
            or first.sequence is None
            or second.sequence is None
            or first.stream_id is None
            or first.stream_id != second.stream_id
            or second.captured_at < first.captured_at
            or second.sequence <= first.sequence
            or not 0 <= time.monotonic() - first.captured_at <= 5
        ):
            raise RuntimeError('登录核验未取得同一视频流的双帧')
        result = self.view(first.image)
        if result != self.view(second.image) or not 0 <= time.monotonic() - second.captured_at <= 4:
            raise RuntimeError('登录页面变化')
        return result, second

    def before_input(self) -> None:
        """非调度边界遇到中断只能停机，不能回到原来的点击栈。"""
        try:
            if self.ctx.stop_event.is_set():
                raise RuntimeError('已请求停止')
            frame = self.ctx.ctrl.capture_frame()
            old = self.read()
            if self._allowed:
                expected, stamp, stream, reservation = self._allowed
                self._allowed = None
                if (
                    old != reservation
                    or self.view(frame.image) != expected
                    or frame.stream_id != stream
                    or not 0 <= time.monotonic() - stamp <= 4
                ):
                    raise RuntimeError('登录操作前页面已变')
                if self.ctx.stop_event.is_set() or time.time() < old[1]:
                    raise RuntimeError('暂停或冷却尚未结束')
                if old[0] == 'waiting':
                    self.change(old, 'attempting', old[1])
                elif old[0] != 'attempting':
                    raise RuntimeError('无重连请求')
                return
            if old[0] != ('collecting' if self._collecting else 'idle'):
                raise RuntimeError('重连尚未完成')
            if self.remote(frame.image) or StartScreenPage.is_current_page(frame.image):
                self.change(old, 'interrupted', time.time() + 3600)
                raise RuntimeError('操作期间会话中断，需核对未决动作')
        except Exception:
            self.ctx.stop_event.set()
            raise

    def checkpoint(self) -> None:
        old = self.read()
        if old[0] == 'idle':
            frame = self.ctx.ctrl.capture_frame()
            if not (self.remote(frame.image) or StartScreenPage.is_current_page(frame.image)):
                return
            self.change(old, 'waiting', time.time() + 3600)
            old = self.read()
        if old[0] != 'waiting':
            raise RuntimeError('上次重连或任务结果未确认，拒绝重放')
        stop = self.ctx.stop_event
        while not stop.is_set():
            remaining = max(old[1] - time.time(), self._until - time.monotonic())
            if remaining > 0:
                stop.wait(min(remaining, 60))
                continue
            view, frame = self.pair()
            if self.read() != old:
                raise RuntimeError('重连记录已变化')
            attempted = False
            for expected in ('remote', 'title', 'news'):
                if view[0] != expected:
                    continue
                reservation = ('attempting', old[1]) if attempted else old
                self._allowed = (view, frame.captured_at, frame.stream_id, reservation)
                try:
                    self.ctx.ctrl.click(view[1], view[2])
                finally:
                    self._allowed = None
                attempted = True
                if stop.wait(3 if expected == 'remote' else 8):
                    return
                view, frame = self.pair()
            if view[0] == 'remote':
                self.change(('attempting', old[1]), 'waiting', time.time() + 3600)
                old = self.read()
                continue
            if view[0] != 'home':
                raise RuntimeError('重连未回到母港')
            self.change(('attempting', old[1]) if attempted else old, 'idle')
            self.ctx.daily_overlay_date = None
            return
