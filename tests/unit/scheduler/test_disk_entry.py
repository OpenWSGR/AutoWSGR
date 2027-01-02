from unittest.mock import MagicMock, patch

import pytest

from autowsgr import daily
from autowsgr.types import DecisiveEntryStatus, DecisivePhase
from autowsgr.ui.decisive import battle_page as ui


@pytest.mark.parametrize(
    'prompt', ['重置消耗3张磁盘', '重置消耗1个磁盘购买', '重置', '消耗1张磁盘', None]
)
def test_reject_spend(prompt: str | None) -> None:
    ctx = MagicMock()
    page = ui.DecisiveBattlePage(ctx)
    if prompt is None:
        page._ocr = None
    else:
        ctx.ocr.recognize.return_value = [MagicMock(text=prompt, confidence=0.99)]
    with (
        patch.object(page, '_read_chapter', return_value=6),
        patch.object(ui, 'click_and_wait_for_page'),
        patch.object(ui.ImageChecker, 'template_exists', return_value=False),
        patch.object(ui.ImageChecker, 'find_any'),
        pytest.raises(RuntimeError, match=r'磁盘|扣盘'),
    ):
        page.reset_chapter(6, budget=2)
    ctx.ctrl.click.assert_not_called()


def test_hold() -> None:
    c = MagicMock()
    c._ctx.stop_event.is_set.return_value = False
    c._state.expected_stage = None
    c._config.disk_free_slots = 2
    c._battle_page.detect_entry_status.return_value = DecisiveEntryStatus.REFRESH
    c._battle_page.disk_budget.return_value = 0
    daily.DecisiveController._handle_enter_map(c)
    c._battle_page.reset_chapter.assert_not_called()
    assert c._disk_held is True
    assert (
        daily.DecisiveController._finish_attempt(c, DecisivePhase.FINISHED)
        == daily.DecisiveResult.LEAVE
    )


def test_revisit() -> None:
    ctx = MagicMock()
    ctx.config.decisive_battle.disk_free_slots = 2
    args = MagicMock(config=None)
    with (
        patch.object(daily.signal, 'signal'),
        patch.object(daily, 'TaskScheduler') as scheduler,
        patch.object(daily, 'build_daily_plan'),
        patch.object(daily, 'DecisiveController') as dc,
    ):
        dc.return_value.run_for_times.side_effect = [
            [daily.DecisiveResult.LEAVE],
            [daily.DecisiveResult.ERROR],
        ]
        assert daily._run(MagicMock(), ctx, args, None) == 0
        trigger = scheduler.return_value.register_trigger.call_args.args[0]
        assert trigger.should_fire(ctx) is None
        trigger._task_factory(ctx).run()
        ctx.stop_event.set.assert_called_once()
