"""destroy_ships_auto 范围调度单元测试 (无设备)。

验证 all / destroy_only / keep_only 三种解装范围 + remove_equipment 的派发逻辑,
以及 ``from_dialog`` 弹窗直达路线 (点弹窗「解装」直达建造页后复用
destroy_ships)。通过 monkeypatch 拦截导航 / UI 层, 不触发真实 IO。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import pytest

from autowsgr.context import GameContext
from autowsgr.ops import destroy as destroy_module
from autowsgr.ops.destroy import CLICK_DOCK_DIALOG_DESTROY
from autowsgr.types import DestroyShipWorkMode, PageName, ShipType


if TYPE_CHECKING:
    from autowsgr.emulator import AndroidController
    from autowsgr.infra import UserConfig


class _FakeConfig:
    """最小 config 替身, 仅暴露 destroy 相关字段。"""

    def __init__(
        self,
        mode: DestroyShipWorkMode,
        types: list[ShipType] | None = None,
        remove_eq: bool = True,
    ) -> None:
        self.destroy_ship_work_mode = mode
        self.destroy_ship_types = types or []
        self.remove_equipment_mode = remove_eq


class _FakeCtx(GameContext):
    def __init__(self, cfg: _FakeConfig) -> None:
        self.config = cast('UserConfig', cfg)
        self.ctrl = cast('AndroidController', None)


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """拦截 destroy_ships, 记录每次调用的参数。"""
    calls: list[dict] = []

    def _fake_destroy_ships(
        _ctx: object,
        *,
        ship_types: list[ShipType] | None = None,
        remove_equipment: bool = True,
    ) -> None:
        calls.append({'ship_types': ship_types, 'remove_equipment': remove_equipment})

    monkeypatch.setattr(destroy_module, 'destroy_ships', _fake_destroy_ships)
    return calls


def test_all_uses_quick_route_no_filter(recorded: list[dict]):
    """all (拆解全部): 不过滤, 走快速拆解路线, 解装全部。"""
    from autowsgr.ops.destroy import destroy_ships_auto

    ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.all))
    assert destroy_ships_auto(ctx) is True
    assert recorded == [{'ship_types': None, 'remove_equipment': True}]


def test_destroy_only_passes_listed_types(recorded: list[dict]):
    from autowsgr.ops.destroy import destroy_ships_auto

    types = [ShipType.DD, ShipType.CL]
    ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.destroy_only, types=types, remove_eq=False))
    assert destroy_ships_auto(ctx) is True
    assert recorded == [{'ship_types': types, 'remove_equipment': False}]


def test_destroy_only_empty_types_means_all(recorded: list[dict]):
    """destroy_only + 空舰种列表 → ship_types=None (不过滤, 全量解装)。"""
    from autowsgr.ops.destroy import destroy_ships_auto

    ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.destroy_only))
    assert destroy_ships_auto(ctx) is True
    assert recorded == [{'ship_types': None, 'remove_equipment': True}]


def test_keep_only_computes_complement(recorded: list[dict]):
    """keep_only (保留舰种): 解装除指定舰种外的所有非 Other 舰种。"""
    from autowsgr.ops.destroy import destroy_ships_auto

    protected = [ShipType.CV]
    ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.keep_only, types=protected))
    assert destroy_ships_auto(ctx) is True

    call = recorded[0]
    expected = set(ShipType) - {ShipType.OTHER, *protected}
    assert set(call['ship_types']) == expected
    assert ShipType.CV not in call['ship_types']
    assert ShipType.BG in call['ship_types']
    assert ShipType.OTHER not in call['ship_types']
    assert call['remove_equipment'] is True


def test_keep_only_protects_bg_without_excluding_cbg_or_bbg(recorded: list[dict]):
    ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.keep_only, types=[ShipType.BG]))
    assert destroy_module.destroy_ships_auto(ctx) is True
    selected = recorded[0]['ship_types']
    assert ShipType.BG not in selected
    assert {ShipType.CBG, ShipType.BBG} <= set(selected)


@pytest.mark.parametrize('mode', [DestroyShipWorkMode.keep_only, DestroyShipWorkMode.destroy_only])
def test_other_rejected_before_dialog(mode: DestroyShipWorkMode, recorded: list[dict]):
    ctx = _FakeCtx(_FakeConfig(mode, types=[ShipType.DD, ShipType.OTHER]))
    with pytest.raises(ValueError, match='其他没有对应的解装筛选按钮'):
        destroy_module.destroy_ships_auto(ctx, from_dialog=True)
    assert recorded == []


def test_manual_destroy_rejects_other_before_navigation() -> None:
    ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.all))
    with (
        patch.object(destroy_module, 'goto_page') as navigate,
        patch.object(destroy_module, 'BuildPage') as build_page,
        pytest.raises(ValueError, match='其他没有对应的解装筛选按钮'),
    ):
        destroy_module.destroy_ships(ctx, ship_types=[ShipType.DD, ShipType.OTHER])
    navigate.assert_not_called()
    build_page.assert_not_called()


def test_keep_only_all_types_returns_false(recorded: list[dict]):
    """保留舰种覆盖全部非 Other 舰种 → 无可解装对象 → 返回 False。"""
    from autowsgr.ops.destroy import destroy_ships_auto

    all_real = [t for t in ShipType if t is not ShipType.OTHER]
    ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.keep_only, types=all_real))
    assert destroy_ships_auto(ctx) is False
    assert recorded == []


# ─────────────────────────────────────────────
# from_dialog 弹窗直达路线
# ─────────────────────────────────────────────


class TestFromDialogDispatch:
    """destroy_ships_auto(from_dialog=True): 点弹窗「解装」直达, 再复用 destroy_ships。"""

    def test_from_dialog_clicks_dialog_then_reuses_destroy_ships(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        from autowsgr.ops.destroy import destroy_ships_auto

        calls: list[tuple] = []
        monkeypatch.setattr(
            destroy_module,
            'click_and_wait_for_page',
            lambda _ctrl, *, click_coord, source, target, **_k: calls.append(
                ('dialog', click_coord, source, target)
            ),
        )
        monkeypatch.setattr(
            destroy_module,
            'destroy_ships',
            lambda _ctx, *, ship_types, remove_equipment: calls.append(
                ('destroy', ship_types, remove_equipment)
            ),
        )

        types = [ShipType.DD, ShipType.CL]
        ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.destroy_only, types=types, remove_eq=False))
        assert destroy_ships_auto(ctx, from_dialog=True) is True
        # 先点弹窗「解装」直达建造页, 再复用 destroy_ships (其 goto_page 幂等直达)
        assert calls == [
            ('dialog', CLICK_DOCK_DIALOG_DESTROY, '船坞满弹窗', PageName.BUILD),
            ('destroy', types, False),
        ]

    def test_default_skips_dialog_entry(self, monkeypatch: pytest.MonkeyPatch):
        """from_dialog=False (默认): 不点弹窗, 直接全局导航 destroy_ships。"""
        from autowsgr.ops.destroy import destroy_ships_auto

        calls: list[tuple] = []
        monkeypatch.setattr(
            destroy_module,
            'click_and_wait_for_page',
            lambda *_a, **_k: calls.append(('dialog',)),
        )
        monkeypatch.setattr(
            destroy_module,
            'destroy_ships',
            lambda *_a, **_k: calls.append(('destroy',)),
        )

        ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.all))
        assert destroy_ships_auto(ctx) is True
        assert calls == [('destroy',)]

    def test_from_dialog_exhausted_whitelist_skips_all(self, monkeypatch: pytest.MonkeyPatch):
        """保留舰种覆盖全部舰种 → 弹窗不点、解装不执行。"""
        from autowsgr.ops.destroy import destroy_ships_auto

        calls: list[tuple] = []
        monkeypatch.setattr(
            destroy_module,
            'click_and_wait_for_page',
            lambda *_a, **_k: calls.append(('dialog',)),
        )
        monkeypatch.setattr(
            destroy_module,
            'destroy_ships',
            lambda *_a, **_k: calls.append(('destroy',)),
        )

        all_real = [t for t in ShipType if t is not ShipType.OTHER]
        ctx = _FakeCtx(_FakeConfig(DestroyShipWorkMode.keep_only, types=all_real))
        assert destroy_ships_auto(ctx, from_dialog=True) is False
        assert calls == []
