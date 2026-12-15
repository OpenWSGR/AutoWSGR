"""建造和解装前的页面检查与点击顺序。"""

from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.image_resources import Templates
from autowsgr.types import ShipType
from autowsgr.ui import build_page as build


@pytest.fixture
def ctx(monkeypatch: pytest.MonkeyPatch, fake_clock: MagicMock) -> MagicMock:
    monkeypatch.setattr(build, 'time', fake_clock)
    return MagicMock()


def test_unknown_destroy_type_fails_before_clicking(ctx: MagicMock) -> None:
    # 第二项缺少坐标时也不能先勾选第一项。
    with pytest.raises(ValueError, match='其他没有对应的解装筛选按钮'):
        build.BuildPage(ctx).destroy_ships([ShipType.DD, ShipType.OTHER])
    ctx.ctrl.click.assert_not_called()


def test_destroy_filter_positions_match_the_game_grid() -> None:
    # 按 1280x720 实测面板逐行记录，尤其避免把“其他”或“导战”点到防战。
    rows = [
        ('航母', '轻母', '装母', '战列', '航战'),
        ('战巡', '重巡', '航巡', '雷巡', '轻巡'),
        ('重炮', '驱逐', '导潜', '潜艇', '炮潜'),
        ('补给', '导驱', '防驱', '导巡', '防巡'),
        ('大巡', '导战', '防战'),
    ]
    assert {ShipType(label) for row in rows for label in row} == set(ShipType) - {ShipType.OTHER}
    for labels, y in zip(rows, (141, 208, 274, 342, 407), strict=True):
        for label, x in zip(labels, (710, 828, 947, 1066, 1186)[: len(labels)], strict=True):
            rx, ry = ShipType(label).relative_position_in_destroy
            assert (rx * 1280, ry * 720) == pytest.approx((x, y), abs=5)


@pytest.mark.parametrize('remove', [True, False])
def test_destroy_confirms_filter_before_quick_selection(ctx: MagicMock, remove: bool) -> None:
    build.BuildPage(ctx).destroy_ships([ShipType.DD, ShipType.CL], remove_equipment=remove)
    expected = [
        build.CLICK_DESTROY_ADD,
        build.CLICK_DESTROY_TYPE_FILTER,
        ShipType.DD.relative_position_in_destroy,
        ShipType.CL.relative_position_in_destroy,
        build.CLICK_DESTROY_CONFIRM_FILTER,
        build.CLICK_DESTROY_QUICK_SELECT,
        build.CLICK_DESTROY_CONFIRM_SELECT,
    ]
    if remove:
        expected.append(build.CLICK_DESTROY_REMOVE_EQUIP)
    expected.extend([build.CLICK_DESTROY_CONFIRM, build.CLICK_DESTROY_FOUR_STAR_CONFIRM])
    assert ctx.ctrl.click.call_args_list == [call(*position) for position in expected]


def test_full_depot_stops_before_collecting_or_spending_fast_build(ctx: MagicMock) -> None:
    with patch.object(build, 'ImageChecker') as vision:
        vision.template_exists.return_value = True
        with pytest.raises(RuntimeError, match='仓库已满'):
            build.BuildPage(ctx).collect_all()
    frame = ctx.ctrl.screenshot.return_value
    vision.find_template.assert_called_once_with(frame, Templates.Build.SHIP_COMPLETE)
    vision.template_exists.assert_called_once_with(frame, Templates.Build.SHIP_FULL_DEPOT)
    ctx.ctrl.click.assert_not_called()


def test_fast_build_confirms_once_and_counts_only_collected_items(ctx: MagicMock) -> None:
    page = build.BuildPage(ctx)
    fast, confirm, complete = [MagicMock(center=(x, 0.5)) for x in (0.2, 0.4, 0.6)]
    with patch.object(build, 'ImageChecker') as vision:
        vision.find_template.side_effect = [fast, None, complete, None]
        vision.find_any.return_value = confirm
        vision.template_exists.return_value = False
        assert page.collect_all('equipment', allow_fast_build=True) == 1
    assert ctx.ctrl.click.call_args_list == [call(*m.center) for m in (fast, confirm, complete)]
    assert [c.args[1] for c in vision.find_template.call_args_list] == [
        Templates.Build.EQUIP_FAST,
        Templates.Build.EQUIP_FAST,
        Templates.Build.EQUIP_COMPLETE,
        Templates.Build.EQUIP_COMPLETE,
    ]


def test_build_confirmation_requires_resource_screen(ctx: MagicMock) -> None:
    start = (0.5, 0.2)
    with patch.object(build, 'ImageChecker') as vision:
        vision.find_template.return_value.center = start
        vision.template_exists.return_value = False
        with pytest.raises(RuntimeError, match='资源选择页面未出现'):
            build.BuildPage(ctx).start_new_build()
    ctx.ctrl.click.assert_called_once_with(*start)
