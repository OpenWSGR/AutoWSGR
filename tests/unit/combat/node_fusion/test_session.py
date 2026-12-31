"""融合接管决策、帧来源、异常隔离和阶段归属的集成回归。"""

from __future__ import annotations

import gzip
import json
from dataclasses import replace
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock

import numpy as np
import pytest

from autowsgr.combat import actions as actions_module
from autowsgr.combat import handlers as handlers_module
from autowsgr.combat.engine import CombatEngine
from autowsgr.combat.node_fusion import FusionObservation, NodeEstimate
from autowsgr.combat.node_fusion import integration as integration_module
from autowsgr.combat.node_fusion.enemy import EnemyObservation
from autowsgr.combat.node_fusion.integration import TrackingSession
from autowsgr.combat.node_fusion.map import TrackingMap
from autowsgr.combat.node_fusion.replay import replay
from autowsgr.combat.plan import CombatMode, CombatPlan, NodeDecision
from autowsgr.combat.recognizer import CombatRecognizer
from autowsgr.combat.rules import RuleEngine
from autowsgr.combat.state import CombatPhase
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.types import ConditionFlag, Formation


if TYPE_CHECKING:
    from pathlib import Path

    from autowsgr.combat.node_fusion.model import FusionTracker
    from autowsgr.context import GameContext
    from autowsgr.emulator import AndroidController


def estimate(
    node: str = 'Z',
    *,
    stage: str = 'SPOT',
    ambiguous: bool = False,
    transition: str = 'same_encounter',
) -> NodeEstimate:
    return NodeEstimate(
        event_id=0,
        node_weights={node: 1.0},
        target_weights={},
        state_weights=({'location': node, 'stage': stage, 'variant': 0, 'weight': 1.0},),
        best_route=('0', node),
        history=({'event_id': 0, 'transition': transition},),
        revisions=(),
        contributions={},
        ambiguous=ambiguous,
        diagnostics={
            name: {'weights': {node: 1.0}}
            for name in ('distance', 'ray', 'history_prior', 'geometry', 'enemy', 'fusion')
        },
    )


class RecordingFusion:
    dynamics = 'map'
    initial = None

    def __init__(self, map_data: TrackingMap | None = None) -> None:
        self.map_data = map_data
        self.observations = []
        self.result = estimate()

    def observe(self, observation: FusionObservation) -> NodeEstimate:
        self.observations.append(observation)
        event_id = len(self.observations) - 1
        history = ({'event_id': event_id, 'transition': self.result.history[0]['transition']},)
        return replace(self.result, event_id=event_id, history=history)


@pytest.fixture
def frame() -> CapturedFrame:
    return CapturedFrame(np.zeros((540, 960, 3), dtype=np.uint8), 73, 12.5)


@pytest.fixture
def evidence() -> EnemyObservation:
    return EnemyObservation(
        raw_slots=('DD',) * 6,
        ships=('驱逐',) * 6,
        formation=2,
        formation_text='复纵阵',
        formation_confidence=0.95,
        detour=None,
        detour_score=None,
    )


@pytest.fixture
def calibration_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TrackingSession:
    metadata = TrackingMap.from_dict(
        {
            '0': {
                'position': [0.1, 0.2],
                'next': ['A'],
                'type': 'NULL',
                'detour': False,
                'enemy_formations': [],
            },
            'A': {
                'position': [0.5, 0.2],
                'next': [],
                'type': 'FIGHT',
                'detour': False,
                'enemy_formations': [{'formation': 2, 'ships': ['驱逐'] * 6}],
            },
        }
    )
    monkeypatch.setattr(TrackingMap, 'load', lambda *_: metadata)
    session = TrackingSession.start(CombatPlan(chapter=2, map_id=1), tmp_path)
    assert session is not None
    assert session.tracker is not None
    return session


@pytest.fixture(params=[CombatMode.NORMAL, CombatMode.EVENT])
def map_decision_session(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    calibration_session: TrackingSession,
    tmp_path: Path,
) -> TrackingSession:
    if request.param == CombatMode.NORMAL:
        return calibration_session
    assert calibration_session.tracker is not None
    metadata = calibration_session.tracker.map_data
    monkeypatch.setattr(TrackingMap, 'load_event', lambda *_: metadata)
    session = TrackingSession.start(
        CombatPlan(mode=CombatMode.EVENT, event_name='baseline', chapter='E', map_id=1), tmp_path
    )
    assert session is not None
    return session


def detour_map(detour: bool | None, node: str = 'Z') -> TrackingMap:
    """最小地图：入口 0 与单个战斗节点；``detour=None`` 模拟旧 YAML 缺该属性。"""
    raw: dict[str, dict[str, object]] = {
        '0': {'position': [0.1, 0.2], 'next': [node], 'type': 'NULL'},
        node: {'position': [0.5, 0.2], 'next': [], 'type': 'FIGHT'},
    }
    if detour is not None:
        raw[node]['detour'] = detour
    return TrackingMap.from_dict(raw)


def make_engine(
    frame: CapturedFrame,
    tmp_path: Path,
    *,
    single: bool = False,
    detour: bool = False,
    map_detour: bool | None = True,
    record_replay: bool = False,
) -> CombatEngine:
    context = cast(
        'GameContext',
        SimpleNamespace(
            ctrl=MagicMock(),
            ocr=MagicMock(),
            config=SimpleNamespace(
                log=SimpleNamespace(dir=tmp_path, node_fusion_replay=record_replay)
            ),
        ),
    )
    engine = CombatEngine(context)
    engine._plan = CombatPlan(
        mode=CombatMode.BATTLE if single else CombatMode.NORMAL,
        chapter=2,
        map_id=1,
        selected_nodes=['Z'],
        default_node=NodeDecision(formation=Formation.double_column),
        nodes={'Z': NodeDecision(formation=Formation.wedge, detour=detour)},
    )
    engine._node = 'A'
    engine._recognizer = cast(
        'CombatRecognizer', SimpleNamespace(last_match=frame, last_frame=frame)
    )
    if not single:
        session = TrackingSession()
        session.tracker = cast('FusionTracker', RecordingFusion(detour_map(map_detour)))
        if record_replay:
            session.log_path = tmp_path / 'tracking.jsonl'
        detector = MagicMock(detection_status='no_cluster')
        detector.detect.return_value = None
        session.detector = detector
        engine._tracking = session
    return engine


def _session(engine: CombatEngine) -> TrackingSession:
    assert engine._tracking is not None
    return engine._tracking


def _tracker(engine: CombatEngine) -> FusionTracker:
    tracker = _session(engine).tracker
    assert tracker is not None
    return tracker


def _recording(engine: CombatEngine) -> RecordingFusion:
    tracker = _tracker(engine)
    assert isinstance(tracker, RecordingFusion)
    return tracker


def _gunzip_lines(path: Path | None) -> list[str]:
    assert path is not None
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        return stream.read().splitlines()


def test_fused_node_controls_selection_and_formation_from_same_frame(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    engine = make_engine(frame, tmp_path, record_replay=True)
    observe, enter, formation = MagicMock(return_value=evidence), MagicMock(), MagicMock()
    monkeypatch.setattr(integration_module, 'observe_enemy', observe)
    monkeypatch.setattr(handlers_module, 'click_enter_fight', enter)
    monkeypatch.setattr(handlers_module, 'click_formation', formation)
    monkeypatch.setattr(handlers_module, 'get_enemy_info', MagicMock(side_effect=AssertionError))
    monkeypatch.setattr(
        handlers_module, 'get_enemy_formation', MagicMock(side_effect=AssertionError)
    )
    engine._phase = CombatPhase.SPOT_ENEMY_SUCCESS
    assert engine._make_decision(engine._phase) == ConditionFlag.FIGHT_CONTINUE
    observe.assert_called_once_with(frame.image, engine._ocr, mode='fight')
    first = _tracker(engine).observations[0]
    assert (first.kind, first.phase, first.frame_id, first.timestamp) == (
        'phase',
        'SPOT_ENEMY_SUCCESS',
        73,
        12.5,
    )
    assert first.enemies is evidence
    assert first.decision_node == 'A'
    assert engine.current_node == 'Z'
    enter.assert_called_once()
    engine._phase = CombatPhase.FORMATION
    assert engine._make_decision(engine._phase) == ConditionFlag.FIGHT_CONTINUE
    formation.assert_called_once_with(engine._device, Formation.wedge)
    records = [json.loads(line) for line in _gunzip_lines(_session(engine).log_path)]
    assert records[0]['estimate']['node_weights'] == {'Z': 1.0}
    assert set(records[0]['estimate']['diagnostics']) == {
        'distance',
        'ray',
        'history_prior',
        'geometry',
        'enemy',
        'fusion',
    }
    assert records[0]['observation']['decision_node'] == 'A'
    assert records[1]['observation']['decision_node'] == 'Z'
    assert 'image' not in records[0]['observation']


def test_single_battle_does_not_start_map_tracking(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path, single=True)
    engine._plan.selected_nodes = ['A']
    enemies, formation = MagicMock(return_value={'DD': 6}), MagicMock(return_value='复纵阵')
    monkeypatch.setattr(handlers_module, 'get_enemy_info', enemies)
    monkeypatch.setattr(handlers_module, 'get_enemy_formation', formation)
    monkeypatch.setattr(handlers_module, 'image_exist', lambda *_: False)
    monkeypatch.setattr(handlers_module, 'click_enter_fight', MagicMock())
    engine._start_tracking()
    assert engine._tracking is None
    engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS)
    enemies.assert_called_once()
    formation.assert_called_once()
    assert not list(tmp_path.iterdir())


def test_missing_spot_uses_formation_without_invented_enemy(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    engine._last_action = 'yes'
    clicked = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_formation', clicked)
    engine._make_decision(CombatPhase.FORMATION)
    first = _tracker(engine).observations[0]
    assert first.phase == 'FORMATION'
    assert first.enemies is None
    assert engine.current_node == 'Z'
    clicked.assert_called_once_with(engine._device, Formation.wedge)


@pytest.mark.parametrize('clicked', [False, True])
def test_detour_records_actual_dispatch_time(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
    clicked: bool,
) -> None:
    engine = make_engine(frame, tmp_path, detour=True)
    monkeypatch.setattr(
        integration_module, 'observe_enemy', lambda *_a, **_k: replace(evidence, detour=True)
    )
    monkeypatch.setattr(integration_module.time, 'monotonic', lambda: 17.0)

    def click(device: AndroidController, *_args: object) -> bool:
        if clicked:
            device.click(0.5, 0.5)
        return clicked

    monkeypatch.setattr(handlers_module, 'click_image', click)
    leave = MagicMock(return_value=frame.image)
    monkeypatch.setattr(handlers_module, 'wait_leave_page', leave)
    engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS)
    action = _tracker(engine).observations[-1]
    assert (action.action, action.clicked, action.page_left) == (
        'detour',
        clicked,
        True if clicked else None,
    )
    assert action.timestamp == 17.0
    assert leave.call_count == int(clicked)
    assert _session(engine).current_node == ('0' if clicked else 'Z')


def test_started_session_exposes_loaded_map_detour(
    calibration_session: TrackingSession,
) -> None:
    """真实 start 流程建立的会话能查询已加载地图的迂回属性。"""
    assert calibration_session.detour_available('A') is False
    assert calibration_session.detour_available('0') is None


def test_detour_available_reads_node_attribute_and_keeps_unknown_none() -> None:
    """会话只报告地图资料；未加载、未确认或缺少字段一律返回 None。"""
    session = TrackingSession()
    assert session.detour_available('Z') is None
    tracker = RecordingFusion(detour_map(True))
    session.tracker = cast('FusionTracker', tracker)
    assert session.detour_available('Z') is True
    assert session.detour_available('0') is None
    assert session.detour_available('missing') is None
    session._decision_estimate = estimate('Z')
    assert session.detour_available() is True
    tracker.map_data = detour_map(None)
    assert session.detour_available('Z') is None


def test_node_detour_ignores_missing_button_detection(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    """节点属性可迂回时，按钮模板未检出不再阻止迂回。"""
    engine = make_engine(frame, tmp_path, detour=True, map_detour=True)
    monkeypatch.setattr(integration_module, 'observe_enemy', lambda *_a, **_k: evidence)
    monkeypatch.setattr(
        handlers_module, 'image_exist', MagicMock(side_effect=AssertionError('应使用节点属性'))
    )
    click = MagicMock(return_value=True)
    monkeypatch.setattr(handlers_module, 'click_image', click)
    monkeypatch.setattr(handlers_module, 'wait_leave_page', MagicMock(return_value=frame.image))
    assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) is ConditionFlag.FIGHT_CONTINUE
    click.assert_called_once()
    assert _recording(engine).observations[-1].action == 'detour'
    assert engine.history.events[-1].action == '迂回'


def test_node_detour_true_warns_when_button_not_detected(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    """地图标记可迂回但画面未检测到按钮时，保留反向冲突的反馈告警。"""
    engine = make_engine(frame, tmp_path, detour=True, map_detour=True)
    monkeypatch.setattr(integration_module, 'observe_enemy', lambda *_a, **_k: evidence)
    warning = MagicMock()
    monkeypatch.setattr(handlers_module._log, 'warning', warning)
    click = MagicMock(return_value=True)
    monkeypatch.setattr(handlers_module, 'click_image', click)
    monkeypatch.setattr(handlers_module, 'wait_leave_page', MagicMock(return_value=frame.image))
    engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS)
    click.assert_called_once()
    assert any(
        '可迂回' in call.args[0] and '未检测到' in call.args[0] and call.args[1:] == ('Z',)
        for call in warning.call_args_list
    )


def test_node_detour_false_overrides_detected_button_and_warns(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    """地图标记不可迂回时不点击，并保留画面与资料不一致的反馈信息。"""
    engine = make_engine(frame, tmp_path, detour=True, map_detour=False)
    monkeypatch.setattr(
        integration_module, 'observe_enemy', lambda *_a, **_k: replace(evidence, detour=True)
    )
    click = MagicMock()
    enter = MagicMock()
    warning = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_image', click)
    monkeypatch.setattr(handlers_module, 'click_enter_fight', enter)
    monkeypatch.setattr(handlers_module._log, 'warning', warning)
    engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS)
    click.assert_not_called()
    enter.assert_called_once()
    assert any(
        '不可迂回' in call.args[0] and '反馈' in call.args[0] and call.args[1:] == ('Z',)
        for call in warning.call_args_list
    )
    assert engine._last_action == 'fight'
    assert _recording(engine).observations[-1].action == 'fight'


def test_matching_node_detour_does_not_warn(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    """节点资料与画面一致时不输出冲突告警。"""
    engine = make_engine(frame, tmp_path, detour=True, map_detour=True)
    monkeypatch.setattr(
        integration_module, 'observe_enemy', lambda *_a, **_k: replace(evidence, detour=True)
    )
    warning = MagicMock()
    monkeypatch.setattr(handlers_module._log, 'warning', warning)
    click = MagicMock(return_value=True)
    monkeypatch.setattr(handlers_module, 'click_image', click)
    monkeypatch.setattr(handlers_module, 'wait_leave_page', MagicMock(return_value=frame.image))
    assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) is ConditionFlag.FIGHT_CONTINUE
    click.assert_called_once()
    warning.assert_not_called()


@pytest.mark.parametrize(
    ('observed_detour', 'expected_action'),
    [(True, 'detour'), (None, 'fight')],
)
def test_missing_node_detour_uses_same_frame_evidence(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
    observed_detour: bool | None,
    expected_action: str,
) -> None:
    """旧图缺少属性且有敌情时，沿用原有同帧按钮识别结果。"""
    engine = make_engine(frame, tmp_path, detour=True, map_detour=None)
    monkeypatch.setattr(
        integration_module,
        'observe_enemy',
        lambda *_a, **_k: replace(evidence, detour=observed_detour),
    )
    monkeypatch.setattr(
        handlers_module,
        'image_exist',
        MagicMock(side_effect=AssertionError('有敌情时不应重新截图识别')),
    )
    click = MagicMock(return_value=True)
    enter = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_image', click)
    monkeypatch.setattr(handlers_module, 'click_enter_fight', enter)
    monkeypatch.setattr(handlers_module, 'wait_leave_page', MagicMock(return_value=frame.image))
    assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) is ConditionFlag.FIGHT_CONTINUE
    if expected_action == 'detour':
        click.assert_called_once()
        enter.assert_not_called()
    else:
        click.assert_not_called()
        enter.assert_called_once()
    assert _recording(engine).observations[-1].action == expected_action


@pytest.mark.parametrize(
    ('button_visible', 'expected_action'),
    [(True, 'detour'), (False, 'fight')],
)
def test_missing_node_detour_without_evidence_falls_back_to_screenshot(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    tmp_path: Path,
    button_visible: bool,
    expected_action: str,
) -> None:
    """旧图缺少属性且未采到敌情时，按截图按钮决定是否迂回。"""
    engine = make_engine(frame, tmp_path, detour=True, map_detour=None)
    monkeypatch.setattr(integration_module, 'observe_enemy', lambda *_a, **_k: None)
    monkeypatch.setattr(handlers_module, 'get_enemy_info', MagicMock(return_value={'DD': 6}))
    monkeypatch.setattr(handlers_module, 'get_enemy_formation', MagicMock(return_value='复纵阵'))
    image_exist = MagicMock(return_value=button_visible)
    monkeypatch.setattr(handlers_module, 'image_exist', image_exist)
    click = MagicMock(return_value=True)
    enter = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_image', click)
    monkeypatch.setattr(handlers_module, 'click_enter_fight', enter)
    monkeypatch.setattr(handlers_module, 'wait_leave_page', MagicMock(return_value=frame.image))
    assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) is ConditionFlag.FIGHT_CONTINUE
    image_exist.assert_called_once()
    if expected_action == 'detour':
        click.assert_called_once()
        enter.assert_not_called()
    else:
        click.assert_not_called()
        enter.assert_called_once()
    assert _recording(engine).observations[-1].action == expected_action


@pytest.mark.parametrize(
    ('map_detour', 'expected_source'),
    [(False, 'node'), (None, 'image')],
)
def test_rule_detour_conflict_reports_node_and_source(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
    map_detour: bool | None,
    expected_source: str,
) -> None:
    """规则指定迂回但判定不可迂回时，异常信息包含节点和判定来源。"""
    engine = make_engine(frame, tmp_path, detour=False, map_detour=map_detour)
    engine._plan.nodes['Z'].enemy_rules = RuleEngine.from_legacy_rules([['DD >= 1', 'detour']])
    monkeypatch.setattr(integration_module, 'observe_enemy', lambda *_a, **_k: evidence)
    with pytest.raises(ValueError, match=rf'节点 Z 不可迂回 \(来源={expected_source}\)'):
        engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS)


def test_rule_detour_clicks_when_node_allows_detour(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    """节点判定可迂回时，规则指定迂回仍能覆盖节点默认不迂回。"""
    engine = make_engine(frame, tmp_path, detour=False, map_detour=True)
    engine._plan.nodes['Z'].enemy_rules = RuleEngine.from_legacy_rules([['DD >= 1', 'detour']])
    monkeypatch.setattr(integration_module, 'observe_enemy', lambda *_a, **_k: evidence)
    click = MagicMock(return_value=True)
    enter = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_image', click)
    monkeypatch.setattr(handlers_module, 'click_enter_fight', enter)
    monkeypatch.setattr(handlers_module, 'wait_leave_page', MagicMock(return_value=frame.image))
    assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) is ConditionFlag.FIGHT_CONTINUE
    click.assert_called_once()
    enter.assert_not_called()
    assert engine._last_action == 'detour'
    assert _recording(engine).observations[-1].action == 'detour'


def test_detour_click_failure_slips_without_history(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    """节点判定可迂回但按钮未点击成功时执行 SL，不写成功历史。"""
    engine = make_engine(frame, tmp_path, detour=True, map_detour=True)
    previous_action = engine._last_action
    monkeypatch.setattr(integration_module, 'observe_enemy', lambda *_a, **_k: evidence)
    monkeypatch.setattr(handlers_module, 'click_image', MagicMock(return_value=False))
    assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) is ConditionFlag.SL
    assert engine._last_action == previous_action
    assert not engine.history.events
    observations = _recording(engine).observations
    assert observations[-1].action == 'detour'
    assert observations[-1].clicked is False


def test_click_time_proxy_keeps_shared_click_interface(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame
) -> None:
    events, device = [], MagicMock()
    device.screenshot.return_value = frame.image
    device.click.side_effect = lambda *_args: events.append('click')

    def monotonic() -> float:
        events.append('timestamp')
        return 17.0

    monkeypatch.setattr(integration_module.time, 'monotonic', monotonic)
    monkeypatch.setattr(
        actions_module.ImageChecker,
        'find_any',
        lambda *_a, **_k: SimpleNamespace(center=(0.5, 0.5)),
    )
    clicked, timestamp = TrackingSession.time_click(
        device,
        lambda proxy: actions_module.click_image(proxy, handlers_module.TemplateKey.BYPASS, 2.5),
    )
    assert clicked
    assert timestamp == 17.0
    assert events == ['timestamp', 'click']
    device.click.assert_called_once_with(0.5, 0.5)


def test_motion_never_reuses_missing_position_or_applies_target(
    frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    _recording(engine).result = replace(
        estimate('0->Z', stage='NAVIGATING'),
        target_weights={'Z': 1.0},
    )
    poll = engine._movement_poll(CombatPhase.PROCEED)
    assert poll is not None
    poll.observe(frame, None)
    poll.observe(frame, frame)
    assert len(_tracker(engine).observations) == 1
    observation = _tracker(engine).observations[0]
    assert observation.position is None
    assert (observation.timestamp, observation.frame_id, observation.detector_status) == (
        frame.captured_at,
        frame.sequence,
        'no_cluster',
    )
    assert engine.current_node == 'A'
    assert _session(engine).current_node == '0'


def test_recognizer_preserves_matched_frame(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame
) -> None:
    context = cast(
        'GameContext',
        SimpleNamespace(ctrl=MagicMock(), stop_event=SimpleNamespace(is_set=lambda: False)),
    )
    ctrl = cast('MagicMock', context.ctrl)
    ctrl.capture_frame.return_value = frame
    recognizer = CombatRecognizer(context)
    monkeypatch.setattr(recognizer, '_match_phase', lambda *_: True)
    observed = []
    result = recognizer.wait_for_phase([CombatPhase.FORMATION], poll_action=observed.append)
    assert result is CombatPhase.FORMATION
    assert recognizer.last_match is frame
    assert recognizer.last_frame is frame
    assert observed[0] is frame.image
    ctrl.screenshot.assert_not_called()


def test_real_model_and_compact_multichannel_log(
    frame: CapturedFrame, evidence: EnemyObservation, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path, record_replay=True)
    engine._start_tracking()
    assert _session(engine).tracker is not None
    assert engine.current_node == '0'
    engine._tracking_phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame=frame, enemies=evidence)
    assert engine.current_node == 'A'
    records = [json.loads(line) for line in _gunzip_lines(_session(engine).log_path)]
    assert records[0]['mode'] == 'fusion'
    assert 'history' not in records[-1]['estimate']
    assert 'state_weights' in records[-1]['estimate']
    assert 'diagnostics' in records[-1]['estimate']
    engine._tracking_action('fight', clicked=True, timestamp=13.0)
    records = [json.loads(line) for line in _gunzip_lines(_session(engine).log_path)]
    assert 'state_weights' not in records[-1]['estimate']
    assert records[-1]['estimate']['state_count'] > 0


def test_default_session_keeps_debug_without_replay_serialization(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    opened = MagicMock(side_effect=AssertionError('默认不创建回放目录'))
    snapshot = MagicMock(side_effect=AssertionError('默认不复制地图'))
    monkeypatch.setattr(TrackingSession, '_open_log', opened)
    monkeypatch.setattr(TrackingMap, 'to_dict', snapshot)
    session = TrackingSession.start(CombatPlan(chapter=2, map_id=1), tmp_path)
    assert session is not None
    assert session.tracker is not None
    assert session.log_path is None

    # 日常推断及 DEBUG 继续运行，但不产生回放所需的观测和估计副本。
    serializer = MagicMock(side_effect=AssertionError('不应序列化回放观测'))
    estimate_copy = MagicMock(side_effect=AssertionError('不应序列化回放估计'))
    debug = MagicMock()
    monkeypatch.setattr(integration_module, 'asdict', serializer)
    monkeypatch.setattr(NodeEstimate, 'as_dict', estimate_copy)
    monkeypatch.setattr(integration_module._log, 'debug', debug)
    session.phase(CombatPhase.FORMATION, frame, '0')
    assert session.tracker is not None
    assert session.estimate is not None
    opened.assert_not_called()
    snapshot.assert_not_called()
    serializer.assert_not_called()
    estimate_copy.assert_not_called()
    # 逐帧诊断不进入线上日志；到达帧只输出一行归因摘要。
    assert all('[NodeFusion] 帧=' not in c.args[0] for c in debug.call_args_list)
    attribution = [c for c in debug.call_args_list if '[NodeFusion归因]' in c.args[0]]
    assert attribution
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('record_replay', [False, True])
def test_engine_applies_replay_setting(
    frame: CapturedFrame, tmp_path: Path, record_replay: bool
) -> None:
    engine = make_engine(frame, tmp_path, record_replay=record_replay)
    engine._start_tracking()
    assert _session(engine).tracker is not None
    assert (_session(engine).log_path is not None) is record_replay
    assert (tmp_path / 'node-fusion').exists() is record_replay


def test_finish_stays_silent_when_recognition_matches(
    monkeypatch: pytest.MonkeyPatch,
    calibration_session: TrackingSession,
    frame: CapturedFrame,
    evidence: EnemyObservation,
) -> None:
    session = calibration_session
    warning = MagicMock()
    monkeypatch.setattr(integration_module._log, 'warning', warning)
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame, '0', evidence)
    session.action('end', CombatPhase.RESULT, 'A', timestamp=13.0)
    session.finish()
    session.finish()
    warning.assert_not_called()


def test_finish_warns_with_feedback_details_on_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    calibration_session: TrackingSession,
    frame: CapturedFrame,
    evidence: EnemyObservation,
) -> None:
    session = calibration_session
    wrong = replace(evidence, raw_slots=('BB',) * 6)
    warning = MagicMock()
    monkeypatch.setattr(integration_module._log, 'warning', warning)
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame, '0', wrong)
    session.action('end', CombatPhase.RESULT, 'A', timestamp=13.0)
    session.finish()

    warning.assert_called_once()
    text = warning.call_args.args[0].format(*warning.call_args.args[1:])
    assert '请反馈' in text
    assert '地图 2-1' in text
    assert '节点 A' in text
    assert '敌方编队第 1 个位置预期为驱逐，识别为战列（BB）' in text


def test_arrival_logs_attribution_with_channel_candidates(
    monkeypatch: pytest.MonkeyPatch,
    calibration_session: TrackingSession,
    frame: CapturedFrame,
    evidence: EnemyObservation,
) -> None:
    session = calibration_session
    debug = MagicMock()
    monkeypatch.setattr(integration_module._log, 'debug', debug)
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame, '0', evidence)
    assert session.current_node == 'A'

    calls = [call for call in debug.call_args_list if '[NodeFusion归因]' in call.args[0]]
    attribution = calls[0].args[0].format(*calls[0].args[1:])
    # 单候选图：历史与敌情均无次名，只报首名及其权重，不用特殊记号。
    assert '节点A 1.00' in attribution
    assert '历史A 1.00' in attribution
    assert '敌情A 1.00' in attribution


def test_arrival_attribution_lists_tied_enemy_candidates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    metadata = TrackingMap.from_dict(
        {
            '0': {
                'position': [0.1, 0.2],
                'next': ['A'],
                'type': 'NULL',
                'detour': False,
                'enemy_formations': [],
            },
            'A': {
                'position': [0.3, 0.2],
                'next': ['B', 'C'],
                'type': 'FIGHT',
                'detour': False,
                'enemy_formations': [{'formation': 1, 'ships': ['战列'] * 6}],
            },
            'B': {
                'position': [0.6, 0.2],
                'next': [],
                'type': 'FIGHT',
                'detour': False,
                'enemy_formations': [{'formation': 1, 'ships': ['驱逐'] * 6}],
            },
            'C': {
                'position': [0.6, 0.5],
                'next': [],
                'type': 'FIGHT',
                'detour': False,
                'enemy_formations': [{'formation': 1, 'ships': ['驱逐'] * 6}],
            },
        }
    )
    monkeypatch.setattr(TrackingMap, 'load', lambda *_: metadata)
    session = TrackingSession.start(CombatPlan(chapter=2, map_id=1), tmp_path)
    assert session is not None
    debug = MagicMock()
    monkeypatch.setattr(integration_module._log, 'debug', debug)
    blank = np.zeros((540, 960, 3), dtype=np.uint8)
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, CapturedFrame(blank, 1, 1.0), '0')
    session.publish(FusionObservation('action', 1.5, action='proceed', clicked=True))
    session.publish(FusionObservation('motion', 2.0, frame_id=2, position=(0.4, 0.2)))
    session.publish(FusionObservation('motion', 4.0, frame_id=3, position=(0.6, 0.2)))
    enemy = EnemyObservation(
        raw_slots=('DD',) * 6,
        ships=('驱逐',) * 6,
        formation=1,
        formation_text='单纵阵',
        formation_confidence=0.95,
        detour=None,
        detour_score=None,
    )
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, CapturedFrame(blank, 4, 5.0), 'A', enemy)
    assert session.current_node == 'B'

    calls = [call for call in debug.call_args_list if '[NodeFusion归因]' in call.args[0]]
    attribution = calls[-1].args[0].format(*calls[-1].args[1:])
    # B/C 签名完全相同：敌情两候选并列，权重相同；几何候选按航段展示，帧数只挂在几何通道上。
    assert '敌情B 0.49 > C 0.49' in attribution
    assert '几何' in attribution
    assert '(2帧)' in attribution
    assert '节点B 0.97' in attribution


def test_statistics_failure_warns_without_disabling_node_control(
    monkeypatch: pytest.MonkeyPatch,
    calibration_session: TrackingSession,
    frame: CapturedFrame,
    evidence: EnemyObservation,
    tmp_path: Path,
) -> None:
    engine = make_engine(frame, tmp_path)
    session = calibration_session
    tracker = session.tracker
    engine._tracking = session
    engine._plan.selected_nodes = ['A']
    engine._plan.nodes = {'A': NodeDecision(formation=Formation.wedge)}
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame, '0', evidence)
    engine._apply_tracking_node()
    assert engine.current_node == 'A'
    calculate = MagicMock(side_effect=RuntimeError('统计失败'))
    warning, info, formation = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(integration_module, 'recognition_mismatches', calculate)
    monkeypatch.setattr(integration_module._log, 'warning', warning)
    monkeypatch.setattr(integration_module._log, 'info', info)
    monkeypatch.setattr(handlers_module, 'click_formation', formation)

    session.finish()
    session.finish()
    calculate.assert_called_once_with(tracker, combat_mode=CombatMode.NORMAL)
    warning.assert_called_once()
    assert '[NodeFusion校验]' in warning.call_args.args[0]
    info.assert_not_called()
    assert session.tracker is tracker
    assert engine.current_node == 'A'
    assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.FIGHT_CONTINUE
    formation.assert_called_once_with(engine._device, Formation.wedge)
    assert session.tracker is tracker
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('invalid_metadata', [False, True])
def test_missing_metadata_leaves_unknown_without_old_fallback(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    tmp_path: Path,
    invalid_metadata: bool,
) -> None:
    engine = make_engine(frame, tmp_path, record_replay=True)
    loader = MagicMock(return_value=None)
    if invalid_metadata:
        loader.side_effect = ValueError('地图元数据无效')
    monkeypatch.setattr(TrackingMap, 'load', loader)
    engine._start_tracking()
    assert _session(engine).tracker is None
    assert engine.current_node == '0'
    records = [json.loads(line) for line in _gunzip_lines(_session(engine).log_path)]
    assert records[-1]['kind'] == 'disabled'


def test_model_failure_prevents_formation_at_previous_node(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    tracker = MagicMock()
    _session(engine).tracker = tracker
    tracker.observe.side_effect = RuntimeError('推断失败')
    clicked = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_formation', clicked)
    assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.SL
    assert _session(engine).tracker is None
    assert engine.current_node == '0'
    clicked.assert_not_called()


def test_ambiguous_result_cannot_control_formation(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    _recording(engine).result = estimate(ambiguous=True)
    clicked = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_formation', clicked)
    assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.SL
    assert engine.current_node == '0'
    clicked.assert_not_called()


def test_each_sortie_starts_with_new_history(frame: CapturedFrame, tmp_path: Path) -> None:
    engine = make_engine(frame, tmp_path)
    previous = engine._tracking
    engine._reset()
    assert engine._tracking is None
    engine._start_tracking()
    assert engine._tracking is not previous
    assert _tracker(engine).observations == []


def test_motion_requires_matching_capture_provenance(frame: CapturedFrame, tmp_path: Path) -> None:
    engine = make_engine(frame, tmp_path)
    engine._tracking_motion(frame.image.copy())
    engine._recognizer.last_frame = None
    engine._tracking_motion(frame.image)
    assert _tracker(engine).observations == []


def test_proceed_timestamp_excludes_click_wait(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    engine._node = 'Z'
    engine._plan.nodes['Z'].proceed = True
    engine._phase = CombatPhase.PROCEED
    clock = [17.0]
    monkeypatch.setattr(handlers_module.time, 'monotonic', lambda: clock[0])

    def click(_device: AndroidController, *, go_forward: bool) -> None:
        assert go_forward
        clock[0] += 3.0

    monkeypatch.setattr(handlers_module, 'click_proceed', click)
    engine._handle_proceed()
    observation = _tracker(engine).observations[-1]
    assert observation.action == 'proceed'
    assert observation.timestamp == 17.0
    assert clock[0] == 20.0


def test_log_failure_does_not_disable_only_tracker(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path, record_replay=True)
    tracker = _session(engine).tracker
    monkeypatch.setattr(engine._tracking, '_write', MagicMock(side_effect=OSError('磁盘已满')))
    clicked = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_formation', clicked)
    assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.FIGHT_CONTINUE
    assert _session(engine).tracker is tracker
    assert _session(engine).log_path is None
    assert engine.current_node == 'Z'
    clicked.assert_called_once_with(engine._device, Formation.wedge)


def test_detour_success_then_failed_spot_uses_next_node_rules(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    engine._last_action = 'detour'
    engine._formation_by_rule = Formation.single_column
    engine._plan.nodes['Z'].SL_when_detour_fails = True
    engine._plan.nodes['Z'].formation_when_spot_enemy_fails = Formation.single_horizontal
    _recording(engine).result = estimate('Z', stage='COMBAT', transition='new_encounter')
    clicked = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_formation', clicked)
    assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.FIGHT_CONTINUE
    clicked.assert_called_once_with(engine._device, Formation.single_horizontal)


def test_detour_failure_still_obeys_failure_sl(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    engine._last_action = 'detour'
    engine._plan.nodes['Z'].SL_when_detour_fails = True
    _recording(engine).result = estimate('Z', stage='COMBAT')
    clicked = MagicMock()
    monkeypatch.setattr(handlers_module, 'click_formation', clicked)
    assert engine._make_decision(CombatPhase.FORMATION) is ConditionFlag.SL
    clicked.assert_not_called()


def test_action_then_old_frame_cannot_restore_previous_confirmed_node(
    frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    engine._tracking_phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame=frame)
    assert engine.current_node == 'Z'
    engine._tracking_action('proceed', clicked=True, timestamp=13.0)
    _recording(engine).result = replace(estimate('Z'), ignored='frame predates last action')
    engine._tracking_phase(CombatPhase.FORMATION, frame=frame)
    assert engine.current_node == '0'


def test_event_map_uses_same_model_without_unverified_time_bound(tmp_path: Path) -> None:
    plan = CombatPlan(mode=CombatMode.EVENT, event_name='20260930', chapter='E', map_id=1)
    session = TrackingSession.start(plan, tmp_path)
    assert session is not None
    assert session.tracker is not None
    assert session.tracker.profile.min_travel_seconds is None


def test_enemy_reader_failure_still_uses_phase_history(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    monkeypatch.setattr(
        integration_module, 'observe_enemy', MagicMock(side_effect=ValueError('识别失败'))
    )
    assert engine._tracking_enemy_observation('fight') is None
    assert engine.current_node == 'Z'
    assert _tracker(engine).observations[-1].enemies is None


@pytest.mark.parametrize('mode', [CombatMode.NORMAL, CombatMode.EVENT])
@pytest.mark.parametrize('rule_kind', ['enemy', 'formation'])
def test_map_reader_failure_preserves_retreat_rules(
    monkeypatch: pytest.MonkeyPatch,
    frame: CapturedFrame,
    tmp_path: Path,
    mode: str,
    rule_kind: str,
) -> None:
    engine = make_engine(frame, tmp_path)
    engine._plan.mode = mode
    decision = engine._plan.nodes['Z']
    if rule_kind == 'enemy':
        decision.enemy_rules = RuleEngine.from_legacy_rules([['BB >= 2', 'retreat']])
    else:
        decision.formation_rules = RuleEngine.from_formation_rules([['单纵阵', 'retreat']])
    observe = MagicMock(side_effect=ValueError('本帧采集失败'))
    enemies = MagicMock(return_value={'BB': 3, 'ALL': 6})
    formation = MagicMock(return_value='单纵阵')
    retreat, enter = MagicMock(), MagicMock()
    monkeypatch.setattr(integration_module, 'observe_enemy', observe)
    monkeypatch.setattr(handlers_module, 'get_enemy_info', enemies)
    monkeypatch.setattr(handlers_module, 'get_enemy_formation', formation)
    monkeypatch.setattr(handlers_module, 'image_exist', lambda *_: False)
    monkeypatch.setattr(handlers_module, 'click_retreat', retreat)
    monkeypatch.setattr(handlers_module, 'click_enter_fight', enter)

    assert engine._make_decision(CombatPhase.SPOT_ENEMY_SUCCESS) == ConditionFlag.FIGHT_END
    assert engine.current_node == 'Z'
    retreat.assert_called_once_with(engine._device)
    enter.assert_not_called()
    observe.assert_called_once_with(frame.image, engine._ocr, mode='fight')
    enemies.assert_called_once_with(engine._device, mode='fight')
    formation.assert_called_once_with(engine._device, engine._ocr)
    # 兜底识别只用于本场战术，不能冒充失败的原帧证据写回模型。
    original = _tracker(engine).observations[0]
    assert original.frame_id == frame.sequence
    assert original.enemies is None


def test_decisive_reader_failure_does_not_repeat_native_recognition(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    engine = make_engine(frame, tmp_path)
    engine._plan.mode = CombatMode.DECISIVE
    observe = MagicMock(side_effect=ValueError('本帧采集失败'))
    monkeypatch.setattr(integration_module, 'observe_enemy', observe)
    monkeypatch.setattr(handlers_module, 'get_enemy_info', MagicMock(side_effect=AssertionError))
    monkeypatch.setattr(
        handlers_module, 'get_enemy_formation', MagicMock(side_effect=AssertionError)
    )

    assert engine._collect_spot_evidence() == ({}, '', None)
    observe.assert_called_once_with(frame.image, engine._ocr, mode='fight')
    assert engine.current_node == 'Z'
    assert _tracker(engine).observations[-1].enemies is None


def test_partial_map_warns_once_and_records_available_capabilities(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    metadata = TrackingMap.from_dict(
        {
            '0': {'position': [0.1, 0.2], 'next': ['A']},
            'A': {'position': [0.5, 0.2], 'next': []},
        },
        source='旧地图.yaml',
    )
    tracker = RecordingFusion()
    tracker.result = estimate('A', stage='COMBAT')
    monkeypatch.setattr(TrackingMap, 'load', lambda *_: metadata)
    monkeypatch.setattr(integration_module, 'FusionTracker', lambda *_: tracker)
    warning = MagicMock()
    monkeypatch.setattr(integration_module._log, 'warning', warning)

    session = TrackingSession.start(CombatPlan(chapter=2, map_id=1), tmp_path, record_replay=True)
    assert session is not None
    assert session.tracker is tracker
    session.phase(CombatPhase.FORMATION, frame, '0')
    session.phase(CombatPhase.FIGHT_PERIOD, replace(frame, sequence=74, captured_at=13.0), 'A')

    warning.assert_called_once()
    message = warning.call_args.args[0].format(*warning.call_args.args[1:])
    assert all(text in message for text in ('自动降级', '旧地图.yaml', '节点类型', '敌情', '迂回'))
    assert '船位距离' in message
    assert '运动射线' in message
    assert '地图路由约束' in message
    records = [json.loads(line) for line in _gunzip_lines(session.log_path)]
    start = records[0]
    assert start['capabilities']['distance']
    assert start['capabilities']['topology']
    assert not start['capabilities']['encounter_history']
    assert start['metadata_source'] == '旧地图.yaml'
    assert start['metadata_snapshot']['A']['type'] is None
    assert start['metadata_snapshot']['A']['enemy_formations'] is None
    assert start['degradation_reasons'] == list(metadata.degradation_reasons)
    assert not any(record['kind'] == 'disabled' for record in records)


def test_complete_map_does_not_emit_degradation_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    warning = MagicMock()
    monkeypatch.setattr(integration_module._log, 'warning', warning)
    session = TrackingSession.start(CombatPlan(chapter=2, map_id=1), tmp_path, record_replay=True)
    assert session is not None
    assert session.tracker is not None
    warning.assert_not_called()
    records = [json.loads(line) for line in _gunzip_lines(session.log_path)]
    assert records[0]['degradation_reasons'] == []
    assert all(records[0]['capabilities'].values())


def test_legacy_event_map_tracks_and_replays_frozen_coordinates(
    monkeypatch: pytest.MonkeyPatch, frame: CapturedFrame, tmp_path: Path
) -> None:
    plan = CombatPlan(
        mode=CombatMode.EVENT,
        event_name='20260730',
        chapter='H',
        map_id=1,
        entrance='a',
    )
    warning = MagicMock()
    monkeypatch.setattr(integration_module._log, 'warning', warning)
    session = TrackingSession.start(plan, tmp_path, record_replay=True)
    assert session is not None
    assert session.tracker is not None
    metadata = session.tracker.map_data
    assert metadata.source
    assert metadata.source.endswith('.yaml')
    assert not metadata.capabilities['encounter_history']
    assert session.tracker.profile.min_travel_seconds is None
    session.publish(
        FusionObservation('motion', 12.0, frame_id=72, position=metadata.nodes['A'].position)
    )
    session.phase(CombatPhase.FORMATION, frame, '0')
    assert session.current_node == 'A'
    warning.assert_called_once()

    # 回放必须使用当次记录的旧地图快照，不能改用后来生成的地图。
    monkeypatch.setattr(
        TrackingMap, 'load_event', MagicMock(side_effect=AssertionError('不应重新加载地图'))
    )
    plain = tmp_path / 'legacy.jsonl'
    assert session.log_path is not None
    plain.write_bytes(gzip.decompress(session.log_path.read_bytes()))
    summary = replay(plain)
    assert summary['metadata_snapshot_used']
    assert summary['metadata_source'] == metadata.source
    assert summary['capabilities'] == metadata.capabilities
    assert summary['degradation_reasons'] == metadata.degradation_reasons
    assert summary['online_comparison'] == {'compared': 2, 'matches': 2, 'mismatches': []}


def test_publish_and_action_keep_distinct_decision_projection(
    map_decision_session: TrackingSession,
    frame: CapturedFrame,
) -> None:
    session = map_decision_session
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame, '0')
    session.publish(FusionObservation('action', 13.0, action='detour', clicked=True))
    assert session.estimate is not None
    assert session.current_node == session.estimate.current_node == 'A'
    session.action('detour', CombatPhase.SPOT_ENEMY_SUCCESS, 'A', clicked=False, timestamp=14.0)
    assert session.current_node == 'A'

    session.action('detour', CombatPhase.SPOT_ENEMY_SUCCESS, 'A', clicked=True, timestamp=15.0)

    assert session.current_node == '0'
    assert session.estimate.current_node == 'A'
    session.publish(FusionObservation('phase', 16.0, phase='SPOT_ENEMY_SUCCESS', frame_id=74))
    assert session.current_node == '0'
    session.phase(CombatPhase.FORMATION, replace(frame, captured_at=17.0, sequence=75), '0')
    assert session.current_node == 'A'


def test_nonencounter_and_direct_publish_anomaly_preserve_published_node(
    map_decision_session: TrackingSession,
    frame: CapturedFrame,
) -> None:
    session = map_decision_session
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame, '0')
    session.phase(CombatPhase.MAP_PAGE, replace(frame, captured_at=13.0, sequence=74), 'A')
    assert session.current_node == 'A'
    assert session.estimate is not None
    assert session.estimate.current_node is None
    session.publish(FusionObservation('phase', 14.0, phase='FORMATION', frame_id=75))
    assert session.estimate.anomaly
    assert session.current_node == 'A'

    session.phase(CombatPhase.FORMATION, replace(frame, captured_at=15.0, sequence=76), 'A')

    assert session.estimate is not None
    assert session.tracker is not None
    assert session.estimate.ignored == 'same phase evidence segment'
    assert session.estimate.anomaly
    assert session.estimate.event_id != session.tracker.estimate.event_id
    assert session.current_node == '0'
    session.fail('synthetic device failure')
    assert session.current_node == '0'
    assert session.estimate is None


@pytest.mark.parametrize('attribute', ['estimate', 'current_node'])
def test_callers_cannot_replace_session_decision_outputs(
    calibration_session: TrackingSession, frame: CapturedFrame, attribute: str
) -> None:
    session = calibration_session
    session.phase(CombatPhase.SPOT_ENEMY_SUCCESS, frame, '0')
    estimate_before = session.estimate

    with pytest.raises(AttributeError):
        setattr(session, attribute, None if attribute == 'estimate' else 'Z')

    assert session.estimate is estimate_before
    assert session.current_node == 'A'
