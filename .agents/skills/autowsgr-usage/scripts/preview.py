"""离线预览 AutoWSGR 配置和出击计划，不启动调度器或连接设备。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from autowsgr.combat.fleet import resolve_fleet_selection
from autowsgr.infra import UserConfig
from autowsgr.ops.normal_fight import get_normal_fight_plan
from autowsgr.types import DockFullAction
from autowsgr.ui.battle.constants import CLICK_FLEET


def preview_plan(config: UserConfig, name: str, fleet_id: int | None = None) -> dict:
    """复用调度器的计划查找、舰队优先级和达标条件。"""
    plan = get_normal_fight_plan(name, plan_root=config.plan_root)
    fleet = resolve_fleet_selection(plan, fleet_id=fleet_id or plan.fleet_id or 1)
    if fleet.fleet_id not in CLICK_FLEET:
        msg = f'出征准备页无法选择第 {fleet.fleet_id} 舰队'
        raise ValueError(msg)
    # 与 NormalFightRunner 的实际出征准备一致，修理阈值取全队最小值。
    modes = plan.repair_mode
    return {
        'name': name,
        'selected_nodes': plan.selected_nodes,
        'repair_mode': min(modes).value if isinstance(modes, list) else modes.value,
        'event': plan.event_name,
        'chapter': plan.chapter,
        'map': f'{plan.map_id}{plan.entrance or ""}',
        'fleet_id': fleet.fleet_id,
        'fleet_source': fleet.source.value,
        'primary_names': fleet.primary_names,
        'grades': {c.node: c.grade for c in plan.conditions},
    }


def preview(config: UserConfig, plan: str | None = None, fleet_id: int | None = None) -> dict:
    # 只列出与执行范围有关的字段，不输出设备地址、日志设置或配置原文。
    data = config.model_dump(
        mode='json',
        include={
            'repair_manually',
            'quick_repair_threshold_seconds',
            'bathroom_count',
            'intensify',
            'destroy_ship_types',
            'remove_equipment_mode',
            'decisive_battle',
            'daily_automation',
        },
    )
    mode = config.dock_full_mode
    if mode is None:
        mode = DockFullAction.destroy if config.dock_full_destroy else DockFullAction.disable
    data['dock_full_mode'] = int(mode)
    data['dock_full_action'] = mode.name
    data['destroy_ship_work_mode'] = config.destroy_ship_work_mode.name
    data['emulator_type'] = config.emulator.type.value
    data['emulator_auto_restart'] = config.emulator.auto_restart
    data['emulator_max_fps'] = config.emulator.max_fps
    data['game_app'] = config.account.game_app.value
    if plan is not None:
        data.pop('daily_automation')
        data['plan'] = preview_plan(config, plan, fleet_id)
    elif (daily := config.daily_automation) and daily.auto_normal_fight:
        data['daily_automation']['normal_fight_tasks'] = [
            {
                **preview_plan(config, task.name, task.fleet_id),
                'times': task.times,
                'unlimited': task.times is None,
            }
            for task in daily.normal_fight_tasks
        ]
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True, help='实际使用的配置文件')
    parser.add_argument('--plan', help='只解析指定出击计划，跳过日常计划列表')
    parser.add_argument(
        '--fleet-id', type=int, choices=tuple(CLICK_FLEET), help='单独预览时指定舰队'
    )
    args = parser.parse_args()
    if args.fleet_id is not None and args.plan is None:
        parser.error('--fleet-id 仅用于 --plan，日常任务使用各自的舰队号')
    result = preview(UserConfig.from_yaml(args.config), args.plan, args.fleet_id)
    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
