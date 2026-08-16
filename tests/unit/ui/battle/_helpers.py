"""战斗准备页和换船用例共用的数据工厂。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from autowsgr.combat.fleet import FleetSlotRule, ShipSelector, fleet_slot_from_api
from autowsgr.context import GameContext
from autowsgr.server.schemas import FleetRuleRequest
from autowsgr.ui.battle.fleet_change._detect import FleetSnapshot


if TYPE_CHECKING:
    from collections.abc import Sequence

    from autowsgr.emulator import AndroidController
    from autowsgr.vision.ocr import OCREngine


def _make_ctx(
    ctrl: AndroidController,
    ocr: OCREngine | None = None,
    ship_ocr: OCREngine | None = None,
) -> GameContext:
    """构造 GameContext，用于 BattlePreparationPage 初始化。"""
    return GameContext(
        ctrl=ctrl,
        config=MagicMock(),
        ocr=ocr,
        ship_ocr=ship_ocr,
    )


def _rule(raw: dict[str, object]) -> FleetSlotRule:
    """把 API 规则转换成 UI 实际接收的 canonical model。"""
    dto = FleetRuleRequest.model_validate(raw)
    return fleet_slot_from_api(dto.model_dump(exclude_none=True))


def _candidate_rule(
    *names: str,
    min_level: int | None = None,
) -> FleetSlotRule:
    """构造保持原顺序的宽泛备选规则。"""
    return FleetSlotRule(
        candidates=tuple(
            ShipSelector(
                name=name,
                min_level=min_level,
                relaxed_constraints=True,
            )
            for name in names
        ),
    )


def _snapshot(
    names: Sequence[str | None],
    occupied: list[bool] | None = None,
) -> FleetSnapshot:
    """构造不会与测试输入共享列表的舰队快照。"""
    return FleetSnapshot(
        names=list(names),
        occupied=list(occupied) if occupied is not None else [name is not None for name in names],
    )
