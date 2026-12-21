"""测试 autowsgr.combat.recognizer。"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.combat.recognizer import (
    CombatRecognitionTimeoutError,
    CombatRecognizer,
    CombatStopRequestedError,
    PhaseSignature,
)
from autowsgr.combat.state import CombatPhase
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.image_resources import TemplateKey


class TestPhaseSignature:
    """PhaseSignature 构造与冻结测试。"""

    def test_construction_with_defaults(self) -> None:
        sig = PhaseSignature(template_key=TemplateKey.PROCEED)
        assert sig.template_key is TemplateKey.PROCEED
        assert sig.default_timeout == 15.0
        assert sig.confidence == 0.8
        assert sig.after_match_delay == 0.0
        assert sig.pixel_signature is None

    def test_frozen_instance(self) -> None:
        sig = PhaseSignature(template_key=TemplateKey.PROCEED)
        with pytest.raises(FrozenInstanceError):
            sig.confidence = 0.5  # ty: ignore[invalid-assignment]  # 验证不可变性


class TestGetSignature:
    """CombatRecognizer.get_signature 测试。"""

    def test_known_phase(self) -> None:
        sig = CombatRecognizer.get_signature(CombatPhase.PROCEED)
        assert sig.template_key is TemplateKey.PROCEED

    def test_unknown_phase_returns_default(self) -> None:
        with patch(
            'autowsgr.combat.recognizer.PHASE_SIGNATURES',
            {},
        ):
            sig = CombatRecognizer.get_signature(CombatPhase.PROCEED)
        assert sig.template_key is None
        assert sig.default_timeout == 10.0
        assert sig.confidence == 0.8
        assert sig.after_match_delay == 0.0
        assert sig.pixel_signature is None


class TestMatchTemplate:
    """CombatRecognizer._match_template 测试。"""

    def test_find_any_returns_detail(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        detail = MagicMock()
        with patch(
            'autowsgr.combat.recognizer.ImageChecker.find_any',
            return_value=detail,
        ) as mock_find:
            result = CombatRecognizer._match_template(
                screen,
                TemplateKey.PROCEED,
                0.8,
            )
        assert result is True
        mock_find.assert_called_once_with(
            screen,
            TemplateKey.PROCEED.templates,
            confidence=0.8,
        )

    def test_find_any_returns_none(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        with patch(
            'autowsgr.combat.recognizer.ImageChecker.find_any',
            return_value=None,
        ) as mock_find:
            result = CombatRecognizer._match_template(
                screen,
                TemplateKey.PROCEED,
                0.8,
            )
        assert result is False
        mock_find.assert_called_once_with(
            screen,
            TemplateKey.PROCEED.templates,
            confidence=0.8,
        )


class TestMatchPixel:
    """CombatRecognizer._match_pixel 测试。"""

    def test_check_signature_matched_true(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        pixel_sig = MagicMock()
        with patch(
            'autowsgr.combat.recognizer.PixelChecker.check_signature',
            return_value=SimpleNamespace(matched=True),
        ) as mock_check:
            result = CombatRecognizer._match_pixel(screen, pixel_sig)
        assert result is True
        mock_check.assert_called_once_with(screen, pixel_sig)

    def test_check_signature_matched_false(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        pixel_sig = MagicMock()
        with patch(
            'autowsgr.combat.recognizer.PixelChecker.check_signature',
            return_value=SimpleNamespace(matched=False),
        ) as mock_check:
            result = CombatRecognizer._match_pixel(screen, pixel_sig)
        assert result is False
        mock_check.assert_called_once_with(screen, pixel_sig)


class TestMatchPhase:
    """CombatRecognizer._match_phase 分支测试。"""

    def test_template_branch(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        sig = PhaseSignature(template_key=TemplateKey.PROCEED)
        with (
            patch.object(
                CombatRecognizer,
                '_match_template',
                return_value=True,
            ) as mock_template,
            patch.object(
                CombatRecognizer,
                '_match_pixel',
                return_value=False,
            ) as mock_pixel,
        ):
            result = CombatRecognizer._match_phase(screen, sig)
        assert result is True
        mock_template.assert_called_once_with(
            screen,
            TemplateKey.PROCEED,
            0.8,
        )
        mock_pixel.assert_not_called()

    def test_pixel_branch(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        pixel_sig = MagicMock()
        sig = PhaseSignature(template_key=None, pixel_signature=pixel_sig)
        with (
            patch.object(
                CombatRecognizer,
                '_match_template',
                return_value=True,
            ) as mock_template,
            patch.object(
                CombatRecognizer,
                '_match_pixel',
                return_value=True,
            ) as mock_pixel,
        ):
            result = CombatRecognizer._match_phase(screen, sig)
        assert result is True
        mock_template.assert_not_called()
        mock_pixel.assert_called_once_with(screen, pixel_sig)

    def test_both_none_returns_false(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        sig = PhaseSignature(template_key=None, pixel_signature=None)
        with (
            patch.object(
                CombatRecognizer,
                '_match_template',
                return_value=True,
            ) as mock_template,
            patch.object(
                CombatRecognizer,
                '_match_pixel',
                return_value=True,
            ) as mock_pixel,
        ):
            result = CombatRecognizer._match_phase(screen, sig)
        assert result is False
        mock_template.assert_not_called()
        mock_pixel.assert_not_called()


class TestIdentifyCurrent:
    """CombatRecognizer.identify_current 测试。"""

    def test_returns_first_match(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        sig1 = PhaseSignature(template_key=TemplateKey.PROCEED)
        sig2 = PhaseSignature(template_key=TemplateKey.RESULT_PAGE)
        with (
            patch.object(
                CombatRecognizer,
                'get_signature',
                side_effect=[sig1, sig2],
            ),
            patch.object(
                CombatRecognizer,
                '_match_phase',
                side_effect=[False, True],
            ) as mock_match,
        ):
            result = CombatRecognizer.identify_current(
                screen,
                [CombatPhase.PROCEED, CombatPhase.RESULT],
            )
        assert result is CombatPhase.RESULT
        assert mock_match.call_count == 2

    def test_returns_none_when_no_match(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        sig = PhaseSignature(template_key=TemplateKey.PROCEED)
        with (
            patch.object(
                CombatRecognizer,
                'get_signature',
                return_value=sig,
            ),
            patch.object(
                CombatRecognizer,
                '_match_phase',
                return_value=False,
            ) as mock_match,
        ):
            result = CombatRecognizer.identify_current(
                screen,
                [CombatPhase.PROCEED],
            )
        assert result is None
        assert mock_match.call_count == 1

    def test_skips_empty_signature(self) -> None:
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        empty_sig = PhaseSignature(template_key=None, pixel_signature=None)
        normal_sig = PhaseSignature(template_key=TemplateKey.PROCEED)
        with (
            patch.object(
                CombatRecognizer,
                'get_signature',
                side_effect=[empty_sig, normal_sig],
            ),
            patch.object(
                CombatRecognizer,
                '_match_phase',
                return_value=False,
            ) as mock_match,
        ):
            result = CombatRecognizer.identify_current(
                screen,
                [CombatPhase.START_FIGHT, CombatPhase.PROCEED],
            )
        assert result is None
        assert mock_match.call_count == 1
        mock_match.assert_called_once_with(screen, normal_sig)


class TestWaitForPhase:
    def test_stop_prevents_capture_and_discards_previous_match(self) -> None:
        ctx = MagicMock()
        ctx.stop_event.is_set.return_value = True
        recognizer = CombatRecognizer(ctx)
        recognizer.last_match = MagicMock()
        with pytest.raises(CombatStopRequestedError):
            recognizer.wait_for_phase([CombatPhase.PROCEED])
        ctx.ctrl.capture_frame.assert_not_called()
        assert recognizer.last_match is None

    def test_timeout_names_phase_and_preserves_unmatched_frame(self) -> None:
        ctx = MagicMock()
        ctx.stop_event.is_set.return_value = False
        ctx.ctrl.screenshot.return_value = np.zeros((8, 8, 3), dtype=np.uint8)
        recognizer = CombatRecognizer(ctx)
        poll = MagicMock()
        with (
            patch('autowsgr.combat.recognizer.time') as clock,
            patch.object(recognizer, '_match_phase', return_value=False),
        ):
            clock.monotonic.side_effect = [0, 1, 2, 3, 100]
            with pytest.raises(CombatRecognitionTimeoutError, match='PROCEED'):
                recognizer.wait_for_phase([CombatPhase.PROCEED], poll_action=poll)
        assert recognizer.last_match is None
        assert recognizer.last_frame is not None
        poll.assert_called_once_with(recognizer.last_frame.image)


def _frame(sequence: int | None, stream: int = 1) -> CapturedFrame:
    return CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), sequence, 10.0, stream)


def _context() -> MagicMock:
    ctx = MagicMock()
    ctx.stop_event.is_set.return_value = False
    ctx.stop_event.wait.return_value = False
    return ctx


def test_passive_wait_matches_each_decode_once() -> None:
    ctx = _context()
    frames = [_frame(i) for i in (100, 100, 100, 101, 101, 102)]
    ctx.ctrl.capture_frame.side_effect = frames
    ctx.ctrl.wait_for_new_frame = None  # 旧设备只有带序号的 capture_frame
    recognizer = CombatRecognizer(ctx)
    allowed = MagicMock(return_value=True)
    with patch.object(recognizer, '_match_phase', side_effect=[False, False, True]) as match:
        result = recognizer.wait_for_phase([CombatPhase.FORMATION], phase_allowed=allowed)
    assert result == CombatPhase.FORMATION
    assert match.call_count == 3
    assert [c.args[1].sequence for c in allowed.call_args_list] == [100, 101, 102]
    assert recognizer.last_frame is recognizer.last_match is frames[-1]
    assert ctx.ctrl.capture_frame.call_count == 6
    assert ctx.stop_event.wait.call_count == 5


def test_change_of_stream_and_new_candidate_list_each_match_again() -> None:
    ctx = _context()
    first = _frame(7)
    switched = _frame(7, stream=2)
    ctx.ctrl.capture_frame.side_effect = [first, switched]
    ctx.ctrl.wait_for_new_frame.return_value = switched
    recognizer = CombatRecognizer(ctx)
    with patch.object(recognizer, '_match_phase', side_effect=[False, True, True]) as match:
        assert recognizer.wait_for_phase([CombatPhase.PROCEED]) == CombatPhase.PROCEED
        assert recognizer.last_match is switched
        assert recognizer.wait_for_phase([CombatPhase.RESULT]) == CombatPhase.RESULT
    assert match.call_count == 3
    assert recognizer.last_match is switched
    ctx.ctrl.wait_for_new_frame.assert_called_once()
    call = ctx.ctrl.wait_for_new_frame.call_args
    assert call.args[0] is first
    assert call.kwargs['stop_event'] is ctx.stop_event
    assert (
        0 < call.kwargs['timeout'] <= recognizer.get_signature(CombatPhase.PROCEED).default_timeout
    )


def test_no_frame_id_does_not_cache_recognition() -> None:
    ctx = _context()
    ctx.ctrl.capture_frame.return_value = _frame(None)
    recognizer = CombatRecognizer(ctx)
    with patch.object(recognizer, '_match_phase', side_effect=[False, True]) as match:
        assert recognizer.wait_for_phase([CombatPhase.RESULT]) == CombatPhase.RESULT
    assert match.call_count == 2
    ctx.stop_event.wait.assert_called_once()
    ctx.ctrl.wait_for_new_frame.assert_not_called()


@pytest.mark.parametrize('cancel', [False, True])
def test_no_update_does_not_extend_deadline_or_replace_last_observation(cancel: bool) -> None:
    ctx = _context()
    first = _frame(1)
    ctx.ctrl.capture_frame.return_value = first
    recognizer = CombatRecognizer(ctx)
    budget = recognizer.get_signature(CombatPhase.RESULT).default_timeout
    now = [10.0]

    def wait(after: CapturedFrame, *, timeout: float, stop_event: MagicMock) -> None:
        assert after is first
        assert timeout == pytest.approx(budget - 1)
        now[0] += timeout
        stop_event.is_set.return_value = cancel

    def miss(*_args: object) -> bool:
        now[0] += 1
        return False

    ctx.ctrl.wait_for_new_frame.side_effect = wait
    with (
        patch('autowsgr.combat.recognizer.time.monotonic', side_effect=lambda: now[0]),
        patch.object(recognizer, '_match_phase', side_effect=miss) as match,
        pytest.raises(CombatStopRequestedError if cancel else CombatRecognitionTimeoutError),
    ):
        recognizer.wait_for_phase([CombatPhase.RESULT])
    match.assert_called_once()
    assert recognizer.last_match is None
    assert recognizer.last_frame is first
    assert now[0] == pytest.approx(10 + budget)


def test_cancel_during_animation_prevents_dispatch() -> None:
    ctx = _context()
    ctx.ctrl.capture_frame.return_value = _frame(42)

    def cancel(_delay: float) -> None:
        ctx.stop_event.is_set.return_value = True

    ctx.stop_event.wait.side_effect = cancel
    recognizer = CombatRecognizer(ctx)
    with (
        patch.object(recognizer, '_match_phase', return_value=True),
        pytest.raises(CombatStopRequestedError),
    ):
        recognizer.wait_for_phase([CombatPhase.PROCEED])
    ctx.stop_event.wait.assert_called_once_with(0.5)
    assert recognizer.last_match is None
