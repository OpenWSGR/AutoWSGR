"""每次调度至多一次出击，按任务页进度对账。"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from autowsgr.ops.navigate import goto_page
from autowsgr.ops.normal_fight import NormalFightRunner, get_normal_fight_plan
from autowsgr.types import PageName, RepairMode
from autowsgr.ui.mission_page import MissionPage, MissionPanel
from autowsgr.ui.mission_page.data import PANEL_LIST
from autowsgr.ui.tabbed_page import get_active_tab_index


if TYPE_CHECKING:
    from autowsgr.combat import CombatPlan
    from autowsgr.context import GameContext
    from autowsgr.infra.config import WeeklyFleet


def progress(ctx: GameContext) -> dict[int, int]:
    goto_page(ctx, PageName.MISSION)
    page = MissionPage(ctx)
    result = {}
    for row in page.recognize_all_missions(MissionPanel.WEEKLY):
        m = re.fullmatch(r'旗舰击破[(（]([1-9]|10)图[)）]', row.raw_text)
        if m and row.confidence >= 0.92 and (row.claimable or 0 <= row.progress <= 100):
            result[int(m[1])] = 100 if row.claimable else row.progress
    screen = ctx.ctrl.screenshot()
    if not page.is_current_page(screen) or get_active_tab_index(screen) != PANEL_LIST.index(
        MissionPanel.WEEKLY
    ):
        raise RuntimeError('周常标签未确认')
    goto_page(ctx, PageName.MAIN)
    return result


def plan_for(chapter: int, fleet: WeeklyFleet) -> CombatPlan:
    if (
        not 1 <= chapter <= 10
        or any(not n.strip() for n in fleet.ships)
        or len(set(fleet.ships)) != len(fleet.ships)
    ):
        raise ValueError('周常章节或编队不合法')
    path = (
        Path(__file__).resolve().parents[1]
        / 'data'
        / 'plan'
        / 'normal_fight'
        / f'{chapter}周常.yaml'
    )
    plan = get_normal_fight_plan(str(path))
    plan.fleet_id = fleet.fleet_id
    plan.fleet = None
    plan.fleet_presets = None
    plan.repair_mode = [RepairMode.repairing] * 6
    for node in [plan.default_node, *plan.nodes.values()]:
        node.proceed_stop = [RepairMode.moderate_damage] * 6
    return plan


def week() -> str:
    day = datetime.now(timezone(timedelta(hours=8))).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def claim(ctx: GameContext, chapter: int) -> None:
    goto_page(ctx, PageName.MISSION)
    page = MissionPage(ctx)
    page.switch_panel(MissionPanel.WEEKLY)
    screen = ctx.ctrl.screenshot()
    if (
        page.is_current_page(screen)
        and get_active_tab_index(screen) == PANEL_LIST.index(MissionPanel.WEEKLY)
        and any(
            x.claimable
            and x.confidence >= 0.92
            and x.raw_text.replace('（', '(').replace('）', ')') == f'旗舰击破({chapter}图)'
            for x in page.recognize_missions(screen)
        )
    ):
        page.collect_rewards()
    goto_page(ctx, PageName.MAIN)


def tick(ctx: GameContext, path: Path) -> None:
    cfg = ctx.config.daily_automation
    if not cfg or not cfg.weekly_chapters:
        return
    if ctx.config.dock_full_destroy or ctx.config.dock_full_mode != 0 or cfg.auto_normal_fight:
        raise ValueError('周常要求关闭满仓处理和其他常规出击')
    key = week()
    before = progress(ctx)
    if not before or before != progress(ctx) or week() != key:
        return
    db = sqlite3.connect(path)
    try:
        db.execute(
            'CREATE TABLE IF NOT EXISTS weekly (week TEXT, chapter INTEGER, pct INTEGER, tries INTEGER, pending INTEGER, PRIMARY KEY(week,chapter))'
        )
        for chapter, fleet in cfg.weekly_chapters.items():
            pct = before.get(chapter)
            if pct is None or pct == 100:
                if pct == 100 and cfg.auto_gain_bonus:
                    claim(ctx, chapter)
                continue
            plan = plan_for(chapter, fleet)
            with db:
                db.execute('BEGIN IMMEDIATE')
                last = db.execute(
                    'SELECT pct,tries,pending FROM weekly WHERE week=? AND chapter=?',
                    (key, chapter),
                ).fetchone()
                if last and (pct < last[0] or (pct == last[0] and (last[2] or last[1] >= 3))):
                    continue
                if ctx.stop_event.is_set() or week() != key:
                    return
                tries = last[1] + 1 if last and last[0] == pct else 1
                db.execute(
                    'INSERT OR REPLACE INTO weekly VALUES (?,?,?,?,1)', (key, chapter, pct, tries)
                )
            NormalFightRunner(
                ctx, plan, fleet_id=fleet.fleet_id, verified_roster=tuple(fleet.ships)
            ).run()
            if ctx.stop_event.is_set() or week() != key:
                return
            after = progress(ctx)
            if after != progress(ctx) or after.get(chapter, -1) < pct:
                return
            if after[chapter] == 100 and cfg.auto_gain_bonus:
                claim(ctx, chapter)
            with db:
                db.execute(
                    'UPDATE weekly SET pending=0 WHERE week=? AND chapter=? AND pct=?',
                    (key, chapter, pct),
                )
            return
    finally:
        db.close()
