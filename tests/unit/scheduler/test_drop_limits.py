"""日常掉落上限：只替换设备边界，经过真实触发器和出击入口。"""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.combat import CombatPlan, CombatResult
from autowsgr.combat.actions import get_ship_drop
from autowsgr.combat.engine import CombatEngine
from autowsgr.combat.history import CombatEvent, EventType
from autowsgr.combat.recognizer import CombatRecognizer
from autowsgr.combat.state import CombatPhase
from autowsgr.context import GameContext
from autowsgr.image_resources import TemplateKey
from autowsgr.infra.config import DailyAutomationConfig
from autowsgr.ops.normal_fight import NormalFightRunner
from autowsgr.scheduler import run_yaml_plan
from autowsgr.scheduler.scheduler import FightTask, TaskScheduler
from autowsgr.scheduler.triggers import NormalFightPlan, NormalFightTrigger
from autowsgr.types import ConditionFlag
from autowsgr.ui import MapPage
from autowsgr.ui.map.panels import LootShipCount
from autowsgr.vision import ROI, ImageChecker
from autowsgr.vision.ocr import FastOCREngine, OCRResult
from autowsgr.vision.ocr_rules import set_user_ship_name_corrections


@pytest.fixture
def panel(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    page = MagicMock()
    for module in ('autowsgr.ui', 'autowsgr.ops.normal_fight'):
        monkeypatch.setattr(f'{module}.MapPage', lambda _ctx: page)
    for module in ('autowsgr.ops', 'autowsgr.ops.normal_fight'):
        monkeypatch.setattr(f'{module}.goto_page', lambda *_args: None)
    monkeypatch.setattr('time.sleep', lambda _delay: None)
    monkeypatch.setattr(NormalFightRunner, '_enter_event', page.enter_event)
    monkeypatch.setattr(NormalFightRunner, '_prepare_for_battle', page.start_battle)
    monkeypatch.setattr(NormalFightRunner, '_do_combat', page.combat)
    page.combat.return_value = CombatResult(flag=ConditionFlag.OPERATION_SUCCESS)
    return page


def _daily(
    *, ship: bool = False, loot: bool = False, event: bool = False
) -> tuple[GameContext, TaskScheduler, NormalFightPlan]:
    daily = DailyAutomationConfig(stop_max_ship=ship, stop_max_loot=loot)
    ctx = GameContext(ctrl=MagicMock(), config=MagicMock(daily_automation=daily), ocr=MagicMock())
    plan = NormalFightPlan(
        name='test',
        fleet_id=1,
        target=2,
        factory=lambda c: NormalFightRunner(c, CombatPlan(chapter='E' if event else 1)),
    )
    trigger = NormalFightTrigger(
        priority=100, name='常规战', plans=[plan], stop_max_ship=ship, stop_max_loot=loot
    )
    scheduler = TaskScheduler(ctx).register_trigger(trigger)
    return ctx, scheduler, plan


@pytest.mark.parametrize(
    ('ship', 'loot', 'counts', 'reason'),
    [
        (False, False, LootShipCount(ship=0), None),
        (True, False, LootShipCount(ship=0), None),
        (False, True, LootShipCount(ship=0), '战利品'),
        (True, True, LootShipCount(ship=0), '战利品'),
        (True, False, LootShipCount(loot=0), '舰船'),
        (False, True, LootShipCount(loot=0), None),
        (True, True, LootShipCount(ship=0, loot=0), None),
        # 一次性计划参与启动校准，但不继承日常触发器的停止上限。
        (True, True, LootShipCount(ship=500, loot=50), None),
    ],
)
def test_yaml_plan_calibration(
    panel: MagicMock, ship: bool, loot: bool, counts: LootShipCount, reason: str | None
) -> None:
    ctx, _, _ = _daily(ship=ship, loot=loot)
    panel.get_loot_and_ship_count.return_value = counts
    # 一旦进入空闲循环就终止测试，避免回归时一直等待。
    with patch(
        'autowsgr.ops.startup.handle_daily_overlays', side_effect=lambda c: c.stop_event.set()
    ) as idle:
        if reason:
            with pytest.raises(RuntimeError, match=f'已禁用.*{reason}'):
                run_yaml_plan(ctx, '9-2速刷胖次')
            panel.enter_sortie.assert_not_called()
            panel.start_battle.assert_not_called()
            assert panel.get_loot_and_ship_count.call_count == 1
        else:
            run_yaml_plan(ctx, '9-2速刷胖次', times=2)
            assert panel.start_battle.call_count == 2
            assert panel.get_loot_and_ship_count.call_count == 2 + int(ship or loot)
    idle.assert_not_called()
    assert ctx.stop_event.is_set()


@pytest.mark.parametrize('times', [0, -1])
def test_exhausted_yaml_plan_ignores_missing_loot(panel: MagicMock, times: int) -> None:
    ctx, _, _ = _daily(loot=True)
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=0)
    with patch.object(ctx.stop_event, 'wait', side_effect=AssertionError('次数已耗尽仍在等待')):
        assert run_yaml_plan(ctx, '9-2速刷胖次', times=times) == []
    panel.get_loot_and_ship_count.assert_called_once()
    panel.enter_sortie.assert_not_called()
    panel.start_battle.assert_not_called()
    assert ctx.stop_event.is_set()


@pytest.mark.parametrize('before_start', [True, False])
def test_yaml_plan_stop_takes_precedence_over_missing_loot(
    panel: MagicMock, before_start: bool
) -> None:
    ctx, _, _ = _daily(loot=True)

    def cancel() -> LootShipCount:
        ctx.stop_event.set()
        return LootShipCount(ship=0)

    panel.get_loot_and_ship_count.side_effect = cancel
    if before_start:
        ctx.stop_event.set()
    assert run_yaml_plan(ctx, '9-2速刷胖次') == []
    assert ctx.stop_event.is_set()
    assert panel.get_loot_and_ship_count.call_count == int(not before_start)
    panel.enter_sortie.assert_not_called()


def test_yaml_plan_propagates_interrupt_during_calibration(panel: MagicMock) -> None:
    ctx, _, _ = _daily(loot=True)
    panel.get_loot_and_ship_count.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        run_yaml_plan(ctx, '9-2速刷胖次')
    assert ctx.stop_event.is_set()
    panel.enter_sortie.assert_not_called()


def test_yaml_plan_stops_when_dock_full(panel: MagicMock) -> None:
    ctx, _, _ = _daily()
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=0)
    panel.combat.return_value = CombatResult(flag=ConditionFlag.DOCK_FULL)
    with (
        patch.object(ctx.config, 'dock_full_mode', 0),
        patch.object(ctx.stop_event, 'wait', side_effect=AssertionError('满仓后仍在等待')),
    ):
        run_yaml_plan(ctx, '9-2速刷胖次', times=2)
    panel.start_battle.assert_called_once()
    assert ctx.stop_event.is_set()


def test_yaml_plan_retries_transient_failure_after_backoff(panel: MagicMock) -> None:
    ctx, _, _ = _daily()
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=0)
    panel.combat.side_effect = [
        RuntimeError('暂时失败'),
        CombatResult(flag=ConditionFlag.OPERATION_SUCCESS),
    ]
    now = 0.0

    def wait(delay: float) -> bool:
        nonlocal now
        now += delay
        assert now <= 60
        return False

    with (
        patch('autowsgr.scheduler.triggers.time') as clock,
        patch('autowsgr.ops.startup.handle_daily_overlays'),
        patch.object(ctx.stop_event, 'wait', wait),
    ):
        clock.monotonic.side_effect = lambda: now
        run_yaml_plan(ctx, '9-2速刷胖次')
    assert now == 60
    assert panel.start_battle.call_count == 2
    assert ctx.stop_event.is_set()


def test_daily_keeps_other_tasks_after_failed_calibration(panel: MagicMock) -> None:
    ctx, scheduler, plan = _daily(loot=True)
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=0)
    other = MagicMock()
    other.run.side_effect = ctx.stop_event.set
    scheduler._enqueue(other)
    scheduler.run_daily()
    other.run.assert_called_once()
    assert plan.completed == 0
    panel.enter_sortie.assert_not_called()


@pytest.mark.parametrize(
    ('ship', 'loot', 'counts', 'allowed'),
    [
        (True, False, LootShipCount(loot=0), False),
        (False, True, LootShipCount(ship=0), False),
        (True, True, LootShipCount(ship=0), False),
        (True, False, LootShipCount(ship=0), True),
        (False, True, LootShipCount(loot=0), True),
        (True, True, LootShipCount(loot=0, ship=0), True),
    ],
)
def test_startup_requires_only_enabled_counters(
    panel: MagicMock, ship: bool, loot: bool, counts: LootShipCount, allowed: bool
) -> None:
    ctx, scheduler, plan = _daily(ship=ship, loot=loot)
    ctx.dropped_ship_count = ctx.dropped_loot_count = 1
    panel.get_loot_and_ship_count.side_effect = [
        counts,
        counts if allowed else LootShipCount(ship=0, loot=0),
    ]
    scheduler._sync_initial_counts()
    assert scheduler._run_ready() is allowed
    assert plan.completed == int(allowed)


@pytest.mark.parametrize('event', [False, True])
@pytest.mark.parametrize('ship', [False, True])
def test_limit_rechecked_before_sortie_and_reset_next_day(
    panel: MagicMock, ship: bool, event: bool
) -> None:
    ctx, scheduler, plan = _daily(ship=ship, loot=not ship, event=event)
    ctx.dropped_ship_count, ctx.dropped_loot_count = 499, 49
    panel.get_loot_and_ship_count.return_value = (
        LootShipCount(ship=500) if ship else LootShipCount(loot=50)
    )
    other = SimpleNamespace(
        run=MagicMock(return_value=CombatResult(flag=ConditionFlag.OPERATION_SUCCESS))
    )
    scheduler._enqueue(FightTask(runner=other, priority=200))
    assert scheduler._run_ready()
    panel.enter_sortie.assert_not_called()
    panel.enter_event.assert_not_called()
    panel.start_battle.assert_not_called()
    assert plan.completed == 0
    assert (ctx.dropped_ship_count if ship else ctx.dropped_loot_count) == (500 if ship else 50)
    assert scheduler._run_ready()
    other.run.assert_called_once()
    assert not scheduler._run_ready()
    scheduler._last_date -= timedelta(days=1)
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=0, loot=0)
    assert scheduler._run_ready()
    panel.start_battle.assert_called_once()
    assert plan.completed == 1


@pytest.mark.parametrize('event', [False, True])
def test_missing_fresh_count_does_not_use_cached_zero(panel: MagicMock, event: bool) -> None:
    _, scheduler, plan = _daily(loot=True, event=event)
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=1)
    assert scheduler._run_ready()
    panel.start_battle.assert_not_called()
    assert plan.completed == 0
    assert not scheduler._run_ready()  # 识别失败走现有退避，不空转


def _fast_ocr(tasker: MagicMock) -> FastOCREngine:
    engine = FastOCREngine.__new__(FastOCREngine)
    engine._tasker = tasker
    engine._recognition_type = MagicMock()
    engine._ocr_options_type = MagicMock()
    engine._threshold = 0.3
    return engine


@pytest.mark.parametrize('ship', [True, False])
@pytest.mark.parametrize('startup', [True, False])
@pytest.mark.parametrize('failed_enabled', [True, False])
def test_fastocr_job_failure_is_local_to_its_counter(
    panel: MagicMock, ship: bool, startup: bool, failed_enabled: bool
) -> None:
    ctx, scheduler, plan = _daily(ship=ship, loot=not ship)
    ctrl = MagicMock()
    ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    ctx.ctrl = ctrl
    tasker = MagicMock()
    ctx.ocr = _fast_ocr(tasker)
    panel.get_loot_and_ship_count = MapPage(ctx).get_loot_and_ship_count
    failed_ship = ship == failed_enabled
    # 分别触发任务失败和任务成功但没有识别详情这两种 RuntimeError。
    failed = MagicMock(succeeded=failed_ship)
    failed.get.return_value = None
    raw = SimpleNamespace(text='0/50' if failed_ship else '0/500', score=1.0, box=[1, 2, 10, 4])
    valid = MagicMock(succeeded=True)
    valid.get.return_value.nodes = [
        SimpleNamespace(recognition=SimpleNamespace(filtered_results=[raw]))
    ]
    pair = [valid, failed] if failed_ship else [failed, valid]
    tasker.post_recognition.return_value.wait.side_effect = pair * 2
    ctx.dropped_ship_count = ctx.dropped_loot_count = 1
    if startup:
        scheduler._sync_initial_counts()
    assert scheduler._run_ready() == (not startup or not failed_enabled)
    assert plan.completed == int(not failed_enabled)
    if failed_enabled:
        panel.start_battle.assert_not_called()
        assert not scheduler._run_ready()
    else:
        panel.start_battle.assert_called_once()
        assert (ctx.dropped_ship_count if ship else ctx.dropped_loot_count) == 0


def test_calibration_navigation_failure_is_not_a_valid_read(panel: MagicMock) -> None:
    _, scheduler, plan = _daily(ship=True)
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=0)
    with patch('autowsgr.ops.goto_page', side_effect=[None, RuntimeError('回港失败')]):
        scheduler._sync_initial_counts()
    assert not scheduler._run_ready()
    assert plan.completed == 0
    panel.start_battle.assert_not_called()


@pytest.mark.parametrize('guarded', [False, True])
@pytest.mark.parametrize('failure', ['missing_engine', 'engine', 'screenshot'])
def test_panel_failure_stops_before_sortie(panel: MagicMock, failure: str, guarded: bool) -> None:
    ctx, scheduler, plan = _daily(ship=guarded)
    ctrl = MagicMock()
    ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    ctx.ctrl = ctrl
    ocr = MagicMock()
    ctx.ocr = ocr
    if failure == 'missing_engine':
        ctx.ocr = None
    elif failure == 'screenshot':
        ctrl.screenshot.side_effect = RuntimeError('设备已断开')
    else:
        ocr.recognize_single.side_effect = RuntimeError('引擎不可用')
    panel.get_loot_and_ship_count = MapPage(ctx).get_loot_and_ship_count
    with pytest.raises(RuntimeError):
        panel.get_loot_and_ship_count()
    assert scheduler._run_ready()
    panel.start_battle.assert_not_called()
    assert plan.completed == 0
    assert not scheduler._run_ready()


def test_unlimited_event_skips_normal_panel(panel: MagicMock) -> None:
    _, scheduler, plan = _daily(event=True)
    assert scheduler._run_ready()
    panel.get_loot_and_ship_count.assert_not_called()
    panel.enter_event.assert_called_once()
    assert plan.completed == 1


def test_loot_is_read_from_panel_not_guessed_from_drop(panel: MagicMock) -> None:
    ctx, scheduler, plan = _daily(loot=True)
    panel.get_loot_and_ship_count.side_effect = [LootShipCount(loot=49), LootShipCount(loot=50)]
    panel.combat.return_value.history.add(CombatEvent(EventType.GET_SHIP))
    assert scheduler._run_ready()
    assert ctx.dropped_loot_count == 49
    assert scheduler._run_ready()
    assert ctx.dropped_loot_count == 50
    assert not scheduler._run_ready()
    assert plan.completed == 1
    panel.start_battle.assert_called_once()


@pytest.mark.parametrize('slow', [False, True])
@pytest.mark.parametrize(
    ('menu', 'item_pos', 'text', 'ship_type', 'expected'),
    [
        (True, None, '空想', '', '空想'),
        (True, None, '空想', '驱逐舰', '空想'),
        (True, (753, 165), '空想', '驱逐舰', '空想'),
        (True, (753, 165), '赤城', '航空母舰', '赤城'),
        (True, (753, 165), 'S-189', '潜水艇', 'S-189'),
        (True, (753, 165), 'U-10', '潜水艇', 'U-10'),
        (True, None, 'S-189', '潜水艇', 'S-189'),
        (True, None, 'U-10', '潜水艇', 'U-10'),
        (True, None, '核心', '驱逐舰', ''),
        (True, None, '驱逐核心', '驱逐舰', ''),
        (True, None, '改造核心', '', ''),
        (True, None, '旧照片', '', ''),
        (True, None, '片|旧照', '', ''),
        (True, (753, 165), '旧照片', '重巡洋舰', ''),
        (True, (753, 165), '驱逐核心', '驱逐舰', ''),
        (True, None, '热心', '驱逐舰', '热心'),
        (True, (753, 165), '热心', '驱逐舰', '热心'),
        (True, None, '长跑训练', '驱逐舰', ''),
        (True, None, '柿', '驱逐舰', '敷波'),
        (True, (753, 165), '柿', '驱逐舰', '敷波'),
        (True, (753, 165), '岚', '驱逐舰', '岚'),
        (True, (784, 151), '岚', '驱逐舰', '岚'),
        (True, (815, 138), '岚', '驱逐舰', '岚'),
        (True, (845, 125), '岚', '驱逐舰', '岚'),
        (True, (845, 165), '岚', '驱逐舰', ''),
        (True, (753, 165), '岚', '航空母舰', ''),
        (True, (753, 165), '赤城', '驱逐舰', ''),
        (True, (753, 165), '柿', '驱逐舰|战列舰', ''),
        (True, (753, 165), '岚|敷波', '驱逐舰', ''),
        (True, (753, 165), '核心', '驱逐舰', ''),
        (True, (753, 165), '岚', '', ''),
        (True, (753, 165), '柚', '驱逐舰', ''),
        (False, (0, 0), '核心', '', ''),
        (False, (753, 165), '柿', '驱逐舰', ''),
        (True, (0, 0), '敷波', '驱逐舰', ''),
    ],
)
def test_drop_template_and_raw_ocr_drive_limit_together(
    panel: MagicMock,
    request: pytest.FixtureRequest,
    *,
    slow: bool,
    menu: bool,
    item_pos: tuple[int, int] | None,
    text: str,
    ship_type: str,
    expected: str,
) -> None:
    ctx, scheduler, plan = _daily(ship=True)
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=499)
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    # 按掉舰页实测布局合成左下菜单和右上稀有度星标，另放物品模板作对照。
    if menu:
        template = TemplateKey.GET_SHIP.templates[0]
        screen[436 : 436 + template.height, 38 : 38 + template.width] = template.image
    if item_pos is not None:
        x, y = item_pos
        template = TemplateKey.GET_ITEM.templates[0]
        screen[y : y + template.height, x : x + template.width] = template.image
    assert CombatRecognizer.identify_current(screen, [CombatPhase.GET_SHIP]) is CombatPhase.GET_SHIP
    ctrl = MagicMock()
    ctrl.screenshot.return_value = screen
    ctx.ctrl = ctrl
    ocr = _fast_ocr(MagicMock())
    ctx.ocr = ocr
    engine = CombatEngine(ctx)
    combat = CombatPlan()
    combat.collect_result_info = slow
    phases = [CombatPhase.RESULT, CombatPhase.GET_SHIP, combat.end_phase]
    # 对照：不看来源，物品文字「核心」也能被真实模糊匹配纠正为舰名「热心」。
    raw = [OCRResult(name, 1.0) for name in text.split('|')]
    types = [OCRResult(kind, 1.0) for kind in ship_type.split('|')]
    if text == '片|旧照':
        # FastOCR 先按顶边排序，右侧的「片」高一个像素时会先返回。
        raw = [OCRResult('片', 0.92, (53, 1, 73, 22)), OCRResult('旧照', 0.98, (12, 2, 52, 23))]
    if text in ('旧照片', '片|旧照'):
        request.addfinalizer(lambda: set_user_ship_name_corrections({}))
        assert set_user_ship_name_corrections({'旧照': '旧金山'}) == 1
    generic = {
        '核心': '热心',
        '驱逐核心': '热心',
        '改造核心': '热心',
        '旧照片': '旧金山',
        '片|旧照': '旧金山',
        '柿': None,
        '柚': None,
    }
    with patch.object(ocr, 'recognize', return_value=raw):
        assert ocr.recognize_ship_name(screen) == generic.get(text, raw[0].text)
    with (
        patch.object(ocr, 'recognize', side_effect=[raw, types]),
        patch.object(engine, '_update_state', side_effect=phases),
        patch.object(engine, '_start_tracking'),
        patch.object(engine, '_click_result_until_closed'),
        patch('autowsgr.combat.handlers.detect_ship_stats', return_value=[]),
        patch('autowsgr.combat.handlers.detect_result_grade', return_value='S'),
        patch('autowsgr.combat.handlers.detect_mvp', return_value=1),
    ):
        panel.combat.side_effect = lambda _stats: engine.fight(combat, [])
        assert scheduler._run_ready()
    assert plan.completed == 1
    # 慢速战果额外读一帧；掉落类型和舰名必须来自同一帧。
    assert ctrl.screenshot.call_count == 1 + int(slow)
    assert sum(e.event_type is EventType.RESULT for e in engine.history.events) == int(slow)
    assert [e.result for e in engine.history.events if e.event_type is EventType.GET_SHIP] == [
        expected
    ]
    assert ctx.dropped_ship_count == (500 if expected else 499)
    assert ctx.dropped_loot_count == 0
    panel.combat.side_effect = None
    assert scheduler._run_ready() is (not expected)
    assert panel.start_battle.call_count == (1 if expected else 2)
    assert panel.get_loot_and_ship_count.call_count == (1 if expected else 2)


def test_item_menu_wins_even_when_star_scores_higher() -> None:
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    item = TemplateKey.GET_ITEM.templates[0]
    menu = TemplateKey.GET_SHIP.templates[0]
    screen[436 : 436 + menu.height, 38 : 38 + menu.width] = menu.image
    screen[165 : 165 + item.height, 753 : 753 + item.width] = item.image
    noise = np.random.default_rng(23).normal(0, 12, item.image.shape)
    screen[410 : 410 + item.height, 12 : 12 + item.width] = np.clip(item.image + noise, 0, 255)
    lower = ImageChecker.find_template(screen, item, roi=ROI(0, 0.7, 0.16, 1), confidence=0.8)
    strongest = ImageChecker.find_template(screen, item, confidence=0.8)
    assert lower
    assert strongest
    assert lower.confidence < strongest.confidence
    ctrl = MagicMock()
    ctrl.screenshot.return_value = screen
    ocr = _fast_ocr(MagicMock())
    with patch.object(ocr, 'recognize') as read:
        assert get_ship_drop(ctrl, ocr) is None
        read.assert_not_called()


def test_fast_drop_exhausts_ship_limit_without_another_sortie(panel: MagicMock) -> None:
    ctx, scheduler, plan = _daily(ship=True)
    panel.get_loot_and_ship_count.return_value = LootShipCount(ship=499)
    panel.combat.return_value.history.add(CombatEvent(EventType.GET_SHIP, result='空想'))
    assert scheduler._run_ready()
    assert not scheduler._run_ready()
    assert ctx.dropped_ship_count == 500
    assert plan.completed == 1
    panel.start_battle.assert_called_once()
