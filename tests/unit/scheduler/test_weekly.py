from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autowsgr.infra.config import WeeklyFleet
from autowsgr.scheduler import weekly
from autowsgr.ui.decisive.battle_page import DecisiveBattlePage


@pytest.mark.parametrize('chapter', range(1, 11))
def test_builtin(chapter: int) -> None:
    plan = weekly.plan_for(chapter, WeeklyFleet(fleet_id=3, ships=['甲']))
    assert plan.fleet_id == 3
    assert not plan.fleet
    assert not plan.fleet_presets
    assert int(plan.chapter) == chapter


@pytest.mark.parametrize(
    ('text', 'budget'),
    [('磁盘10/10', 2), ('磁盘9/10', 1), ('磁盘8/10', 0), ('9/10', 0), ('磁盘99/10', 0)],
)
def test_stock(text: str, budget: int) -> None:
    page = MagicMock()
    page._ocr.recognize.return_value = [MagicMock(text=text, confidence=0.99)]
    page._ctx.stop_event.is_set.return_value = False
    assert DecisiveBattlePage.disk_budget(page, 2) == budget


def test_cap_and_restart(tmp_path: Path) -> None:
    ctx = MagicMock()
    ctx.config.dock_full_mode = 0
    ctx.config.dock_full_destroy = False
    cfg = ctx.config.daily_automation
    cfg.auto_normal_fight = False
    cfg.weekly_chapters = {1: WeeklyFleet(fleet_id=3, ships=['甲'])}
    ctx.stop_event.is_set.return_value = False
    path = tmp_path / 'week.db'
    with (
        patch.object(weekly, 'progress', return_value={1: 20}) as read,
        patch.object(weekly, 'NormalFightRunner') as runner,
        patch.object(weekly, 'claim') as claim,
    ):
        for _ in range(5):
            weekly.tick(ctx, path)
        assert runner.call_count == 3
        read.return_value = {1: 40}
        runner.return_value.run.side_effect = RuntimeError
        with pytest.raises(RuntimeError):
            weekly.tick(ctx, path)
        weekly.tick(ctx, path)
        assert runner.call_count == 4
        read.return_value = {1: 100}
        weekly.tick(ctx, path)
        claim.assert_called_once_with(ctx, 1)
        assert runner.call_count == 4
