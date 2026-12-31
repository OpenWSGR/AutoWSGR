"""战果类页面验证式关闭 (_click_result_until_closed) 的无设备单元测试。

背景 (实机 2026-08-15 日志, 两轮迭代):
  1. 结算页连点可能被模拟器吞掉, 引擎在页面未退出时即返回 → NavError。
  2. 修复一版用"原页面签名消失"当成功判据, 但点击 RESULT 后游戏先进入
     **经验结算子页** (无对应 CombatPhase 状态): 复检在该页误判成功提前
     返回, 引擎等待 PROCEED/GET_SHIP 等状态 7.5s 全落空 → 恢复失败 →
     强制重启游戏。
现行判据是**到达验证**: 在 ``[phase] + 后继状态`` 集合上识别,
命中后继才算成功。遇到持续未知的中间页时，决战战果交回决战流程，其他情况继续点击。
经验结算子页后正式注册为 ``CombatPhase.EXP_SETTLEMENT``, 不再是盲点。
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import numpy as np
import pytest

from autowsgr.combat import handlers as handlers_mod
from autowsgr.combat.handlers import PhaseHandlersMixin
from autowsgr.combat.plan import CombatMode
from autowsgr.combat.recognizer import CombatRecognizer, CombatStopRequestedError
from autowsgr.combat.state import CombatPhase
from autowsgr.emulator.frame import CapturedFrame
from autowsgr.types import ConditionFlag


if TYPE_CHECKING:
    from collections.abc import Sequence


class _Host(PhaseHandlersMixin):
    """最小宿主: 只提供 _click_result_until_closed 用到的属性。"""

    def __init__(
        self,
        device: MagicMock,
        recognizer: MagicMock,
        end_phase: CombatPhase | None,
        collect_result_info: bool = True,
    ) -> None:
        self._ctx = MagicMock()
        self._ctx.ctrl = device
        self.stop = MagicMock()
        self.stop.is_set.return_value = False
        self.stop.wait.return_value = False
        self._ctx.stop_event = self.stop
        recognizer.capture_frame.side_effect = CombatRecognizer(self._ctx).capture_frame
        recognizer.last_match = None
        self._device = device
        self._recognizer = recognizer
        plan = MagicMock()
        plan.end_phase = end_phase
        plan.collect_result_info = collect_result_info
        self._plan = plan
        # _handle_result 用到的其余属性
        self._ship_stats: list = [None] * 6
        self.history_mock = MagicMock()
        self._history = self.history_mock
        self._node = 'A'


def _make_host(
    phase_results: Sequence[CombatPhase | None],
    end_phase: CombatPhase | None = None,
    collect_result_info: bool = True,
) -> tuple[_Host, MagicMock, MagicMock]:
    """构造宿主; *phase_results* 为每次点击后复检的返回序列 (None=中间页)。"""
    device = MagicMock()
    device.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    recognizer = MagicMock()
    recognizer.identify_current.side_effect = phase_results
    return _Host(device, recognizer, end_phase, collect_result_info), device, recognizer


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr('autowsgr.combat.handlers.time.sleep', lambda *_: None)


class TestClickResultUntilClosed:
    def test_drop_retries_without_another_event(self, monkeypatch: pytest.MonkeyPatch):
        host, device, _ = _make_host(
            [CombatPhase.GET_SHIP, CombatPhase.GET_SHIP, CombatPhase.PROCEED]
        )
        host._ocr = MagicMock()
        read = MagicMock(return_value='空想')
        monkeypatch.setattr(handlers_mod, 'get_ship_drop', read)
        assert host._handle_get_ship() is ConditionFlag.FIGHT_CONTINUE
        assert device.click.call_count == 3
        read.assert_called_once()
        host.history_mock.add.assert_called_once()
        assert host.history_mock.add.call_args.args[0].result == '空想'

    def test_reaches_successor(self):
        """点击一次即识别到后继 (PROCEED) → 成功, 只点一次。"""
        host, device, recognizer = _make_host([CombatPhase.PROCEED])
        host._click_result_until_closed(CombatPhase.RESULT)
        assert device.click.call_count == 1
        recognizer.identify_current.assert_called_once()

    def test_intermediate_page_keeps_clicking(self):
        """整个复检窗口识别不到任何状态 (过渡帧) → 窗口耗尽后继续点击直到后继。

        这是问题2的核心回归: 旧判据 (签名消失即成功) 在这里会提前返回。
        窗口内只等待不点击 (防穿透); 4 次 None 耗尽 polls 后才第二次点击。
        """
        host, device, _ = _make_host([None, None, None, None, CombatPhase.GET_SHIP])
        host._plan.mode = CombatMode.NORMAL
        host._click_result_until_closed(CombatPhase.RESULT)
        assert device.click.call_count == 2

    def test_retries_while_signature_remains(self):
        """前两次点击被吞 (签名仍在) → 第三次到后继, 共点 3 次。"""
        host, device, _ = _make_host([CombatPhase.RESULT, CombatPhase.RESULT, CombatPhase.PROCEED])
        host._click_result_until_closed(CombatPhase.RESULT)
        assert device.click.call_count == 3

    def test_pass_through_page_keeps_clicking(self):
        """命中 pass_through 过渡页 (快速穿行的经验页) → 继续点击直到真正后继。"""
        host, device, _ = _make_host([CombatPhase.EXP_SETTLEMENT, CombatPhase.GET_SHIP])
        host._click_result_until_closed(
            CombatPhase.RESULT, pass_through=(CombatPhase.EXP_SETTLEMENT,)
        )
        assert device.click.call_count == 2

    def test_gives_up_after_attempts(self):
        """持续停在原页面 → 达到 attempts 上限后停止, 不抛异常 (交上层处理)。"""
        host, device, _ = _make_host([CombatPhase.RESULT] * 10)
        host._click_result_until_closed(CombatPhase.RESULT, attempts=4)
        assert device.click.call_count == 4

    def test_clicks_result_coordinate(self):
        """点击坐标走 Coords.CLICK_RESULT (与 combat/actions.click_result 一致)。"""
        from autowsgr.combat.actions import Coords

        host, device, _ = _make_host([CombatPhase.PROCEED])
        host._click_result_until_closed(CombatPhase.GET_SHIP)
        assert device.click.call_args == call(*Coords.CLICK_RESULT)


class TestResultSuccessors:
    def test_event_result_includes_end_phase(self):
        """活动战斗 (慢速): RESULT 后继含终态页 + 经验页 (逐页推进)。"""
        host, _, _ = _make_host([], end_phase=CombatPhase.EVENT_MAP_PAGE)
        assert set(host._result_successors(CombatPhase.RESULT)) == {
            CombatPhase.PROCEED,
            CombatPhase.FLAGSHIP_SEVERE_DAMAGE,
            CombatPhase.EVENT_MAP_PAGE,
            CombatPhase.GET_SHIP,
            CombatPhase.EXP_SETTLEMENT,
            CombatPhase.GARRISON,
        }

    def test_fast_result_excludes_exp(self):
        """快速穿行: 经验页是 pass_through 过渡页, 不在 RESULT 到达集合。"""
        host, _, _ = _make_host([], end_phase=CombatPhase.MAP_PAGE, collect_result_info=False)
        assert set(host._result_successors(CombatPhase.RESULT)) == {
            CombatPhase.PROCEED,
            CombatPhase.FLAGSHIP_SEVERE_DAMAGE,
            CombatPhase.MAP_PAGE,
            CombatPhase.GET_SHIP,
            CombatPhase.GARRISON,
        }

    def test_campaign_result_no_end_phase(self):
        """战役 (end_phase=None): RESULT 后继不含终态页, 与转移图一致。"""
        host, _, _ = _make_host([], end_phase=None)
        assert set(host._result_successors(CombatPhase.RESULT)) == {
            CombatPhase.PROCEED,
            CombatPhase.FLAGSHIP_SEVERE_DAMAGE,
            CombatPhase.GET_SHIP,
            CombatPhase.EXP_SETTLEMENT,
            CombatPhase.GARRISON,
        }

    def test_exp_settlement_excludes_self(self):
        """EXP_SETTLEMENT 后继不含自身, 仍含 GET_SHIP (掉落在经验页之后)。"""
        host, _, _ = _make_host([], end_phase=CombatPhase.MAP_PAGE)
        successors = host._result_successors(CombatPhase.EXP_SETTLEMENT)
        assert CombatPhase.EXP_SETTLEMENT not in successors
        assert CombatPhase.GET_SHIP in successors
        assert CombatPhase.MAP_PAGE in successors

    def test_get_ship_excludes_self_and_exp(self):
        """GET_SHIP 后继不含 GET_SHIP 自身与 EXP_SETTLEMENT (经验页只跟在 RESULT 后)。"""
        host, _, _ = _make_host([], end_phase=CombatPhase.MAP_PAGE)
        successors = host._result_successors(CombatPhase.GET_SHIP)
        assert CombatPhase.GET_SHIP not in successors
        assert CombatPhase.EXP_SETTLEMENT not in successors
        assert CombatPhase.MAP_PAGE in successors

    def test_map_result_includes_garrison(self):
        """落点集合含驻防 (非必现, 供复检识别弹出后交主循环)。

        驻防仅存在于 MAP 转移图, SINGLE 无法进入该状态; 落点集合无需按
        模式区分, 统一含 GARRISON。
        """
        host, _, _ = _make_host([], end_phase=CombatPhase.MAP_PAGE, collect_result_info=True)
        assert CombatPhase.GARRISON in host._result_successors(CombatPhase.RESULT)


class TestHandleGarrison:
    """_handle_garrison — 点击取消即强制回港。"""

    def test_returns_fight_end(self):
        """取消驻防 = 回港: 返回 FIGHT_END, 引擎立即结束战斗 (与 PROCEED 回港同语义)。"""
        host, _device, _ = _make_host([], end_phase=CombatPhase.MAP_PAGE)
        flag = host._handle_garrison()
        assert flag == ConditionFlag.FIGHT_END

    def test_clicks_garrison_cancel_coordinate(self):
        """点击驻防取消坐标 Coords.GARRISON_CANCEL (与 actions.click_garrison_cancel 一致)。"""
        from autowsgr.combat.actions import Coords

        host, device, _ = _make_host([], end_phase=CombatPhase.MAP_PAGE)
        host._handle_garrison()
        device.click.assert_called_once_with(*Coords.GARRISON_CANCEL)

    def test_records_auto_return_event(self):
        """记录 AUTO_RETURN 事件 (action='驻防回港')。"""
        host, _, _ = _make_host([], end_phase=CombatPhase.MAP_PAGE)
        host._handle_garrison()
        host.history_mock.add.assert_called_once()
        event = host.history_mock.add.call_args.args[0]
        assert event.event_type.name == 'AUTO_RETURN'
        assert event.action == '驻防回港'
        assert event.node == 'A'


class TestHandleResultModes:
    """_handle_result 快速穿行 / 慢速采集双模式。"""

    @pytest.fixture(autouse=True)
    def _stub_detectors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(handlers_mod, 'detect_ship_stats', lambda *_a: _a[1])
        monkeypatch.setattr(handlers_mod, 'detect_result_grade', lambda *_a, **_k: 'S')
        monkeypatch.setattr(handlers_mod, 'detect_mvp', lambda *_a, **_k: '鲃鱼')

    def test_fast_passes_through_exp(self):
        """快速: 不采集评级/MVP, 不记录战果事件, 经验页穿行 (pass_through)。"""
        host, device, _ = _make_host(
            [CombatPhase.EXP_SETTLEMENT, CombatPhase.PROCEED],
            collect_result_info=False,
        )
        host._handle_result()
        # 经验页命中后继续点击, 直到 PROCEED 才停 → 2 次点击
        assert device.click.call_count == 2
        host.history_mock.add.assert_not_called()

    def test_decisive_result_hands_off_after_unknown_polls(self) -> None:
        host, device, recognizer = _make_host(
            [None, CombatPhase.RESULT, CombatPhase.EXP_SETTLEMENT, None, None, None, None],
            end_phase=CombatPhase.RESULT,
            collect_result_info=False,
        )
        host._plan.mode = CombatMode.DECISIVE
        host._tracking_phase = MagicMock()

        assert host._make_decision(CombatPhase.RESULT) == ConditionFlag.FIGHT_END
        assert device.click.call_count == 3
        assert recognizer.identify_current.call_count == 7

    def test_slow_collects_grade_mvp_and_records(self):
        """慢速: 采集评级/MVP 记入战斗历史, 经验页是到达点 (只点一次)。"""
        host, device, _ = _make_host([CombatPhase.EXP_SETTLEMENT], collect_result_info=True)
        host._handle_result()
        assert device.click.call_count == 1
        host.history_mock.add.assert_called_once()
        event = host.history_mock.add.call_args.args[0]
        assert event.event_type.name == 'RESULT'
        assert event.result == 'S'
        assert event.extra == {'mvp': '鲃鱼'}


def _frame(sequence: int, stream: int = 1) -> CapturedFrame:
    return CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), sequence, sequence / 30, stream)


@pytest.mark.parametrize(
    'phase', [CombatPhase.RESULT, CombatPhase.EXP_SETTLEMENT, CombatPhase.GET_SHIP]
)
@pytest.mark.parametrize('recover', [False, True])
def test_old_frame_never_causes_another_click(phase: CombatPhase, recover: bool) -> None:
    host, device, recognizer = _make_host([CombatPhase.PROCEED])
    recognizer.last_match = _frame(100)
    device.capture_frame.side_effect = [_frame(100)] * 4 + [_frame(101 if recover else 100)]
    host._click_result_until_closed(phase)
    device.click.assert_called_once()
    assert recognizer.identify_current.call_count == int(recover)
    assert host.stop.wait.call_count == 4


def test_same_pixels_new_frame_can_confirm_a_swallowed_click() -> None:
    host, device, recognizer = _make_host([CombatPhase.RESULT, CombatPhase.PROCEED])
    recognizer.last_match = _frame(100)
    device.capture_frame.side_effect = [_frame(i) for i in (100, 101, 101, 102)]
    host._click_result_until_closed(CombatPhase.RESULT)
    assert device.click.call_count == 2
    assert recognizer.identify_current.call_count == 2
    assert host.stop.wait.call_args_list == [call(0.3), call(0.3)]


@pytest.mark.parametrize('retry', [False, True])
def test_recheck_before_click_avoids_clicking_successor(retry: bool) -> None:
    phases = [CombatPhase.RESULT, CombatPhase.GET_SHIP] if retry else [CombatPhase.GET_SHIP]
    host, device, recognizer = _make_host(phases)
    recognizer.last_match = _frame(99 if not retry else 100)
    device.capture_frame.side_effect = [_frame(i) for i in (100, 101, 102)]
    host._click_result_until_closed(CombatPhase.RESULT)
    assert device.click.call_count == int(retry)


@pytest.mark.parametrize('all_new', [False, True])
def test_only_a_full_window_of_new_unknown_frames_can_retry(all_new: bool) -> None:
    host, device, recognizer = _make_host([None] * 4 + [CombatPhase.GET_SHIP])
    recognizer.last_match = _frame(1)
    device.capture_frame.side_effect = [_frame(i) for i in (1, 2, 3, 4 if all_new else 3, 5, 5, 6)]
    host._click_result_until_closed(CombatPhase.RESULT)
    assert device.click.call_count == (2 if all_new else 1)
    assert recognizer.identify_current.call_count == (5 if all_new else 3)


def test_stream_switch_cancels_retry() -> None:
    host, device, recognizer = _make_host([])
    recognizer.last_match = _frame(10)
    device.capture_frame.side_effect = [_frame(10), _frame(11, stream=2)]
    host._click_result_until_closed(CombatPhase.RESULT)
    device.click.assert_called_once()
    recognizer.identify_current.assert_not_called()


def test_stop_after_capture_has_priority_over_late_frame() -> None:
    host, device, recognizer = _make_host([])
    recognizer.last_match = _frame(10)

    def capture() -> CapturedFrame:
        if device.click.called:
            host.stop.is_set.return_value = True
            return _frame(11)
        return _frame(10)

    device.capture_frame.side_effect = capture
    with pytest.raises(CombatStopRequestedError):
        host._click_result_until_closed(CombatPhase.RESULT)
    device.click.assert_called_once()
    recognizer.identify_current.assert_not_called()


def test_battle_requires_confirmed_successor_despite_terminal_result() -> None:
    host, device, recognizer = _make_host(
        [CombatPhase.RESULT, CombatPhase.MAP_PAGE], CombatPhase.RESULT
    )
    host._plan.mode = CombatMode.BATTLE
    recognizer.last_match = _frame(1)
    device.capture_frame.side_effect = [_frame(i) for i in (1, 2, 2, 3)]
    host._click_result_until_closed(CombatPhase.RESULT)
    assert CombatPhase.MAP_PAGE in recognizer.identify_current.call_args.args[1]
    assert device.click.call_count == 2
