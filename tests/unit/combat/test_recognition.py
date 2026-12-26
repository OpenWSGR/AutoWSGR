"""测试 autowsgr.combat.recognition。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.combat import recognition
from autowsgr.combat.recognition import (
    ShipDropResult,
    detect_mvp,
    recognize_enemy_formation,
    recognize_enemy_ships,
    recognize_ship_drop,
)
from autowsgr.image_resources import CombatTemplates
from autowsgr.vision import FastOCREngine, OCRResult
from autowsgr.vision.ocr_rules import set_user_ship_name_aliases, set_user_ship_name_corrections


class TestRecognizeEnemyShips:
    """recognize_enemy_ships 测试。"""

    def test_fight_mode(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        dll = MagicMock()
        dll.recognize_enemy.return_value = 'BB CV DD DD DD NO'
        with patch('autowsgr.combat.recognition.get_api_dll', return_value=dll):
            result = recognize_enemy_ships(screen, mode='fight')
        assert result == {'BB': 1, 'CV': 1, 'DD': 3, 'ALL': 5}

    def test_exercise_mode(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        dll = MagicMock()
        dll.recognize_enemy.return_value = 'NO NO NO BC BC BC'
        with patch('autowsgr.combat.recognition.get_api_dll', return_value=dll):
            result = recognize_enemy_ships(screen, mode='exercise')
        assert result == {'BC': 3, 'ALL': 3}

    def test_invalid_mode(self) -> None:
        with pytest.raises(ValueError, match='不支持的模式'):
            recognize_enemy_ships(np.zeros((10, 10, 3)), mode='invalid')

    def test_all_no_ship(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        dll = MagicMock()
        dll.recognize_enemy.return_value = 'NO NO NO NO NO NO'
        with patch('autowsgr.combat.recognition.get_api_dll', return_value=dll):
            result = recognize_enemy_ships(screen)
        assert result == {'ALL': 0}


class TestRecognizeEnemyFormation:
    """recognize_enemy_formation 测试。"""

    def test_exact_match(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        ocr = MagicMock()
        ocr.recognize_single.return_value = MagicMock(text='单纵阵')
        mock_roi = MagicMock()
        mock_roi.crop.return_value = np.zeros((50, 50, 3), dtype=np.uint8)
        with patch.object(recognition, '_FORMATION_ROI', mock_roi):
            result = recognize_enemy_formation(screen, ocr)
        assert result == '单纵阵'

    def test_fuzzy_match(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        ocr = MagicMock()
        ocr.recognize_single.return_value = MagicMock(text='梯形')
        mock_roi = MagicMock()
        mock_roi.crop.return_value = np.zeros((50, 50, 3), dtype=np.uint8)
        with patch.object(recognition, '_FORMATION_ROI', mock_roi):
            result = recognize_enemy_formation(screen, ocr)
        assert result == '梯形阵'

    def test_empty_returns_empty(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        ocr = MagicMock()
        ocr.recognize_single.return_value = MagicMock(text='')
        mock_roi = MagicMock()
        mock_roi.crop.return_value = np.zeros((50, 50, 3), dtype=np.uint8)
        with patch.object(recognition, '_FORMATION_ROI', mock_roi):
            result = recognize_enemy_formation(screen, ocr)
        assert result == ''

    def test_unknown_text_passes_through(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        ocr = MagicMock()
        ocr.recognize_single.return_value = MagicMock(text='未知阵型')
        mock_roi = MagicMock()
        mock_roi.crop.return_value = np.zeros((50, 50, 3), dtype=np.uint8)
        with patch.object(recognition, '_FORMATION_ROI', mock_roi):
            result = recognize_enemy_formation(screen, ocr)
        assert result == '未知阵型'


class TestRecognizeShipDrop:
    """recognize_ship_drop 测试。"""

    @pytest.fixture
    def ship_screen(self) -> np.ndarray:
        screen = np.zeros((540, 960, 3), dtype=np.uint8)
        menu = CombatTemplates.GET_SHIP
        screen[436 : 436 + menu.height, 38 : 38 + menu.width] = menu.image
        return screen

    @pytest.mark.parametrize(
        ('raw', 'ship_type', 'expected'),
        [
            ('岛风', '驱逐舰', '岛风'),
            ('敷波', '驱逐舰', '敷波'),
            ('柿', '驱逐舰', '敷波'),
            ('柿', '轻巡洋舰', None),
            ('柿', '', None),
            ('柚', '驱逐舰', None),
            ('杮', '驱逐舰', None),
            ('柿子', '驱逐舰', None),
        ],
    )
    def test_drop_display_name(
        self, ship_screen: np.ndarray, raw: str, ship_type: str, expected: str | None
    ) -> None:
        ocr = FastOCREngine.__new__(FastOCREngine)
        with patch.object(
            ocr, 'recognize', side_effect=[[OCRResult(raw, 1)], [OCRResult(ship_type, 1)]]
        ):
            result = recognize_ship_drop(ship_screen, ocr)
        assert result == ShipDropResult(ship_name=expected, ship_type=ship_type or None)

    @pytest.mark.parametrize(
        ('alias', 'correction', 'expected'),
        [
            ('敷波', '', '敷波'),
            ('', '敷波', '敷波'),
            ('绫波', '', None),
            ('', '绫波', None),
            ('绫波', '敷波', None),
        ],
    )
    def test_drop_alias_conflict(
        self, ship_screen: np.ndarray, alias: str, correction: str, expected: str | None
    ) -> None:
        ocr = FastOCREngine.__new__(FastOCREngine)
        try:
            if alias:
                assert set_user_ship_name_aliases({'柿': alias}) == 1
            if correction:
                assert set_user_ship_name_corrections({'柿': correction}) == 1
            for strict in (False, True):
                with patch.object(
                    ocr, 'recognize', side_effect=[[OCRResult('柿', 1)], [OCRResult('驱逐舰', 1)]]
                ):
                    result = recognize_ship_drop(ship_screen, ocr, require_exact=strict)
                assert result.ship_name == expected
        finally:
            set_user_ship_name_aliases({})
            set_user_ship_name_corrections({})

    def test_direct_drop_rejects_item_menu(self, ship_screen: np.ndarray) -> None:
        # 决战奖励直接调用识别，即便同时命中舰船菜单也不能用显示名补出舰船。
        item = CombatTemplates.GET_ITEM
        ship_screen[410 : 410 + item.height, 12 : 12 + item.width] = item.image
        ocr = FastOCREngine.__new__(FastOCREngine)
        with patch.object(
            ocr, 'recognize', side_effect=[[OCRResult('柿', 1)], [OCRResult('驱逐舰', 1)]]
        ):
            assert recognize_ship_drop(ship_screen, ocr).ship_name is None

    def test_empty_results(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        ocr = FastOCREngine.__new__(FastOCREngine)
        with patch.object(ocr, 'recognize', return_value=[]):
            result = recognize_ship_drop(screen, ocr)
        assert result == ShipDropResult(ship_name=None, ship_type=None)


class TestDetectMvp:
    """detect_mvp 测试。"""

    def test_no_badge(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        with patch(
            'autowsgr.vision.ImageChecker.find_template',
            return_value=None,
        ):
            assert detect_mvp(screen) is None

    def test_slot_1(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        detail = MagicMock()
        detail.center = (0.5, 142 / 540)
        detail.confidence = 0.95
        with patch(
            'autowsgr.vision.ImageChecker.find_template',
            return_value=detail,
        ):
            assert detect_mvp(screen) == 1

    def test_slot_6(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        detail = MagicMock()
        detail.center = (0.5, 517 / 540)
        detail.confidence = 0.92
        with patch(
            'autowsgr.vision.ImageChecker.find_template',
            return_value=detail,
        ):
            assert detect_mvp(screen) == 6

    def test_midpoint_slot_3(self) -> None:
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        detail = MagicMock()
        detail.center = (0.5, 292 / 540)
        detail.confidence = 0.90
        with patch(
            'autowsgr.vision.ImageChecker.find_template',
            return_value=detail,
        ):
            assert detect_mvp(screen) == 3
