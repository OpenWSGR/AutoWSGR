"""战役的出征确认、计划传递与中止条件。"""

from unittest.mock import MagicMock

import pytest

from autowsgr.combat import CombatMode, CombatResult
from autowsgr.ops import campaign
from autowsgr.types import ConditionFlag, Formation, RepairMode, ShipDamageState
from autowsgr.ui import NavigationError, RepairStrategy


@pytest.mark.parametrize(
    ('name', 'index', 'difficulty'),
    [('简单驱逐', 1, 'easy'), ('困难航母', 4, 'hard'), ('困难潜艇', 5, 'hard')],
)
def test_campaign_name(name: str, index: int, difficulty: str) -> None:
    assert campaign.parse_campaign_name(name) == (index, difficulty)


def test_unknown_campaign() -> None:
    with pytest.raises(ValueError, match='无法识别'):
        campaign.parse_campaign_name('不存在的战役')


@pytest.fixture
def battle(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    io = MagicMock()
    monkeypatch.setattr(campaign, 'time', io.time)
    monkeypatch.setattr(campaign, 'goto_page', io.goto)
    monkeypatch.setattr(campaign, 'MapPage', lambda _: io.map_page)
    monkeypatch.setattr(campaign, 'BattlePreparationPage', lambda _: io.prep)
    monkeypatch.setattr(campaign, 'wait_leave_page', io.leave)
    monkeypatch.setattr(campaign, 'CombatEngine', lambda _: io.engine)
    io.ctx.config.daily_automation = None
    io.prep.detect_fleet_info.return_value.ship_damage = {0: ShipDamageState.MODERATE}
    return io


@pytest.mark.parametrize('stop', [ConditionFlag.DOCK_FULL, ConditionFlag.BATTLE_TIMES_EXCEED])
def test_retry_then_sync_and_stop_on_terminal_result(
    battle: MagicMock, stop: ConditionFlag
) -> None:
    battle.leave.side_effect = [None, object(), object()]
    results = [CombatResult(flag=ConditionFlag.OPERATION_SUCCESS), CombatResult(flag=stop)]
    battle.engine.fight.side_effect = results
    runner = campaign.CampaignRunner(
        battle.ctx,
        '困难战列',
        formation=Formation.single_column,
        night=False,
        repair_mode=RepairMode.severe_damage,
    )
    assert runner.run() == results
    battle.map_page.enter_campaign.assert_called_with(
        map_index=3, difficulty='hard', campaign_name='困难战列'
    )
    assert battle.prep.start_battle.call_count == 3
    battle.prep.apply_repair.assert_called_with(RepairStrategy.SEVERE)
    plan = battle.engine.fight.call_args.args[0]
    assert plan.mode == CombatMode.BATTLE
    assert plan.default_node.formation == Formation.single_column
    assert not plan.default_node.night
    assert battle.engine.fight.call_args.kwargs['initial_ship_stats'] == [
        ShipDamageState.MODERATE,
        *([ShipDamageState.NORMAL] * 5),
    ]
    ships = battle.prep.detect_fleet_info.return_value.to_ships.return_value
    battle.ctx.sync_before_combat.assert_called_with(1, ships)
    assert results[-1].fleet is ships
    battle.ctx.sync_after_combat.assert_called_with(1, results[-1])


@pytest.mark.parametrize('support_enabled', [True, False])
def test_failed_start_returns_to_map_without_fighting(
    battle: MagicMock, support_enabled: bool
) -> None:
    battle.ctx.config.daily_automation = MagicMock(auto_set_support=True)
    battle.prep.is_support_enabled.return_value = support_enabled
    battle.leave.return_value = None
    results = campaign.CampaignRunner(battle.ctx, '简单驱逐').run()
    assert [r.flag for r in results] == [ConditionFlag.BATTLE_TIMES_EXCEED]
    assert battle.prep.toggle_battle_support.call_count == int(not support_enabled)
    battle.prep.apply_repair.assert_called_once_with(RepairStrategy.MODERATE)
    assert battle.prep.start_battle.call_count == 2
    assert all(c.kwargs['probe'] for c in battle.leave.call_args_list)
    battle.prep.go_back.assert_called_once_with()
    battle.engine.fight.assert_not_called()
    battle.ctx.sync_before_combat.assert_not_called()
    battle.ctx.sync_after_combat.assert_not_called()


def test_navigation_failure_does_not_hide_exhausted_attempts(battle: MagicMock) -> None:
    battle.leave.return_value = None
    battle.prep.go_back.side_effect = NavigationError('回退超时')
    (result,) = campaign.CampaignRunner(battle.ctx, '困难潜艇').run()
    assert result.flag == ConditionFlag.BATTLE_TIMES_EXCEED
    assert result.ship_stats[0] == ShipDamageState.MODERATE
    battle.prep.toggle_battle_support.assert_not_called()
