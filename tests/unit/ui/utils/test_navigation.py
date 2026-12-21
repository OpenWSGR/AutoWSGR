"""页面到达、离开与操作确认的超时及重试约定。"""

from threading import Event
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from autowsgr.emulator import AndroidController
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.image_resources import Templates
from autowsgr.ui import page
from autowsgr.ui.utils import navigation
from autowsgr.ui.utils.navigation import (
    DEFAULT_NAV_CONFIG,
    NavConfig,
    NavigationError,
    click_and_wait_for_page,
    click_and_wait_leave_page,
    confirm_operation,
    wait_for_page,
    wait_leave_page,
)
from autowsgr.vision import PageMatch

from tests.unit.vision._helpers import embed_template_in_screen


@pytest.fixture
def ctrl(monkeypatch: pytest.MonkeyPatch, fake_clock: MagicMock) -> MagicMock:
    monkeypatch.setattr(navigation, 'time', fake_clock)
    monkeypatch.setattr(page, 'get_current_page', lambda *_, **_kw: 'other')
    device = MagicMock(spec=AndroidController)
    device.screenshot.return_value = np.zeros((90, 160, 3), dtype=np.uint8)
    return device


def test_nav_config_is_frozen() -> None:
    assert NavConfig(max_retries=2, retry_delay=1, timeout=5, interval=0.5) == DEFAULT_NAV_CONFIG
    with pytest.raises(AttributeError):
        DEFAULT_NAV_CONFIG.max_retries = 10  # ty: ignore[invalid-assignment]  # 验证共享默认配置不可变


class TestWaitForPage:
    def test_immediate_success(self, ctrl: MagicMock, fake_clock: MagicMock) -> None:
        assert wait_for_page(ctrl, lambda _: True) is ctrl.screenshot.return_value
        ctrl.screenshot.assert_called_once()
        fake_clock.sleep.assert_not_called()

    def test_success_after_retries(self, ctrl: MagicMock, fake_clock: MagicMock) -> None:
        blank = ctrl.screenshot.return_value
        target = np.full_like(blank, 255)
        ctrl.screenshot.side_effect = [blank, blank, target]
        assert wait_for_page(ctrl, lambda s: s.mean() > 100, interval=0.25) is target
        assert fake_clock.sleep.call_args_list == [call(0.25), call(0.25)]

    def test_timeout_raises(self, ctrl: MagicMock) -> None:
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(NavigationError, match='A -> B'),
        ):
            wait_for_page(ctrl, lambda _: False, timeout=1, interval=0.5, source='A', target='B')
        assert ctrl.screenshot.call_count == 3
        save.assert_called_once_with(ctrl.screenshot.return_value, tag='NavError')


class TestClickAndWaitForPage:
    def test_preflight_requires_a_guard(self, ctrl: MagicMock) -> None:
        with pytest.raises(ValueError, match='retry_if'):
            click_and_wait_for_page(ctrl, (0.1, 0.2), lambda _: False, verify_before_click=True)
        ctrl.capture_frame.assert_not_called()
        ctrl.click.assert_not_called()

    def test_preflight_blocks_a_dialog_even_for_a_single_attempt(self, ctrl: MagicMock) -> None:
        screen = embed_template_in_screen(
            np.zeros((540, 960, 3), dtype=np.uint8), Templates.Error.NETWORK_RETRY, 300, 200
        )
        ctrl.capture_frame.return_value = CapturedFrame(screen, 1, 0)
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(NavigationError, match='点击前'),
        ):
            click_and_wait_for_page(
                ctrl,
                (0.1, 0.2),
                lambda _: False,
                verify_before_click=True,
                retry_if=lambda _: True,
                config=NavConfig(max_retries=1),
                timeout_error=TimeoutError,
            )
        ctrl.click.assert_not_called()
        save.assert_called_once_with(screen, tag='NavError')

    def test_retry_lost_click_after_timeout_and_recheck(
        self, ctrl: MagicMock, fake_clock: MagicMock
    ) -> None:
        source = ctrl.screenshot.return_value
        target = np.full_like(source, 255)
        ctrl.screenshot.side_effect = [source, source, source, target]
        ctrl.capture_frame.side_effect = [
            CapturedFrame(source, 1, 0),
            CapturedFrame(source, 2, 1.25),
        ]
        clicks = []
        ctrl.click.side_effect = lambda *_: clicks.append(fake_clock.monotonic())
        with patch('autowsgr.infra.logger.save_image') as save:
            result = click_and_wait_for_page(
                ctrl,
                (0.1, 0.2),
                lambda s: s is target,
                retry_if=lambda s: PageMatch('A', s is source, 1.0),
                config=NavConfig(timeout=1, interval=0.5, retry_delay=0.25),
            )
        assert result is target
        assert clicks == [0, 1.25]
        assert ctrl.click.call_args_list == [call(0.1, 0.2)] * 2
        save.assert_not_called()

    def test_late_arrival_during_retry_delay_does_not_click_again(self, ctrl: MagicMock) -> None:
        target = np.full_like(ctrl.screenshot.return_value, 255)
        ctrl.capture_frame.side_effect = [
            CapturedFrame(ctrl.screenshot.return_value, 1, 0),
            CapturedFrame(target, 2, 1),
        ]
        retry_if = MagicMock(return_value=True)
        with patch('autowsgr.infra.logger.save_image') as save:
            assert (
                click_and_wait_for_page(
                    ctrl,
                    (0.1, 0.2),
                    lambda s: s is target,
                    retry_if=retry_if,
                    config=NavConfig(timeout=0),
                )
                is target
            )
        retry_if.assert_not_called()
        ctrl.click.assert_called_once()
        save.assert_not_called()

    @pytest.mark.parametrize(
        'reason', ['unknown', 'stale', 'same_frame', 'new_stream', 'unguarded', 'disabled']
    )
    def test_never_replays_an_unverified_action(self, ctrl: MagicMock, reason: str) -> None:
        recheck = np.full_like(ctrl.screenshot.return_value, 42)
        ctrl.capture_frame.side_effect = [
            CapturedFrame(ctrl.screenshot.return_value, 1, -2, stream_id=3),
            CapturedFrame(
                recheck,
                1 if reason == 'same_frame' else 2,
                -1 if reason == 'stale' else 1,
                stream_id=4 if reason == 'new_stream' else 3,
            ),
        ]
        retry_if = None if reason == 'unguarded' else lambda _: reason != 'unknown'
        config = NavConfig(timeout=0, max_retries=1 if reason == 'disabled' else 2)
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(NavigationError, match='A -> B'),
        ):
            click_and_wait_for_page(
                ctrl,
                (0.1, 0.2),
                lambda _: False,
                source='A',
                target='B',
                config=config,
                retry_if=retry_if,
            )
        ctrl.click.assert_called_once()
        if reason in {'unguarded', 'disabled'}:
            ctrl.capture_frame.assert_not_called()
        save.assert_called_once()

    def test_exhaustion_keeps_only_final_timeout_and_cause(self, ctrl: MagicMock) -> None:
        source = ctrl.screenshot.return_value
        last = np.full_like(source, 23)
        ctrl.screenshot.side_effect = [source, source, last]
        ctrl.capture_frame.side_effect = [CapturedFrame(source, i, float(i)) for i in (0, 1, 2)]
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(TimeoutError, match='A -> B') as exc,
        ):
            click_and_wait_for_page(
                ctrl,
                (0.1, 0.2),
                lambda _: False,
                source='A',
                target='B',
                retry_if=lambda s: s is source,
                config=NavConfig(timeout=0, max_retries=3),
                timeout_error=TimeoutError,
            )
        assert ctrl.click.call_count == 3
        assert isinstance(exc.value.__cause__, NavigationError)
        save.assert_called_once_with(last, tag='NavError')

    @pytest.mark.parametrize('dialog', ['network', 'login', 'confirm'])
    def test_dialog_blocks_retry_even_if_source_is_visible(
        self, ctrl: MagicMock, dialog: str
    ) -> None:
        template = {
            'network': Templates.Error.BAD_NETWORK_2,
            'login': Templates.Error.REMOTE_LOGIN,
            'confirm': Templates.Confirm.CONFIRM_1,
        }[dialog]
        screen = embed_template_in_screen(
            np.zeros((540, 960, 3), dtype=np.uint8), template, 300, 200
        )
        ctrl.capture_frame.side_effect = [
            CapturedFrame(ctrl.screenshot.return_value, 1, 0),
            CapturedFrame(screen, 2, 1),
        ]
        with patch('autowsgr.infra.logger.save_image') as save, pytest.raises(NavigationError):
            click_and_wait_for_page(
                ctrl,
                (0.1, 0.2),
                lambda _: False,
                retry_if=lambda _: True,
                config=NavConfig(timeout=0),
            )
        ctrl.click.assert_called_once()
        save.assert_called_once_with(screen, tag='NavError')

    @pytest.mark.parametrize('stop_at', ['initial_capture', 'delay', 'capture', 'guard'])
    def test_stop_before_retry(self, ctrl: MagicMock, stop_at: str) -> None:
        event = MagicMock(spec=Event)
        event.is_set.return_value = False

        def stop(*_args: object) -> None:
            event.is_set.return_value = True

        def recheck() -> CapturedFrame:
            if not ctrl.click.called:
                if stop_at == 'initial_capture':
                    stop()
                return CapturedFrame(ctrl.screenshot.return_value, None, 0)
            if stop_at == 'capture':
                stop()
            return CapturedFrame(ctrl.screenshot.return_value, None, 1.0)

        def retry_if(_screen: np.ndarray) -> bool:
            if stop_at == 'guard':
                stop()
            return True

        if stop_at == 'delay':
            event.wait.side_effect = stop
        ctrl.capture_frame.side_effect = recheck
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(InterruptedError),
        ):
            click_and_wait_for_page(
                ctrl,
                (0.1, 0.2),
                lambda _: False,
                retry_if=retry_if,
                config=NavConfig(timeout=0),
                stop_event=event,
            )
        assert ctrl.click.call_count == int(stop_at != 'initial_capture')
        assert ctrl.capture_frame.call_count == (
            1 if stop_at in {'initial_capture', 'delay'} else 2
        )
        save.assert_not_called()

    def test_checker_error_is_not_a_timeout(self, ctrl: MagicMock) -> None:
        with pytest.raises(NavigationError, match='识别失败'):
            click_and_wait_for_page(
                ctrl,
                (0.1, 0.2),
                MagicMock(side_effect=NavigationError('识别失败')),
                retry_if=lambda _: True,
                timeout_error=TimeoutError,
            )
        ctrl.click.assert_called_once()
        ctrl.capture_frame.assert_called_once()


class TestProbeMode:
    """战役次数用尽等预期分支只探测页面，超时时不应写入错误截图。"""

    def test_probe_timeout_returns_none_without_raising(self, ctrl: MagicMock) -> None:
        with patch('autowsgr.infra.logger.save_image') as save:
            assert wait_leave_page(ctrl, lambda _: True, timeout=0, probe=True) is None
        save.assert_not_called()

    def test_probe_left_returns_frame(self, ctrl: MagicMock) -> None:
        assert wait_leave_page(ctrl, lambda _: False, probe=True) is ctrl.screenshot.return_value

    def test_default_mode_still_raises(self, ctrl: MagicMock) -> None:
        with (
            patch('autowsgr.infra.logger.save_image') as save,
            pytest.raises(NavigationError, match='离开超时'),
        ):
            wait_leave_page(ctrl, lambda _: True, timeout=0)
        save.assert_called_once_with(ctrl.screenshot.return_value, tag='NavError')


def test_leave_retries_only_after_timeout(ctrl: MagicMock, fake_clock: MagicMock) -> None:
    config = NavConfig(timeout=0, max_retries=3, retry_delay=0.75)
    checker = MagicMock(side_effect=[True, False])
    with patch('autowsgr.infra.logger.save_image'):
        frame = click_and_wait_leave_page(ctrl, (0.1, 0.2), checker, config=config)
    assert frame is ctrl.screenshot.return_value
    assert ctrl.click.call_args_list == [call(0.1, 0.2)] * 2
    fake_clock.sleep.assert_called_once_with(0.75)


def test_confirm_uses_latest_button_location(ctrl: MagicMock) -> None:
    initial = MagicMock(center=(0.5, 0.6))
    final = MagicMock(center=(0.4, 0.5))
    with patch.object(navigation.ImageChecker, 'find_any', side_effect=[None, initial, final]):
        assert confirm_operation(ctrl, timeout=1)
    ctrl.click.assert_called_once_with(*final.center)


def test_missing_confirmation_only_raises_when_required(ctrl: MagicMock) -> None:
    with (
        patch.object(navigation.ImageChecker, 'find_any', return_value=None),
        patch('autowsgr.infra.logger.save_image'),
    ):
        assert not confirm_operation(ctrl)
        with pytest.raises(NavigationError, match='确认操作超时'):
            confirm_operation(ctrl, must_confirm=True)
    ctrl.click.assert_not_called()
