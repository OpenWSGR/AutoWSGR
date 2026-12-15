"""出征准备页的识别、控件和操作。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from autowsgr.emulator import AndroidController
from autowsgr.types import ShipDamageState
from autowsgr.ui.battle.constants import (
    AUTO_SUPPLY_PROBE,
    CLICK_AUTO_SUPPLY,
    CLICK_BACK,
    CLICK_FLEET,
    CLICK_START_BATTLE,
    CLICK_SUPPORT,
    FLEET_PROBE,
    SHIP_LEVEL_CROP,
)
from autowsgr.ui.battle.preparation import CLICK_PANEL, PANEL_PROBE, BattlePreparationPage, Panel
from autowsgr.vision import FastOCREngine, OCRResult
from autowsgr.vision.ocr_rules import EasyOCRProfile

from tests.unit.ui.battle._helpers import _make_ctx


_FLEET_SELECTED = (16, 133, 228)


_FLEET_UNSELECTED = (26, 43, 69)


_PANEL_SELECTED = (30, 139, 240)


_PANEL_UNSELECTED = (27, 61, 88)


_AUTO_ON = (13, 140, 233)


_AUTO_OFF = (50, 50, 50)


_W, _H = 960, 540


def _set_pixel(screen: np.ndarray, rx: float, ry: float, rgb: tuple[int, int, int]) -> None:
    """在相对坐标处设置像素颜色（与 PixelChecker.get_pixel 使用相同算法）。"""
    h, w = screen.shape[:2]
    px, py = int(rx * w), int(ry * h)
    screen[py, px] = rgb


def _make_screen(
    selected_fleet: int = 1,
    active_panel: Panel = Panel.STATS,
    auto_supply: bool = True,
) -> np.ndarray:
    """生成出征准备页面的合成截图。

    仅在探测点位置写入对应状态颜色，其余区域为黑色。
    """
    screen = np.zeros((_H, _W, 3), dtype=np.uint8)

    # 舰队标签
    for fid, (x, y) in FLEET_PROBE.items():
        color = _FLEET_SELECTED if fid == selected_fleet else _FLEET_UNSELECTED
        _set_pixel(screen, x, y, color)

    # 面板标签
    for panel, (x, y) in PANEL_PROBE.items():
        color = _PANEL_SELECTED if panel == active_panel else _PANEL_UNSELECTED
        _set_pixel(screen, x, y, color)

    # 自动补给
    ax, ay = AUTO_SUPPLY_PROBE
    _set_pixel(screen, ax, ay, _AUTO_ON if auto_supply else _AUTO_OFF)

    # 出征准备页面模板 (使 is_current_page 模板匹配命中)。
    # 贴到右上角空白区, 避开舰队/面板/补给探测点 (均在中下及左侧)。
    from autowsgr.image_resources._lazy import load_template

    tmpl = load_template('page/fight_prepare_540p.png')
    th, tw = tmpl.image.shape[:2]
    screen[0:th, _W - tw : _W] = tmpl.image

    return screen


def test_ship_level_crop_uses_calibrated_regions():
    assert SHIP_LEVEL_CROP == {
        0: (0.0508, 0.5667, 0.0953, 0.5875),
        1: (0.1672, 0.5667, 0.2117, 0.5875),
        2: (0.2836, 0.5667, 0.3281, 0.5875),
        3: (0.3992, 0.5667, 0.4438, 0.5875),
        4: (0.5164, 0.5667, 0.5609, 0.5875),
        5: (0.6328, 0.5667, 0.6773, 0.5875),
    }


class TestLevelOCRRouting:
    @staticmethod
    def _single_ship_damage() -> dict[int, ShipDamageState]:
        return {
            0: ShipDamageState.NORMAL,
            **dict.fromkeys(range(1, 6), ShipDamageState.NO_SHIP),
        }

    def test_easyocr_path_applies_otsu_and_shared_rules(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize_line.return_value = [
            OCRResult(text='LV.1D3', confidence=0.99),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)

        with (
            patch.object(
                page,
                'detect_ship_damage',
                return_value=self._single_ship_damage(),
            ),
            patch(
                'autowsgr.ui.battle.detection.cv2.threshold',
                wraps=cv2.threshold,
            ) as threshold,
        ):
            levels = page._recognize_fleet_levels(screen)

        assert levels[0] == 103
        threshold.assert_called_once()
        assert threshold.call_args.args[3] == cv2.THRESH_BINARY + cv2.THRESH_OTSU
        assert ocr.recognize_line.call_args.kwargs == {
            'easyocr_profile': EasyOCRProfile.FLEET_SHIP_LEVEL,
        }
        assert ocr.recognize_line.call_args.args[0].shape == (30, 112, 3)

    def test_fastocr_path_keeps_original_roi_and_shared_rules(self):
        ctrl = MagicMock(spec=AndroidController)
        easyocr = MagicMock()
        fastocr = MagicMock()
        fastocr.recognize_line.return_value = [
            OCRResult(text='LV.S', confidence=0.99),
        ]
        page = BattlePreparationPage(
            _make_ctx(
                ctrl,
                easyocr,
                ship_ocr=fastocr,
            ),
        )
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)

        with (
            patch.object(
                page,
                'detect_ship_damage',
                return_value=self._single_ship_damage(),
            ),
            patch('autowsgr.ui.battle.detection.cv2.threshold') as threshold,
        ):
            levels = page._recognize_fleet_levels(screen)

        assert levels[0] == 5
        threshold.assert_not_called()
        fastocr.recognize_line.assert_called_once()
        assert fastocr.recognize_line.call_args.kwargs == {
            'easyocr_profile': EasyOCRProfile.FLEET_SHIP_LEVEL,
        }
        assert fastocr.recognize_line.call_args.args[0].shape == (15, 56, 3)
        easyocr.recognize_line.assert_not_called()

    def test_general_fastocr_without_enhancement_keeps_the_original_roi(self):
        ocr = MagicMock(spec=FastOCREngine)
        ocr.recognize_line.return_value = [OCRResult(text='LV.103', confidence=0.99)]
        page = BattlePreparationPage(_make_ctx(MagicMock(spec=AndroidController), ocr))
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        assert page._recognize_fleet_levels(screen, [0]) == {0: 103}
        assert ocr.recognize_line.call_args.args[0].shape == (15, 56, 3)

    def test_requested_level_slots_skip_damage_detection(self):
        ctrl = MagicMock(spec=AndroidController)
        ocr = MagicMock()
        ocr.recognize_line.return_value = [
            OCRResult(text='LV.103', confidence=0.99),
        ]
        page = BattlePreparationPage(_make_ctx(ctrl, ocr))
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)

        with patch.object(page, 'detect_ship_damage') as detect_damage:
            levels = page._recognize_fleet_levels(screen, [2])

        assert levels == {2: 103}
        detect_damage.assert_not_called()
        ocr.recognize_line.assert_called_once()

    @pytest.mark.parametrize(
        ('text', 'expected'),
        [
            ('LV.1D3', 103),
            ('LV.S', 5),
            ('LV.B', 8),
            ('L.1', 1),
            ('L.3', 3),
            ('L.1I0', 110),
            ('L1.110', 110),
            ('LV.110', 110),
            ('LV.111', None),
        ],
    )
    def test_level_parser_uses_shared_rules(
        self,
        text: str,
        expected: int | None,
    ):
        assert BattlePreparationPage._parse_level(text) == expected


class TestIsCurrentPage:
    """is_current_page 用页面模板匹配, 不校验舰队/面板状态。

    合成截图 _make_screen 已嵌入出征准备模板 (贴右上角), 故各状态变化下
    is_current_page 仍命中; 状态查询 (get_selected_fleet / get_active_panel)
    由专门的 Test 类覆盖。
    """

    def test_default_state_detected(self):
        screen = _make_screen()
        assert BattlePreparationPage.is_current_page(screen).matched

    def test_fleet_2_selected(self):
        screen = _make_screen(selected_fleet=2)
        assert BattlePreparationPage.is_current_page(screen).matched

    def test_fleet_4_quick_repair(self):
        screen = _make_screen(selected_fleet=4, active_panel=Panel.QUICK_REPAIR)
        assert BattlePreparationPage.is_current_page(screen).matched

    def test_blank_screen_not_detected(self):
        # 缺少模板的屏幕不应被识别为出征准备页
        screen = np.zeros((_H, _W, 3), dtype=np.uint8)
        assert not BattlePreparationPage.is_current_page(screen).matched

    def test_two_fleets_selected_still_detected(self):
        """is_current_page 仅验证页面模板，不校验状态合法性。"""
        screen = _make_screen(selected_fleet=1)
        _set_pixel(screen, *FLEET_PROBE[2], _FLEET_SELECTED)
        assert BattlePreparationPage.is_current_page(screen).matched

    def test_no_panel_selected_still_detected(self):
        """is_current_page 仅验证页面模板，不校验面板状态。"""
        screen = _make_screen()
        # 把唯一选中的面板清掉，模板仍在
        _set_pixel(screen, *PANEL_PROBE[Panel.STATS], _PANEL_UNSELECTED)
        assert BattlePreparationPage.is_current_page(screen).matched


class TestGetSelectedFleet:
    @pytest.mark.parametrize('fleet', [1, 2, 3, 4])
    def test_each_fleet(self, fleet: int):
        screen = _make_screen(selected_fleet=fleet)
        assert BattlePreparationPage.get_selected_fleet(screen) == fleet

    def test_none_selected(self):
        screen = np.zeros((_H, _W, 3), dtype=np.uint8)
        assert BattlePreparationPage.get_selected_fleet(screen) is None


class TestGetActivePanel:
    @pytest.mark.parametrize('panel', list(Panel))
    def test_each_panel(self, panel: Panel):
        screen = _make_screen(active_panel=panel)
        assert BattlePreparationPage.get_active_panel(screen) == panel

    def test_none_active(self):
        screen = np.zeros((_H, _W, 3), dtype=np.uint8)
        assert BattlePreparationPage.get_active_panel(screen) is None


class TestAutoSupply:
    def test_enabled(self):
        screen = _make_screen(auto_supply=True)
        assert BattlePreparationPage.is_auto_supply_enabled(screen) is True

    def test_disabled(self):
        screen = _make_screen(auto_supply=False)
        assert BattlePreparationPage.is_auto_supply_enabled(screen) is False


class TestActions:
    @pytest.fixture
    def page(self) -> tuple[BattlePreparationPage, MagicMock]:
        ctrl = MagicMock(spec=AndroidController)
        return BattlePreparationPage(_make_ctx(ctrl)), ctrl

    def test_go_back(
        self,
        page: tuple[BattlePreparationPage, MagicMock],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        pg, ctrl = page
        # go_back 用到达验证 (click_and_wait_for_page): 点击后需识别为 MAP 才算成功。
        # MapPage 识别走 tabbed 模板匹配, 构造假帧太重, 直接 mock checker 命中。
        from autowsgr.ui.map.page import MapPage
        from autowsgr.ui.page import PageMatch

        monkeypatch.setattr(
            MapPage,
            'is_current_page',
            staticmethod(lambda _s: PageMatch(name='map', matched=True, score=0.9)),
        )
        ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)

        pg.go_back()
        ctrl.click.assert_called_once_with(*CLICK_BACK)

    def test_go_back_raises_when_map_not_reached(
        self,
        page: tuple[BattlePreparationPage, MagicMock],
        monkeypatch: pytest.MonkeyPatch,
        fake_clock: MagicMock,
    ) -> None:
        """到达验证: 点击后画面仍在准备页 (MAP 不命中) → NavigationError, 不再假成功。"""
        pg, ctrl = page
        from autowsgr.ui.map.page import MapPage
        from autowsgr.ui.page import PageMatch
        from autowsgr.ui.utils import NavigationError

        monkeypatch.setattr(
            MapPage,
            'is_current_page',
            staticmethod(lambda _s: PageMatch(name='map', matched=False, score=0.0)),
        )
        ctrl.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)

        with (
            patch('autowsgr.ui.utils.navigation.time', fake_clock),
            patch('autowsgr.ui.page.get_current_page', return_value='准备页'),
            patch('autowsgr.infra.logger.save_image'),
            pytest.raises(NavigationError, match='超时'),
        ):
            pg.go_back()
        ctrl.click.assert_called_once_with(*CLICK_BACK)
        assert ctrl.screenshot.call_count > 1

    def test_start_battle(self, page: tuple[BattlePreparationPage, MagicMock]):
        pg, ctrl = page
        pg.start_battle()
        ctrl.click.assert_called_once_with(*CLICK_START_BATTLE)


class TestSelectFleet:
    @pytest.fixture
    def page(self) -> tuple[BattlePreparationPage, MagicMock]:
        ctrl = MagicMock(spec=AndroidController)
        return BattlePreparationPage(_make_ctx(ctrl)), ctrl

    @pytest.mark.parametrize('fleet', [1, 2, 3, 4])
    def test_valid_fleet(self, page: tuple[BattlePreparationPage, MagicMock], fleet: int):
        pg, ctrl = page
        pg.select_fleet(fleet)
        ctrl.click.assert_called_once_with(*CLICK_FLEET[fleet])

    def test_invalid_fleet_raises(self, page: tuple[BattlePreparationPage, MagicMock]):
        pg, _ctrl = page
        with pytest.raises(ValueError, match='1-4'):
            pg.select_fleet(5)

    def test_fleet_zero_raises(self, page: tuple[BattlePreparationPage, MagicMock]):
        pg, _ctrl = page
        with pytest.raises(ValueError, match='舰队编号'):
            pg.select_fleet(0)


class TestSelectPanel:
    @pytest.fixture
    def page(self) -> tuple[BattlePreparationPage, MagicMock]:
        ctrl = MagicMock(spec=AndroidController)
        return BattlePreparationPage(_make_ctx(ctrl)), ctrl

    @pytest.mark.parametrize('panel', list(Panel))
    def test_each_panel(self, page: tuple[BattlePreparationPage, MagicMock], panel: Panel):
        pg, ctrl = page
        pg.select_panel(panel)
        ctrl.click.assert_called_once_with(*CLICK_PANEL[panel])

    def test_quick_supply(self, page: tuple[BattlePreparationPage, MagicMock]):
        pg, ctrl = page
        pg.quick_supply()
        ctrl.click.assert_called_once_with(*CLICK_PANEL[Panel.QUICK_SUPPLY])

    def test_quick_repair(self, page: tuple[BattlePreparationPage, MagicMock]):
        pg, ctrl = page
        pg.quick_repair()
        ctrl.click.assert_called_once_with(*CLICK_PANEL[Panel.QUICK_REPAIR])


class TestToggles:
    @pytest.fixture
    def page(self) -> tuple[BattlePreparationPage, MagicMock]:
        ctrl = MagicMock(spec=AndroidController)
        return BattlePreparationPage(_make_ctx(ctrl)), ctrl

    def test_toggle_battle_support(self, page: tuple[BattlePreparationPage, MagicMock]):
        pg, ctrl = page
        pg.toggle_battle_support()
        ctrl.click.assert_called_once_with(*CLICK_SUPPORT)

    def test_toggle_auto_supply(self, page: tuple[BattlePreparationPage, MagicMock]):
        pg, ctrl = page
        pg.toggle_auto_supply()
        ctrl.click.assert_called_once_with(*CLICK_AUTO_SUPPLY)
