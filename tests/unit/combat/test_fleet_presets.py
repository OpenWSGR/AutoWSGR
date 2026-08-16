"""出征计划中的舰队预设解析。"""

from __future__ import annotations

import pytest

from autowsgr.combat.fleet import FleetSlotRule, ShipSelector
from autowsgr.combat.plan import CombatPlan
from autowsgr.types import ShipType


class TestFleetPresetsParsing:
    """fleet_presets 解析测试。"""

    def test_missing_presets_keeps_legacy_fleet(self):
        """未配置预设时，旧 fleet 字段保持不变。"""
        plan = CombatPlan.from_dict({'fleet': ['飞龙', 'U-1206']})
        assert plan.fleet == ['飞龙', 'U-1206']
        assert plan.fleet_presets is None

    @pytest.mark.parametrize('invalid_presets', [{}, 'preset', 1])
    def test_presets_must_be_list(self, invalid_presets: object):
        """fleet_presets 顶层必须使用列表。"""
        with pytest.raises(TypeError, match='fleet_presets 必须是列表'):
            CombatPlan.from_dict({'fleet_presets': invalid_presets})

    def test_empty_presets_is_preserved(self):
        """空列表由上层决定业务含义。"""
        plan = CombatPlan.from_dict({'fleet_presets': []})
        assert plan.fleet_presets == ()

    def test_preset_content_is_normalized(self):
        """旧字符串候选保留为有序候选规则。"""
        plan = CombatPlan.from_dict(
            {
                'fleet_presets': [
                    {
                        'name': ' 测试舰队 ',
                        'ships': [
                            ' 飞龙·改 ',
                            {
                                'candidates': [' 岛风 ', '黑潮', '岛风'],
                                'ship_type': ' dd ',
                                'min_level': 100,
                            },
                        ],
                    },
                ],
            },
        )

        assert plan.fleet_presets is not None
        preset = plan.fleet_presets[0]
        assert preset.name == '测试舰队'
        assert preset.slots[0] == FleetSlotRule(primary=ShipSelector(name='飞龙·改'))
        assert preset.slots[1] == FleetSlotRule(
            candidates=(
                ShipSelector(name='岛风', ship_types=(ShipType.DD,), min_level=100),
                ShipSelector(name='黑潮', ship_types=(ShipType.DD,), min_level=100),
            ),
        )

    def test_independent_candidate_rules_are_preserved(self):
        """主选和每个备选分别保留自己的舰种及等级范围。"""
        plan = CombatPlan.from_dict(
            {
                'fleet_presets': [
                    {
                        'name': '潜艇队',
                        'ships': [
                            {
                                'name': 'U-47',
                                'ship_type': ['SS', 'SSG'],
                                'min_level': 100,
                                'max_level': 110,
                                'candidates': [
                                    {
                                        'name': 'U-96',
                                        'ship_type': ['SS'],
                                        'min_level': 90,
                                        'max_level': 105,
                                    },
                                    {
                                        'name': 'U-47',
                                        'ship_type': ['SS'],
                                        'min_level': 100,
                                        'max_level': 110,
                                    },
                                ],
                            },
                        ],
                    },
                ],
            },
        )

        assert plan.fleet_presets is not None
        slot = plan.fleet_presets[0].slots[0]
        assert slot.primary == ShipSelector(
            name='U-47',
            ship_types=(ShipType.SS, ShipType.SSG),
            min_level=100,
            max_level=110,
        )
        assert slot.candidates == (
            ShipSelector(
                name='U-96',
                ship_types=(ShipType.SS,),
                min_level=90,
                max_level=105,
            ),
            ShipSelector(
                name='U-47',
                ship_types=(ShipType.SS,),
                min_level=100,
                max_level=110,
            ),
        )

    def test_candidate_only_slots_are_preserved(self):
        """结构化纯备选位置不把第一候选提升为严格主选。"""
        plan = CombatPlan.from_dict(
            {
                'fleet_presets': [
                    {
                        'name': '纯备选',
                        'ships': [
                            {
                                'candidates': [
                                    {'name': ' 胡德 ', 'ship_type': ['BC']},
                                    {
                                        'name': '扶桑',
                                        'ship_type': ['BB'],
                                        'min_level': 80,
                                        'max_level': 110,
                                    },
                                ],
                            },
                        ],
                    },
                ],
            },
        )

        assert plan.fleet_presets is not None
        slot = plan.fleet_presets[0].slots[0]
        assert slot.primary is None
        assert slot.candidates == (
            ShipSelector(
                name='胡德',
                ship_types=(ShipType.BC,),
            ),
            ShipSelector(
                name='扶桑',
                ship_types=(ShipType.BB,),
                min_level=80,
                max_level=110,
            ),
        )

    def test_slot_fields_are_converted_to_domain_model(self):
        """解析阶段把槽位字段转换成 canonical model。"""
        plan = CombatPlan.from_dict(
            {
                'fleet_presets': [
                    {
                        'ships': [
                            {'name': '契卡洛夫', 'max_level': 110},
                        ],
                    },
                ],
            },
        )
        assert plan.fleet_presets is not None
        assert plan.fleet_presets[0].slots == (
            FleetSlotRule(
                primary=ShipSelector(name='契卡洛夫', max_level=110),
            ),
        )

    def test_legacy_candidate_only_keeps_search_name_on_each_candidate(self):
        """旧字符串候选不提升主选，槽位搜索名不改变候选身份。"""
        plan = CombatPlan.from_dict(
            {
                'fleet_presets': [
                    {
                        'ships': [
                            {
                                'search_name': '契卡洛夫',
                                'candidates': ['85工程', '岛风'],
                            },
                        ],
                    },
                ],
            },
        )

        assert plan.fleet_presets is not None
        slot = plan.fleet_presets[0].slots[0]
        assert slot.primary is None
        assert [candidate.name for candidate in slot.candidates] == ['85工程', '岛风']

    def test_same_name_candidates_keep_distinct_rules_and_order(self):
        plan = CombatPlan.from_dict(
            {
                'fleet_presets': [
                    {
                        'ships': [
                            {
                                'candidates': [
                                    {'name': '大淀', 'search_name': '大淀'},
                                    {'name': '大淀', 'search_name': '大淀·改'},
                                ],
                            },
                        ],
                    },
                ],
            },
        )

        assert plan.fleet_presets is not None
        assert plan.fleet_presets[0].slots[0].candidates == (
            ShipSelector(name='大淀', search_name='大淀'),
            ShipSelector(name='大淀', search_name='大淀·改'),
        )
