"""战斗状态处理器 — 各状态节点的决策逻辑。


每个 ``_handle_*`` 方法对应一个 :class:`~autowsgr.combat.state.CombatPhase`，
执行该阶段所需的决策和操作，并返回 :class:`~autowsgr.types.ConditionFlag`
指示引擎是否继续循环。
"""

from __future__ import annotations

import time
from enum import Enum, auto
from typing import TYPE_CHECKING

from autowsgr.combat.actions import (
    check_blood,
    click_enter_fight,
    click_fight_condition,
    click_formation,
    click_garrison_cancel,
    click_image,
    click_night_battle,
    click_proceed,
    click_result,
    click_retreat,
    click_skip_missile_animation,
    detect_result_grade,
    detect_ship_stats,
    get_enemy_formation,
    get_enemy_info,
    get_ship_drop,
    image_exist,
)
from autowsgr.combat.history import CombatEvent, CombatHistory, EventType, FightResult
from autowsgr.combat.plan import MODE_CATEGORIES, CombatMode, CombatPlan, NodeDecision
from autowsgr.combat.recognition import detect_mvp
from autowsgr.combat.recognizer import CombatStopRequestedError
from autowsgr.combat.rules import RuleResult
from autowsgr.combat.state import CombatPhase, ModeCategory
from autowsgr.image_resources import TemplateKey
from autowsgr.infra import ActionFailedError
from autowsgr.infra.logger import get_logger
from autowsgr.types import ConditionFlag, Formation, ShipDamageState
from autowsgr.ui.utils import wait_leave_page
from autowsgr.vision import ImageChecker


if TYPE_CHECKING:
    from autowsgr.combat.node_fusion.enemy import EnemyObservation
    from autowsgr.combat.node_fusion.integration import TrackingSession
    from autowsgr.combat.recognizer import CombatRecognizer
    from autowsgr.context import GameContext
    from autowsgr.emulator import AndroidController
    from autowsgr.emulator.frame import CapturedFrame
    from autowsgr.vision import OCREngine


_log = get_logger('combat')


# ── 状态 → 处理器方法名映射  ────────────────────────────────────────────────

_PHASE_HANDLERS: dict[CombatPhase, str] = {
    CombatPhase.FIGHT_CONDITION: '_handle_fight_condition',
    CombatPhase.SPOT_ENEMY_SUCCESS: '_handle_spot_enemy',
    CombatPhase.FORMATION: '_handle_formation',
    CombatPhase.MISSILE_ANIMATION: '_handle_missile_animation',
    CombatPhase.FIGHT_PERIOD: '_handle_fight_period',
    CombatPhase.NIGHT_PROMPT: '_handle_night_prompt',
    CombatPhase.RESULT: '_handle_result',
    CombatPhase.EXP_SETTLEMENT: '_handle_exp_settlement',
    CombatPhase.GET_SHIP: '_handle_get_ship',
    CombatPhase.GARRISON: '_handle_garrison',
    CombatPhase.PROCEED: '_handle_proceed',
    CombatPhase.FLAGSHIP_SEVERE_DAMAGE: '_handle_flagship_severe_damage',
    CombatPhase.DOCK_FULL: '_handle_dock_full',
}


class _ResultProgress(Enum):
    ARRIVED = auto()
    RETRY = auto()
    UNCONFIRMED = auto()


class PhaseHandlersMixin:
    """战斗状态处理器 Mixin。

    为 ``CombatEngine`` 提供 ``_make_decision`` 及所有 ``_handle_*`` 方法。

    约定: 本 Mixin 假设宿主类具有以下属性::

        _device: AndroidController
        _plan: CombatPlan
        _ocr: OCREngine | None
        _node: str
        _last_action: str
        _ship_stats: list[ShipDamageState]
        _history: CombatHistory
        _node_count: int
        _formation_by_rule: Formation | None
        _recognizer: CombatRecognizer
        _tracking: TrackingSession | None
    """

    # 类型提示 (供 IDE/mypy 在 Mixin 上下文使用)
    _ctx: GameContext
    _device: AndroidController
    _plan: CombatPlan
    _ocr: OCREngine | None
    _node: str
    _last_action: str
    _ship_stats: list[ShipDamageState]
    _history: CombatHistory
    _recognizer: CombatRecognizer
    _node_count: int
    _formation_by_rule: Formation | None
    _tracking: TrackingSession | None

    if TYPE_CHECKING:
        _tracking: TrackingSession | None

        def _tracking_phase(
            self,
            phase: CombatPhase,
            *,
            frame: CapturedFrame | None = None,
            enemies: EnemyObservation | None = None,
        ) -> None: ...
        def _tracking_action(
            self,
            action: str,
            *,
            clicked: bool | None = None,
            page_left: bool | None = None,
            timestamp: float | None = None,
        ) -> None: ...
        def _tracking_enemy_observation(self, mode: str) -> EnemyObservation | None: ...

    def _make_decision(self, phase: CombatPhase) -> ConditionFlag:
        """根据当前状态做出决策并执行操作。

        每个状态通过 ``_PHASE_HANDLERS`` 映射到对应的处理器方法；
        处理器执行完毕后，若当前状态是终止阶段则返回 ``FIGHT_END``。

        参数
        ----------
        phase:
            当前识别到的战斗状态。

        返回
        -------
        ConditionFlag
        """
        # 索敌页先同屏采集敌情；所有阶段在实际操作前使用融合结果确认节点。
        if phase is not CombatPhase.SPOT_ENEMY_SUCCESS:
            self._tracking_phase(phase)

        # ── 派发处理器 ──
        handler_name = _PHASE_HANDLERS.get(phase)
        if handler_name is not None:
            result = getattr(self, handler_name)()
        else:
            result = ConditionFlag.FIGHT_CONTINUE

        # ── 终止态检查 ──
        if phase == self._plan.end_phase:
            self._history.add(
                CombatEvent(
                    event_type=EventType.AUTO_RETURN,
                    node=self._node,
                    action='正常',
                )
            )
            return ConditionFlag.FIGHT_END

        return result

    # ── 各状态处理器 ─────────────────────────────────────────────────────────

    def _node_rejection_reason(self) -> str | None:
        """地图起点是未确认位置，不能因计划包含 0 或允许全部节点就放行。"""
        if MODE_CATEGORIES.get(self._plan.mode) is ModeCategory.MAP and self._node == '0':
            return '地图节点尚未识别'
        if not self._plan.is_selected_node(self._node):
            return '不在预设点'
        return None

    def _handle_fight_condition(self) -> ConditionFlag:
        """处理战况选择。
        TODO: 需测试
        """
        condition = self._plan.fight_condition
        action_at = time.monotonic()
        click_fight_condition(self._device, condition)
        self._tracking_action('condition', clicked=True, timestamp=action_at)
        self._last_action = str(condition.value)

        self._history.add(
            CombatEvent(
                event_type=EventType.FIGHT_CONDITION,
                node=self._node,
                action=str(condition.value),
            )
        )
        return ConditionFlag.FIGHT_CONTINUE

    def _collect_spot_evidence(self) -> tuple[dict[str, int], str, EnemyObservation | None]:
        """地图战同屏采集融合证据；单点战沿用通用识别接口。"""
        mode = 'exercise' if self._plan.mode == CombatMode.EXERCISE else 'fight'
        evidence = self._tracking_enemy_observation(mode)
        if evidence is None:
            if self._plan.mode == CombatMode.DECISIVE and self._tracking is not None:
                # 决战会话本帧只采集一次；普通和活动战仍保留下方识别兜底。
                return {}, '', None
            return (
                get_enemy_info(self._device, mode=mode),
                get_enemy_formation(self._device, self._ocr),
                None,
            )
        formation = {
            1: '单纵阵',
            2: '复纵阵',
            3: '轮型阵',
            4: '梯形阵',
            5: '单横阵',
        }.get(evidence.formation, evidence.formation_text)
        return evidence.counts, formation, evidence

    def _click_detour_with_timestamp(self, retry_on_missing: bool = False) -> tuple[bool, float]:
        """记录真正点击前的时刻，不把模板查找及点击后等待计入航时。

        ``retry_on_missing`` 为真时（地图资料认为可迂回），首次未命中按钮后
        按 0.5 秒间隔重新识别迂回按钮，最多重试 3 次；仍失败则由调用方
        记录异常并 SL。重试中的点击必须经过传入的设备代理，保证成功那刻
        的时间戳仍由 time_click 记录。
        """
        if self._tracking is None or self._tracking.tracker is None:
            return self._attempt_detour_click(retry_on_missing, self._device), time.monotonic()
        return self._tracking.time_click(
            self._device,
            lambda device: self._attempt_detour_click(retry_on_missing, device),
        )

    def _attempt_detour_click(self, retry_on_missing: bool, device: AndroidController) -> bool:
        """识别并点击迂回按钮；地图判定可迂回时对漏检做有限次重试。"""
        clicked = click_image(device, TemplateKey.BYPASS, 2.5)
        if clicked or not retry_on_missing:
            return clicked
        for _ in range(3):
            time.sleep(0.5)
            detail = ImageChecker.find_any(
                device.screenshot(), TemplateKey.BYPASS.templates, confidence=0.8
            )
            if detail is not None:
                device.click(*detail.center)
                return True
        return False

    def _save_detour_failure_screen(self) -> None:
        """迂回按钮持续漏检时保存现场截图，供按日志还原问题。"""
        from autowsgr.infra.logger import save_image

        log_dir = self._ctx.config.log.dir
        if not log_dir:
            return
        try:
            save_image(
                self._device.screenshot(),
                f'detour-button-missing-{self._node}',
                log_dir / 'images',
            )
        except Exception as exc:
            _log.warning('[Combat] 保存迂回异常现场失败: {}', exc)

    def _detour_capability(self, evidence: EnemyObservation | None) -> tuple[bool, str]:
        """能否迂回：节点地图属性优先，资料缺失时才回退按钮识别。

        返回 ``(能否迂回, 判定来源)``，来源为 ``'node'`` 或 ``'image'``。
        只有旧 YAML 坐标的活动图没有迂回属性，此时保持原有截图判定，
        不把未知属性当成不可迂回。
        """
        if self._tracking is not None:
            attribute = self._tracking.detour_available(self._node)
            if attribute is not None:
                self._log_node_detour(attribute, evidence)
                return attribute, 'node'
        detected = (
            evidence.detour
            if evidence is not None
            else image_exist(self._device, TemplateKey.BYPASS, 0.8)
        )
        return bool(detected), 'image'

    def _log_node_detour(self, available: bool, evidence: EnemyObservation | None) -> None:
        """节点资料是唯一判据；与画面冲突时留痕供地图维护反馈。"""
        _log.debug('[Combat] 节点 {} 地图迂回属性: {}', self._node, available)
        if evidence is None:
            return
        if not available and evidence.detour:
            _log.warning(
                '[Combat] 节点 {} 地图标记为不可迂回, 但画面存在迂回按钮; '
                '已按节点资料处理, 请反馈该地图',
                self._node,
            )
        elif available and not evidence.detour:
            _log.warning(
                '[Combat] 节点 {} 地图标记为可迂回, 但画面未检测到迂回按钮; '
                '已按节点资料处理, 请反馈该地图',
                self._node,
            )

    def _handle_spot_enemy(self) -> ConditionFlag:  # noqa: PLR0912, PLR0915
        """处理索敌成功 — 核心决策节点。

        决策顺序:
        1. 采集敌方编成和阵型
        2. 检查节点是否在白名单中
        3. 解析迂回能力 (节点地图属性优先, 缺失时回退按钮识别)
        4. 检查阵型规则 (formation_rules)
        5. 检查敌舰规则 (enemy_rules)
        6. 根据结果执行: 撤退 / 迂回 / 设置阵型 / 进入战斗
        """
        # ── 信息采集 ──
        enemies, enemy_formation, evidence = self._collect_spot_evidence()
        _log.info('[Combat] 敌方编成: {} 阵型: {}', enemies, enemy_formation)

        decision = self._get_current_decision()

        # 先确认位置，再检查白名单；起点 0 不能充当实际战斗节点。
        rejection_reason = self._node_rejection_reason()
        if rejection_reason is not None:
            _log.info('[Combat] 节点 {}: {}，索敌后撤退', self._node, rejection_reason)
            action_at = time.monotonic()
            click_retreat(self._device)
            self._tracking_action('retreat', clicked=True, timestamp=action_at)
            self._last_action = 'retreat'
            self._history.add(
                CombatEvent(
                    event_type=EventType.SPOT_ENEMY,
                    node=self._node,
                    action='撤退',
                    extra={'reason': rejection_reason},
                )
            )
            return ConditionFlag.FIGHT_END

        # 能否迂回由已确认节点的地图属性决定，不再依赖按钮模板是否命中。
        can_detour, detour_source = self._detour_capability(evidence)
        want_detour = can_detour and decision.detour

        # 阵型规则优先
        rule_action = None
        if decision.formation_rules and enemy_formation:
            rule_action = decision.formation_rules.evaluate_formation(enemy_formation)

        # 敌舰规则
        if (
            rule_action is None or rule_action.result == RuleResult.NO_ACTION
        ) and decision.enemy_rules:
            rule_action = decision.enemy_rules.evaluate(enemies)

        # 应用规则结果
        if rule_action is not None:
            if rule_action.result == RuleResult.RETREAT:
                action_at = time.monotonic()
                click_retreat(self._device)
                self._tracking_action('retreat', clicked=True, timestamp=action_at)
                self._last_action = 'retreat'
                self._history.add(
                    CombatEvent(
                        event_type=EventType.SPOT_ENEMY,
                        node=self._node,
                        action='撤退',
                        enemies=enemies.copy(),
                    )
                )
                return ConditionFlag.FIGHT_END

            if rule_action.result == RuleResult.DETOUR:
                if not can_detour:
                    _log.error(
                        '[Combat] 规则指定迂回, 但节点 {} 判定为不可迂回 (来源={})',
                        self._node,
                        detour_source,
                    )
                    raise ValueError(
                        f'节点 {self._node} 不可迂回 (来源={detour_source}), 但在规则中指定了迂回'
                    )
                want_detour = True

            if rule_action.result == RuleResult.FORMATION and rule_action.formation:
                self._formation_by_rule = rule_action.formation

        # 执行迂回
        if want_detour:
            clicked, action_at = self._click_detour_with_timestamp(detour_source == 'node')
            page_left = None
            try:
                if clicked:
                    _log.info('[Combat] 执行迂回')
                    spot_templates = TemplateKey.SPOT_ENEMY.templates
                    left_frame = wait_leave_page(
                        self._device,
                        checker=lambda screen: (
                            ImageChecker.find_any(screen, spot_templates, confidence=0.8)
                            is not None
                        ),
                        timeout=10.0,
                        source='spot_enemy_success',
                        target='map_routing',
                    )
                    page_left = left_frame is not None
                else:
                    _log.warning(
                        '[Combat] 节点 {} 迂回按钮持续未命中 (来源={}), 执行 SL',
                        self._node,
                        detour_source,
                    )
                    if detour_source == 'node':
                        self._save_detour_failure_screen()
                    return ConditionFlag.SL
            finally:
                self._tracking_action(
                    'detour', clicked=clicked, page_left=page_left, timestamp=action_at
                )
            self._last_action = 'detour'
            self._history.add(
                CombatEvent(
                    event_type=EventType.SPOT_ENEMY,
                    node=self._node,
                    action='迂回',
                    enemies=enemies.copy(),
                )
            )
            return ConditionFlag.FIGHT_CONTINUE

        # 远程导弹支援
        if decision.long_missile_support:
            clicked = click_image(self._device, TemplateKey.MISSILE_SUPPORT, 2.5)
            if clicked:
                _log.info('[Combat] 开启远程导弹支援')
            else:
                _log.warning('[Combat] 未找到远程支援按钮')

        # 进入战斗
        action_at = time.monotonic()
        click_enter_fight(self._device)
        self._tracking_action('fight', clicked=True, timestamp=action_at)
        self._last_action = 'fight'
        self._history.add(
            CombatEvent(
                event_type=EventType.SPOT_ENEMY,
                node=self._node,
                action='战斗',
                enemies=enemies.copy(),
            )
        )
        return ConditionFlag.FIGHT_CONTINUE

    def _handle_formation(self) -> ConditionFlag:
        """处理阵型选择。"""
        decision = self._get_current_decision()
        detour_advanced = (
            self._last_action == 'detour'
            and self._tracking is not None
            and self._tracking.phase_is_new_encounter
        )
        is_from_spot_enemy = self._last_action in ('fight', 'detour') and not detour_advanced

        # 阵型页已无法撤退，位置未确认或节点未启用时沿用 SL 退出。
        rejection_reason = self._node_rejection_reason()
        if rejection_reason is not None:
            _log.info('[Combat] 节点 {}: {}，阵型页执行 SL', self._node, rejection_reason)
            self._history.add(
                CombatEvent(
                    event_type=EventType.FORMATION,
                    node=self._node,
                    action='SL',
                    extra={'reason': rejection_reason},
                )
            )
            return ConditionFlag.SL

        # 迂回失败 SL
        if is_from_spot_enemy and self._last_action == 'detour' and decision.SL_when_detour_fails:
            self._history.add(
                CombatEvent(
                    event_type=EventType.DETOUR,
                    node=self._node,
                    result='失败',
                )
            )
            self._history.add(
                CombatEvent(
                    event_type=EventType.FORMATION,
                    node=self._node,
                    action='SL',
                )
            )
            return ConditionFlag.SL

        # 确定阵型
        formation = decision.formation

        if is_from_spot_enemy and self._formation_by_rule is not None:
            formation = self._formation_by_rule
            self._formation_by_rule = None
            _log.debug('[Combat] 使用规则阵型: {}', formation.name)
        elif not is_from_spot_enemy:
            # 索敌失败
            if decision.SL_when_spot_enemy_fails:
                self._history.add(
                    CombatEvent(
                        event_type=EventType.FORMATION,
                        node=self._node,
                        action='SL',
                        extra={'reason': '索敌失败'},
                    )
                )
                return ConditionFlag.SL
            if decision.formation_when_spot_enemy_fails is not None:
                formation = decision.formation_when_spot_enemy_fails

        # 选择阵型
        _log.info('[Combat] 阵型选择: {}', formation.name)
        action_at = time.monotonic()
        click_formation(self._device, formation)
        self._tracking_action('formation', clicked=True, timestamp=action_at)

        self._last_action = str(formation.value)
        self._history.add(
            CombatEvent(
                event_type=EventType.FORMATION,
                node=self._node,
                action=f'阵型{formation.value} ({formation.name})',
            )
        )
        return ConditionFlag.FIGHT_CONTINUE

    def _handle_missile_animation(self) -> ConditionFlag:
        """跳过导弹支援动画。"""
        _log.info('[Combat] 跳过导弹支援动画')
        click_skip_missile_animation(self._device)
        self._last_action = 'skip_animation'
        return ConditionFlag.FIGHT_CONTINUE

    def _handle_fight_period(self) -> ConditionFlag:
        """处理战斗进行中。"""
        decision = self._get_current_decision()
        if decision.SL_when_enter_fight:
            self._history.add(
                CombatEvent(
                    event_type=EventType.ENTER_FIGHT,
                    node=self._node,
                    action='SL',
                )
            )
            return ConditionFlag.SL
        return ConditionFlag.FIGHT_CONTINUE

    def _handle_night_prompt(self) -> ConditionFlag:
        """处理夜战选择。"""
        decision = self._get_current_decision()
        pursue = decision.night

        _log.info('[Combat] 夜战选择: {}', '追击' if pursue else '撤退')
        action_at = time.monotonic()
        click_night_battle(self._device, pursue=pursue)
        self._tracking_action('night', clicked=True, timestamp=action_at)
        self._last_action = 'yes' if pursue else 'no'

        self._history.add(
            CombatEvent(
                event_type=EventType.NIGHT_BATTLE,
                node=self._node,
                action='追击' if pursue else '撤退',
            )
        )
        return ConditionFlag.FIGHT_CONTINUE

    def _handle_result(self) -> ConditionFlag:
        """处理战果结算 -- 更新血量, 按 ``collect_result_info`` 决定采集与通过速度。

        快速穿行 (默认): 血量检测 (单次截图, 全局舰队状态同步需要) 后点击
        穿行, 经验结算页 (:attr:`CombatPhase.EXP_SETTLEMENT`) 作为过渡页直接
        点过, 不入状态机。

        慢速 (:attr:`CombatPlan.collect_result_info`): RESULT 页停留采集
        评级/MVP/血量并记录 :class:`FightResult` (供条件战斗按评级判定等),
        经验页入状态机逐页推进。
        """
        # ── 血量采集 (快慢模式都做: 单次截图, sync_after_combat 全局依赖) ──
        self._ship_stats = detect_ship_stats(self._device, self._ship_stats)

        if self._plan.collect_result_info:
            # ── 慢速: 完整采集 (评级/MVP) ──
            grade = detect_result_grade(self._device)
            screen = self._device.screenshot()
            mvp = detect_mvp(screen)

            fight_result = FightResult(
                node=self._node,
                mvp=mvp,
                grade=grade,
                ship_stats=self._ship_stats[:],
            )
            self._history.add(
                CombatEvent(
                    event_type=EventType.RESULT,
                    node=self._node,
                    result=grade,
                    ship_stats=self._ship_stats[:],
                    extra={'mvp': mvp},
                )
            )
            _log.info('[Combat] 战果: {} 节点: {}', fight_result, self._node)
            self._click_result_until_closed(CombatPhase.RESULT)
        else:
            # ── 快速: 经验页是过渡页, 点击直接穿行 ──
            self._click_result_until_closed(
                CombatPhase.RESULT,
                pass_through=(CombatPhase.EXP_SETTLEMENT,),
            )
        return ConditionFlag.FIGHT_CONTINUE

    def _check_result_stop(self) -> None:
        if self._ctx.stop_event.is_set():
            raise CombatStopRequestedError('结算时收到停止请求')

    def _click_result_until_closed(
        self,
        phase: CombatPhase,
        *,
        attempts: int = 6,
        interval: float = 0.3,
        polls: int = 4,
        pass_through: tuple[CombatPhase, ...] = (),
    ) -> None:
        """逐次点击并复核合法后继，旧帧不证明点击被吞，也不算未知页面。

        快速模式穿行经验页，慢速模式交回引擎。只有完整窗口里的新帧均
        无法分类时，才沿用原有的未知页重试策略。决战交回外层识别地图。
        """
        clickable = (phase, *pass_through)
        candidates = [*clickable, *self._result_successors(phase)]
        previous = self._recognizer.last_match
        deadline = time.monotonic() + attempts * interval * polls

        for _ in range(attempts):
            self._check_result_stop()
            # 评级、舰名读取以及上次识别都可能耗时，点击前重新取最近帧。
            frame = self._recognizer.capture_frame()
            self._check_result_stop()
            if previous is not None and previous.stream_id != frame.stream_id:
                break
            if frame.sequence is not None and frame.is_newer_than(previous, allow_static=False):
                current = self._recognizer.identify_current(frame.image, candidates)
                self._check_result_stop()
                if current is not None and current not in clickable:
                    return
            if time.monotonic() >= deadline:
                break
            click_result(self._device)
            progress, previous = self._check_result_progress(
                frame, candidates, clickable, polls, interval, deadline
            )
            if progress == _ResultProgress.ARRIVED:
                return
            if progress == _ResultProgress.UNCONFIRMED:
                break

        self._check_result_stop()
        if self._plan.mode == CombatMode.BATTLE:
            # 战役的 RESULT 本身就是终态，不能让 _make_decision 把停帧当作成功。
            raise ActionFailedError('战役结算', '未确认已离开结算页')
        _log.warning('[Combat] {} 未确认推进，停止点击并交回后续识别', phase.name)

    def _check_result_progress(
        self,
        previous: CapturedFrame,
        candidates: list[CombatPhase],
        clickable: tuple[CombatPhase, ...],
        polls: int,
        interval: float,
        deadline: float,
    ) -> tuple[_ResultProgress, CapturedFrame]:
        unknown = 0
        for _ in range(polls):
            # 动画保护和等新帧使用同一段预算，每个采样点只读最新帧。
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if self._ctx.stop_event.wait(min(interval, remaining)):
                raise CombatStopRequestedError('结算时收到停止请求')
            frame = self._recognizer.capture_frame()
            self._check_result_stop()
            if frame.stream_id != previous.stream_id:
                break
            if frame.sequence is not None and not frame.is_newer_than(previous, allow_static=False):
                continue
            previous = frame
            current = self._recognizer.identify_current(frame.image, candidates)
            self._check_result_stop()
            if current is None:
                unknown += 1
                continue
            if current in clickable:
                return _ResultProgress.RETRY, frame
            _log.debug('[Combat] {} 已推进到 {}', clickable[0].name, current.name)
            return _ResultProgress.ARRIVED, frame

        if unknown == polls and not (
            self._plan.mode == CombatMode.DECISIVE and clickable[0] == CombatPhase.RESULT
        ):
            return _ResultProgress.RETRY, previous
        return _ResultProgress.UNCONFIRMED, previous

    def _result_successors(self, phase: CombatPhase) -> list[CombatPhase]:
        """返回战果类页面点击后的**合法落点集合** (到达验证候选)。

        比 state.py 转移图宽: 转移图按真实流转建模, 此集合额外包含穿透
        场景 — 快速点击下连点两击可能跳过中间页 (如 RESULT 点击穿透到
        GET_SHIP), 复检把它们都认出来即可提前停止点击, 交引擎主循环按
        当前页继续。

        慢速 (collect_result_info=True): RESULT 之后含经验结算页 (作为
        到达点逐页推进); 快速: 经验页是 pass_through 过渡页, 不在到达集。

        RESULT 之后: PROCEED / 终态页 / GET_SHIP / 旗舰大破 (+经验页, 慢速);
        驻防 (MAP 模式, 非必现) / EXP_SETTLEMENT 之后: 同上但去掉
        EXP_SETTLEMENT 自身; GET_SHIP 之后: 同上但去掉 GET_SHIP 自身。
        """
        successors = [
            CombatPhase.PROCEED,
            CombatPhase.FLAGSHIP_SEVERE_DAMAGE,
            CombatPhase.GARRISON,  # 驻防: 仅 MAP 转移图含此状态
        ]
        end_phase = self._plan.end_phase
        if self._plan.mode == CombatMode.BATTLE:
            # 战役的状态机止于 RESULT，实际画面会返回地图的战役面板。
            successors.append(CombatPhase.MAP_PAGE)
        elif end_phase is not None and end_phase != phase:
            successors.append(end_phase)
        if phase == CombatPhase.RESULT:
            successors.append(CombatPhase.GET_SHIP)
            if self._plan.collect_result_info:
                successors.append(CombatPhase.EXP_SETTLEMENT)
        elif phase == CombatPhase.EXP_SETTLEMENT:
            successors.append(CombatPhase.GET_SHIP)
        return successors

    def _handle_exp_settlement(self) -> ConditionFlag:
        """处理经验结算子页 — 点击继续推进到掉落/前进/终态页。"""
        self._click_result_until_closed(CombatPhase.EXP_SETTLEMENT)
        return ConditionFlag.FIGHT_CONTINUE

    def _handle_get_ship(self) -> ConditionFlag:
        """处理获取舰船。"""
        ship_name = get_ship_drop(self._device, self._ocr) if self._ocr is not None else None
        if ship_name:
            _log.info('[Combat] 获得舰船: {}', ship_name)

        self._history.add(
            CombatEvent(
                event_type=EventType.GET_SHIP,
                node=self._node,
                result=ship_name or '',
            )
        )
        self._click_result_until_closed(CombatPhase.GET_SHIP)
        return ConditionFlag.FIGHT_CONTINUE

    def _handle_garrison(self) -> ConditionFlag:
        """处理驻防提示 — 点击取消即强制回港，结束战斗。"""
        _log.info('[Combat] 检测到驻防，点击取消 (回港)')
        click_garrison_cancel(self._device)
        self._last_action = 'garrison_cancel'

        self._history.add(
            CombatEvent(
                event_type=EventType.AUTO_RETURN,
                node=self._node,
                action='驻防回港',
            )
        )
        return ConditionFlag.FIGHT_END

    def _handle_proceed(self) -> ConditionFlag:
        """处理继续前进 / 回港决策。

        决策依据:
        1. 当前节点的 ``proceed`` 配置
        2. 血量是否满足 ``proceed_stop`` 条件
        """
        self._node_count += 1
        decision = self._get_current_decision()

        rejection_reason = self._node_rejection_reason()
        should_proceed = (
            rejection_reason is None
            and decision.proceed
            and check_blood(self._ship_stats, decision.proceed_stop)
        )
        if rejection_reason is not None:
            _log.info('[Combat] 节点 {}: {}，战后回港', self._node, rejection_reason)

        _log.info('[Combat] 继续前进决策: {}', '前进' if should_proceed else '回港')
        action_at = time.monotonic()
        click_proceed(self._device, go_forward=should_proceed)
        self._tracking_action(
            'proceed' if should_proceed else 'end', clicked=True, timestamp=action_at
        )
        self._last_action = 'yes' if should_proceed else 'no'

        self._history.add(
            CombatEvent(
                event_type=EventType.PROCEED,
                node=self._node,
                action='前进' if should_proceed else '回港',
                ship_stats=self._ship_stats[:],
            )
        )

        if should_proceed:
            return ConditionFlag.FIGHT_CONTINUE
        return ConditionFlag.FIGHT_END

    def _handle_flagship_severe_damage(self) -> ConditionFlag:
        """处理旗舰大破。"""
        _log.info('[Combat] 旗舰大破, 强制回港')
        click_image(self._device, TemplateKey.FLAGSHIP_DAMAGE, 2.0)
        time.sleep(0.25)

        self._history.add(
            CombatEvent(
                event_type=EventType.FLAGSHIP_DAMAGE,
                node=self._node,
                action='回港',
            )
        )
        return ConditionFlag.FIGHT_END

    def _handle_dock_full(self) -> ConditionFlag:
        """处理船坞已满弹窗 — 返回 DOCK_FULL 标志交由上层处理。"""
        _log.warning('[Combat] 检测到船坞已满，战斗无法开始')
        self._history.add(
            CombatEvent(
                event_type=EventType.AUTO_RETURN,
                node=self._node,
                action='船坞已满',
            )
        )
        return ConditionFlag.DOCK_FULL

    # ── Mixin 所需的方法签名 (由宿主类提供) ──

    def _get_current_decision(self) -> NodeDecision:
        """获取当前节点的决策 (由 CombatEngine 实现)。"""
        raise NotImplementedError
