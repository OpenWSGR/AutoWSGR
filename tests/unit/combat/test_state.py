"""各战斗模式的状态转移与异常分支。"""

from __future__ import annotations

import pytest

from autowsgr.combat.plan import _MODE_SPECS, MODE_TRANSITIONS, CombatMode
from autowsgr.combat.state import CombatPhase, ModeCategory, build_transitions, resolve_successors


class TestResolveSuccessors:
    """状态转移解析测试。"""

    def test_normal_proceed_yes(self):
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        result = resolve_successors(normal, CombatPhase.PROCEED, 'yes')
        assert CombatPhase.FIGHT_CONDITION in result
        assert CombatPhase.MAP_PAGE in result

    def test_normal_proceed_no(self):
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        result = resolve_successors(normal, CombatPhase.PROCEED, 'no')
        assert result == [CombatPhase.MAP_PAGE]

    def test_normal_night_no(self):
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        result = resolve_successors(normal, CombatPhase.NIGHT_PROMPT, 'no')
        assert result == [CombatPhase.RESULT]

    def test_normal_formation_no_branch(self):
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        result = resolve_successors(normal, CombatPhase.FORMATION, '')
        assert CombatPhase.FIGHT_PERIOD in result

    def test_map_after_result_includes_garrison(self):
        """MAP 模式: 驻防 (非必现) 挂在结算共同后继 after_result 上,
        掉落/无掉落路径都可能弹出; 取消驻防 = 强制回港, 只到结束页。"""
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        for phase in (CombatPhase.RESULT, CombatPhase.EXP_SETTLEMENT, CombatPhase.GET_SHIP):
            result = resolve_successors(normal, phase, '')
            assert CombatPhase.GARRISON in result, f'{phase.name} 后继应含 GARRISON'
        assert resolve_successors(normal, CombatPhase.GARRISON, '') == [CombatPhase.MAP_PAGE]

    def test_battle_transitions(self):
        battle = MODE_TRANSITIONS[CombatMode.BATTLE]
        # SINGLE 模式无 PROCEED，直接从 START_FIGHT 开始
        result = resolve_successors(battle, CombatPhase.START_FIGHT, '')
        assert CombatPhase.SPOT_ENEMY_SUCCESS in result
        assert CombatPhase.FORMATION in result

    def test_exercise_transitions(self):
        exercise = MODE_TRANSITIONS[CombatMode.EXERCISE]
        # 演习 (快速穿行): RESULT 直达结束页, 经验页同为终点
        result = resolve_successors(exercise, CombatPhase.RESULT, '')
        assert result == [CombatPhase.EXERCISE_PAGE]
        result = resolve_successors(exercise, CombatPhase.EXP_SETTLEMENT, '')
        assert result == [CombatPhase.EXERCISE_PAGE]

    def test_exercise_transitions_slow(self):
        """慢速 (collect_result_info=True): 经验页入状态机逐页推进。

        #558 起 RESULT 候选保留穿透终点: 关闭战果页的点击可能跨过经验页
        直达结束页 (见 state.py _build_single_transitions)。
        """
        exercise = build_transitions(
            ModeCategory.SINGLE, CombatPhase.EXERCISE_PAGE, collect_result_info=True
        )
        # RESULT 首选落点仍是 EXP_SETTLEMENT (逐页推进), 另含穿透终点兜底
        assert resolve_successors(exercise, CombatPhase.RESULT, '') == [
            CombatPhase.EXP_SETTLEMENT,
            CombatPhase.EXERCISE_PAGE,
        ]
        assert resolve_successors(exercise, CombatPhase.EXP_SETTLEMENT, '') == [
            CombatPhase.EXERCISE_PAGE
        ]

    def test_normal_result_passes_through_exp(self):
        """MAP 类 (快速穿行): 经验页是过渡页, RESULT 的后继直达
        掉落/继续前进/终态页, 不经过 EXP_SETTLEMENT。"""
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        result = resolve_successors(normal, CombatPhase.RESULT, '')
        assert CombatPhase.EXP_SETTLEMENT not in result
        assert CombatPhase.PROCEED in result
        assert CombatPhase.MAP_PAGE in result
        assert CombatPhase.GET_SHIP in result

    def test_normal_result_only_reaches_exp_when_slow(self):
        """MAP 类 (慢速): RESULT 首选经验结算页, 后续从经验页到达掉落/前进/终态。

        #558 起 RESULT 候选额外保留穿透落点 (点击可能跨过经验页直达掉落/前进页),
        见 state.py _build_map_transitions。
        """
        normal = build_transitions(ModeCategory.MAP, CombatPhase.MAP_PAGE, collect_result_info=True)
        result = resolve_successors(normal, CombatPhase.RESULT, '')
        assert result[0] == CombatPhase.EXP_SETTLEMENT  # 期望落点仍为首选
        assert CombatPhase.PROCEED in result  # 穿透候选兜底 (防 7.5s 超时)
        after_exp = resolve_successors(normal, CombatPhase.EXP_SETTLEMENT, '')
        assert CombatPhase.PROCEED in after_exp
        assert CombatPhase.MAP_PAGE in after_exp
        assert CombatPhase.GET_SHIP in after_exp

    def test_unknown_phase_raises(self):
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        with pytest.raises(KeyError):
            resolve_successors(normal, CombatPhase.EXERCISE_PAGE, '')

    def test_spot_enemy_retreat_branch(self):
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        result = resolve_successors(normal, CombatPhase.SPOT_ENEMY_SUCCESS, 'retreat')
        assert result == [CombatPhase.MAP_PAGE]

    def test_spot_enemy_fight_branch(self):
        normal = MODE_TRANSITIONS[CombatMode.NORMAL]
        result = resolve_successors(normal, CombatPhase.SPOT_ENEMY_SUCCESS, 'fight')
        assert CombatPhase.FORMATION in result
        assert CombatPhase.MISSILE_ANIMATION in result

    def test_build_transitions_categories(self):
        """ModeCategory + build_transitions 一致性检查。"""
        for cat, ep in _MODE_SPECS.values():
            t = build_transitions(cat, ep)
            # 核心循环必须存在
            assert CombatPhase.FIGHT_PERIOD in t
            assert CombatPhase.NIGHT_PROMPT in t
            # MAP 模式有导弹支援和战況选择
            if cat == ModeCategory.MAP:
                assert CombatPhase.MISSILE_ANIMATION in t
                assert CombatPhase.FIGHT_CONDITION in t
            else:
                assert CombatPhase.MISSILE_ANIMATION not in t
                assert CombatPhase.FIGHT_CONDITION not in t

    def test_dict_branch_unknown_action_fallback(self) -> None:
        t = build_transitions(ModeCategory.MAP, CombatPhase.MAP_PAGE)
        result = resolve_successors(t, CombatPhase.PROCEED, 'unknown')
        # fallback 到第一个分支值
        assert len(result) > 0

    def test_key_error_missing_phase(self) -> None:
        t = build_transitions(ModeCategory.SINGLE, None)
        with pytest.raises(KeyError):
            resolve_successors(t, CombatPhase.MAP_PAGE, '')


class TestBuildTransitions:
    """build_transitions 测试。"""

    def test_map_category_returns_dict(self) -> None:
        result = build_transitions(ModeCategory.MAP, CombatPhase.MAP_PAGE)
        assert isinstance(result, dict)
        assert CombatPhase.START_FIGHT in result

    def test_single_category_returns_dict(self) -> None:
        result = build_transitions(ModeCategory.SINGLE, None)
        assert isinstance(result, dict)
        assert CombatPhase.START_FIGHT in result

    def test_map_proceed_branch(self) -> None:
        t = build_transitions(ModeCategory.MAP, CombatPhase.MAP_PAGE)
        proceed = t[CombatPhase.PROCEED]
        assert isinstance(proceed, dict)
        assert 'yes' in proceed
        assert 'no' in proceed

    def test_map_spot_enemy_branch(self) -> None:
        t = build_transitions(ModeCategory.MAP, CombatPhase.MAP_PAGE)
        spot = t[CombatPhase.SPOT_ENEMY_SUCCESS]
        assert isinstance(spot, dict)
        assert 'fight' in spot
        assert 'detour' in spot
        assert 'retreat' in spot

    def test_single_no_end_page_result_termination(self) -> None:
        t = build_transitions(ModeCategory.SINGLE, None)
        assert CombatPhase.RESULT not in t or t[CombatPhase.RESULT] == []

    def test_single_with_end_page(self) -> None:
        t = build_transitions(ModeCategory.SINGLE, CombatPhase.EXERCISE_PAGE)
        assert CombatPhase.RESULT in t
        assert CombatPhase.EXERCISE_PAGE in t[CombatPhase.RESULT]
