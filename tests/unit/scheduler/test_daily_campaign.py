"""日常战役的派发、每日选关与识别失败退让。"""

from datetime import date
from unittest.mock import MagicMock, call

import pytest

from autowsgr.combat import CombatResult
from autowsgr.context import GameContext
from autowsgr.infra.config import DailyAutomationConfig
from autowsgr.ops import campaign
from autowsgr.scheduler import TaskScheduler, build_daily_plan, scheduler, triggers
from autowsgr.types import ConditionFlag


@pytest.fixture
def daily(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    io = MagicMock()
    io.date.today.return_value = date(2026, 1, 1)
    io.clock.monotonic.return_value = 100.0
    monkeypatch.setattr(campaign, 'date', io.date)
    monkeypatch.setattr(scheduler, 'date', io.date)
    monkeypatch.setattr(triggers, 'time', io.clock)
    monkeypatch.setattr(campaign, 'goto_page', io.goto)
    monkeypatch.setattr(campaign, 'MapPage', lambda _: io.page)
    monkeypatch.setattr(campaign, 'CampaignRunner', io.runner)
    io.config.daily_automation = DailyAutomationConfig(
        auto_expedition=False,
        auto_gain_bonus=False,
        auto_bath_repair=False,
        auto_exercise=False,
        auto_normal_fight=False,
    )
    io.ctx = GameContext(ctrl=io.ctrl, config=io.config)
    return io


def test_campaign_reselects_at_execution_after_midnight(daily: MagicMock) -> None:
    ctx = daily.ctx
    sched = TaskScheduler(ctx)
    build_daily_plan(sched, ctx)
    (trigger,) = sched._triggers
    daily.page.get_campaign_core_counts.side_effect = [(4, 9, 6, 1, 2), (7, 0, 5, 8, 4)]
    success = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    exhausted = CombatResult(flag=ConditionFlag.BATTLE_TIMES_EXCEED)
    daily.runner.return_value.run.side_effect = [[success], [success], [exhausted]]

    first = trigger.should_fire(ctx)
    assert first is not None
    daily.goto.assert_not_called()
    sched._enqueue(first)
    assert sched._run_ready()
    assert sched._run_ready()
    daily.page.get_campaign_core_counts.assert_called_once()

    # 前一天已排队但还未执行。跨日不能重复派发，也不能沿用旧目标。
    pending = trigger.should_fire(ctx)
    assert pending is not None
    sched._enqueue(pending)
    daily.date.today.return_value = date(2026, 1, 2)
    assert sched._run_ready()
    assert not sched._run_ready()
    assert daily.page.get_campaign_core_counts.call_count == 2
    assert daily.runner.call_args_list == [
        call(ctx, '困难航母', times=1),
        call(ctx, '困难航母', times=1),
        call(ctx, '困难巡洋', times=1),
    ]


@pytest.mark.parametrize(('decisive', 'cooldown'), [(False, 60), (True, 600)])
def test_retry_after_unreadable_cores(daily: MagicMock, decisive: bool, cooldown: int) -> None:
    sched = TaskScheduler(daily.ctx)
    build_daily_plan(sched, daily.ctx, decisive_session=decisive)
    daily.page.get_campaign_core_counts.side_effect = [None, (4, 9, 1, 7, 2)]
    daily.runner.return_value.run.return_value = [
        CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    ]
    assert sched._run_ready()
    daily.runner.assert_not_called()
    daily.clock.monotonic.return_value += cooldown - 1
    assert not sched._run_ready()
    daily.clock.monotonic.return_value += 1
    assert sched._run_ready()
    daily.runner.assert_called_once_with(daily.ctx, '困难战列', times=1)
