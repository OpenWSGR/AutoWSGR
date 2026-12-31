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
            ('岛风', '驱逐舰', None),  # 267 和 549 同名同型，纯名称事件无法消歧
            ('虎', '轻巡洋舰', None),
            ('无比', '战列巡洋舰', None),
            ('豹', '驱逐舰', None),
            ('鹰', '潜水艇', None),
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
        ('raw', 'alias', 'correction', 'ordinary', 'strict'),
        [
            ('柿', '敷波', '', '敷波', '敷波'),
            ('柿', '', '敷波', '敷波', '敷波'),
            ('柿', '绫波', '', None, None),
            ('柿', '', '绫波', None, None),
            ('柿', '绫波', '敷波', None, None),
            ('柿', '敷波', '绫波', None, None),
            ('柿|岚', '', '绫波', None, None),
            ('空想', '', '', '空想', '空想'),
            ('空想', '', '岚', None, None),
            ('空想|?', '', '岚', None, None),
            ('空想', '', '空想', '空想', '空想'),
            ('萍', '岚', '', '岚', None),
            ('萍', '岚', '空想', None, None),
            ('小无比', '无比', '', None, None),
            ('小岛风', '岛风', '', None, None),
            ('柿', '岛风', '', None, None),
            ('长跑训练', '', '空想', None, None),
            ('核心', '', '热心', None, None),
            ('核心。', '', '', None, None),
            ('驱逐核心。', '', '', None, None),
            ('驱逐·核 心', '', '', None, None),
            ('驱逐核|心', '', '热心', None, None),
            ('改造核心x1', '', '热心', None, None),
            ('巡洋改造核心', '', '热心', None, None),
            ('战列核心', '', '热心', None, None),
            ('航母核心', '', '热心', None, None),
            ('潜艇核心', '', '热心', None, None),
            ('旧照片', '', '旧金山', None, None),
            ('旧照|片。', '', '旧金山', None, None),
            ('旧金山', '', '', '旧金山', None),
            ('核心成员', '热心', '', '热心', None),
            ('空想。', '岚', '', None, None),
            ('空想。', '空想', '', '空想', None),
            ('空想·改', '岚', '', None, None),
            ('柿·改。', '', '绫波', None, None),
            ('柿·改', '', '绫波', None, None),
            ('柿子', '', '绫波', None, None),
            ('柿。', '', '绫波', None, None),
            ('空相', '', '', '空想', None),
            ('空相', '', '空想', '空想', None),
        ],
    )
    def test_drop_rules_and_low_score(
        self,
        ship_screen: np.ndarray,
        raw: str,
        alias: str,
        correction: str,
        ordinary: str | None,
        strict: str | None,
    ) -> None:
        ocr = FastOCREngine.__new__(FastOCREngine)
        try:
            if alias:
                assert set_user_ship_name_aliases({raw: alias}) == 1
            if correction:
                assert set_user_ship_name_corrections({raw[0]: correction}) == 1
            boxes = [OCRResult(part, 0.45) for part in raw.split('|')]
            for exact, expected in ((False, ordinary), (True, strict)):
                with patch.object(
                    ocr,
                    'recognize',
                    side_effect=[boxes, [OCRResult('驱逐舰', 0.45)]],
                ):
                    drop = recognize_ship_drop(ship_screen, ocr, require_exact=exact)
                    assert drop.ship_name == expected
        finally:
            set_user_ship_name_aliases({})
            set_user_ship_name_corrections({})

    @pytest.mark.parametrize(
        ('alias', 'target', 'raw', 'expected'),
        [
            ('旧照', '旧金山', '旧照片', None),
            ('旧照', '旧金山', '旧照|片', None),
            ('旧照', '旧金山', '旧照', '旧金山'),
            ('柿', '绫波', '柿（改）', None),
            ('柿', '绫波', '柿(改)', None),
        ],
    )
    def test_drop_before_alias_resolution(
        self, ship_screen: np.ndarray, alias: str, target: str, raw: str, expected: str | None
    ) -> None:
        ocr = FastOCREngine.__new__(FastOCREngine)
        try:
            assert set_user_ship_name_aliases({alias: target}) == 1
            boxes = [OCRResult(part, 0.45) for part in raw.split('|')]
            with patch.object(ocr, 'recognize', side_effect=[boxes, []]):
                assert recognize_ship_drop(ship_screen, ocr).ship_name == expected
        finally:
            set_user_ship_name_aliases({})

    @pytest.mark.parametrize(
        ('right', 'expected'),
        [
            ((53, 11, 73, 32), None),
            ((53, 1, 73, 11), '旧金山'),  # 另一行
            ((110, 11, 130, 32), '旧金山'),  # 相距超过两字高
            ((5, 11, 12, 32), '旧金山'),  # 「片」确实在左
            (None, '旧金山'),
        ],
    )
    def test_drop_photo_requires_neighboring_boxes(
        self, ship_screen: np.ndarray, right: tuple[int, int, int, int] | None, expected: str | None
    ) -> None:
        ocr = FastOCREngine.__new__(FastOCREngine)
        try:
            assert set_user_ship_name_aliases({'旧照': '旧金山'}) == 1
            left = OCRResult('旧照', 0.45, (12, 12, 52, 33))
            boxes = [OCRResult('片。', 0.4, right), left, left]
            with patch.object(ocr, 'recognize', side_effect=[boxes, []]):
                assert recognize_ship_drop(ship_screen, ocr).ship_name == expected
        finally:
            set_user_ship_name_aliases({})

    def test_drop_reorders_only_the_item_check(self, ship_screen: np.ndarray) -> None:
        ocr = FastOCREngine.__new__(FastOCREngine)
        boxes = [
            OCRResult('心', 0.4, (53, 1, 73, 22)),
            OCRResult('·', 0.4, (50, 2, 52, 23)),
            OCRResult('核', 0.4, (31, 2, 50, 23)),
            OCRResult('驱逐', 0.9, (1, 3, 30, 24)),
        ]
        with patch.object(ocr, 'match_ship_name', return_value='热心') as match:
            with patch.object(ocr, 'recognize', side_effect=[boxes, []]):
                assert recognize_ship_drop(ship_screen, ocr).ship_name is None
                match.assert_not_called()
            # 相同位置换成「热心」，匹配器仍按原始顺序接收两个文字框。
            hot = OCRResult('热', 0.45, (31, 2, 50, 23))
            with patch.object(ocr, 'recognize', side_effect=[[boxes[0], hot], []]):
                assert recognize_ship_drop(ship_screen, ocr).ship_name == '热心'
                match.assert_called_once_with([boxes[0], hot])

    @pytest.mark.parametrize(
        ('name', 'label'),
        [
            ('空想', '驱逐'),
            ('空想', 'DD'),
            ('空想', '未知'),
            ('空想', ''),
            ('空想·改', '驱逐舰'),
            ('空想。', '驱逐舰'),
            ('虎', '驱逐舰'),
            ('岛风', '驱逐舰'),
            ('无比', '战列巡洋舰'),
            ('扶桑', '航空战列舰'),  # 改造换型，不可拼接基础名与改造舰种
            ('S-189', '潜艇'),
            ('鹰', '潜水艇'),
            ('豹', '驱逐舰'),
            ('萍', '驱逐舰'),
            ('', '驱逐舰'),
        ],
    )
    def test_direct_drop_with_star_requires_exact_pair(
        self, ship_screen: np.ndarray, name: str, label: str
    ) -> None:
        # 决战绕过 actions 直调，也必须按同帧星标选择严格路径。
        item = CombatTemplates.GET_ITEM
        ship_screen[165 : 165 + item.height, 753 : 753 + item.width] = item.image
        ocr = FastOCREngine.__new__(FastOCREngine)
        with patch.object(
            ocr, 'recognize', side_effect=[[OCRResult(name, 1)], [OCRResult(label, 1)]]
        ):
            assert recognize_ship_drop(ship_screen, ocr).ship_name is None

    def test_stale_phase_without_ship_menu(self) -> None:
        ocr = MagicMock()
        ocr.match_ship_name.return_value = '空想'
        screen = np.zeros((540, 960, 3), dtype=np.uint8)
        assert recognize_ship_drop(screen, ocr).ship_name is None
        ocr.recognize.assert_not_called()

    @pytest.mark.parametrize('noise', [False, True])
    @pytest.mark.parametrize(('raw', 'wrong'), [('S-189', 'S-49'), ('U-10', 'U-103')])
    def test_exact_submarine_name_wins_over_stale_candidates(
        self, ship_screen: np.ndarray, raw: str, wrong: str, noise: bool
    ) -> None:
        ocr = MagicMock()
        ocr.recognize.return_value = [OCRResult(raw, 1)]
        if noise:
            ocr.recognize.return_value.append(OCRResult('?', 0.45))
        ocr.recognize_single.return_value = OCRResult('潜水艇', 1)
        ocr.match_ship_name.return_value = wrong
        assert recognize_ship_drop(ship_screen, ocr).ship_name == raw

    def test_direct_drop_rejects_item_menu(self, ship_screen: np.ndarray) -> None:
        # 决战奖励直接调用识别，即便同时命中舰船菜单也不能用显示名补出舰船。
        item = CombatTemplates.GET_ITEM
        ship_screen[410 : 410 + item.height, 12 : 12 + item.width] = item.image
        ocr = MagicMock()
        assert recognize_ship_drop(ship_screen, ocr).ship_name is None
        ocr.recognize.assert_not_called()

    def test_empty_results(self, ship_screen: np.ndarray) -> None:
        ocr = FastOCREngine.__new__(FastOCREngine)
        with patch.object(ocr, 'recognize', return_value=[]):
            result = recognize_ship_drop(ship_screen, ocr)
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
