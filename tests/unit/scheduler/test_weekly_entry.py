from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autowsgr import daily
from autowsgr.infra.config import DailyAutomationConfig, WeeklyFleet
from autowsgr.scheduler import weekly


def test_progress_and_claim() -> None:
    ctx = MagicMock()
    row = MagicMock(raw_text='旗舰击破（10图）', confidence=0.97, claimable=False, progress=40)
    with (
        patch.object(weekly, 'goto_page'),
        patch.object(weekly, 'MissionPage') as factory,
        patch.object(
            weekly,
            'get_active_tab_index',
            return_value=weekly.PANEL_LIST.index(weekly.MissionPanel.WEEKLY),
        ) as index,
    ):
        page = factory.return_value
        page.recognize_all_missions.return_value = [row]
        page.recognize_missions.return_value = [row]
        assert weekly.progress(ctx) == {10: 40}
        weekly.claim(ctx, 10)
        page.collect_rewards.assert_not_called()
        row.claimable = True
        weekly.claim(ctx, 10)
        page.collect_rewards.assert_called_once()
        index.return_value = None
        with pytest.raises(RuntimeError, match='周常标签'):
            weekly.progress(ctx)


def test_weekly_registration(tmp_path: Path) -> None:
    config = tmp_path / 'settings.yaml'
    config.touch()
    with (
        patch.object(daily, 'Launcher') as launcher,
        patch.object(daily.signal, 'signal'),
        patch.object(daily, 'TaskScheduler') as scheduler,
        patch.object(daily, 'build_daily_plan'),
        patch.object(weekly, 'tick') as tick,
    ):
        app = launcher.return_value
        cfg = app.config = app.build_context.return_value.config = app.load_config.return_value
        cfg.daily_automation = DailyAutomationConfig(
            weekly_chapters={1: WeeklyFleet(fleet_id=3, ships=['甲'])}, auto_normal_fight=False
        )
        cfg.dock_full_mode = 0
        cfg.dock_full_destroy = False
        assert daily.main(['--config', str(config)]) == 0
        trigger = scheduler.return_value.register_trigger.call_args.args[0]
        trigger._task_factory(app.build_context.return_value).run()
        tick.assert_called_once()
        cfg.dock_full_destroy = True
        with pytest.raises(SystemExit):
            daily.main(['--config', str(config)])
