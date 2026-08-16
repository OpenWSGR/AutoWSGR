"""像素匹配与界面识别。"""

from __future__ import annotations

from typing import ClassVar

import numpy as np
import pytest

from autowsgr.vision import (
    Color,
    MatchStrategy,
    PixelChecker,
    PixelDetail,
    PixelRule,
    PixelSignature,
)

from tests.unit.vision._helpers import solid_screen


def patch_screen(
    screen: np.ndarray, patches: dict[tuple[int, int], tuple[int, int, int]]
) -> np.ndarray:
    """在截图指定坐标写入颜色 {(x,y): (r,g,b)}。"""
    s = screen.copy()
    for (x, y), rgb in patches.items():
        s[y, x] = rgb
    return s


class TestPixelCheckerSingle:
    def test_get_pixel_reads_correct_position(self):
        # 纯色屏，任意相对坐标均返回相同颜色
        screen = solid_screen(100, 150, 200)
        c = PixelChecker.get_pixel(screen, x=0.5, y=0.5)
        assert c == Color(r=100, g=150, b=200)

    def test_get_pixel_origin(self):
        screen = solid_screen(0, 0, 0)
        screen[0, 0] = [1, 2, 3]
        c = PixelChecker.get_pixel(screen, x=0.0, y=0.0)
        assert c == Color(r=1, g=2, b=3)

    def test_get_pixel_reads_y_then_x(self):
        """确保内部转换为 screen[py, px] 顺序正确。
        10x10 屏幕: x=0.7 → col 7,  y=0.3 → row 3
        """
        screen = np.zeros((10, 10, 3), dtype=np.uint8)
        screen[3, 7] = [11, 22, 33]  # row=3, col=7
        c = PixelChecker.get_pixel(screen, x=0.7, y=0.3)
        assert c.r == 11
        assert c.g == 22
        assert c.b == 33

    def test_get_pixel_clips_out_of_range_coordinates(self):
        """越界相对坐标裁剪到边缘：负坐标不借负索引回绕，超 1.0 不抛 IndexError。"""
        screen = np.zeros((10, 20, 3), dtype=np.uint8)
        screen[:, :] = [200, 200, 200]  # 底色
        screen[:, 0] = [1, 1, 1]  # 左边缘列
        screen[:, -1] = [9, 9, 9]  # 右边缘列
        assert PixelChecker.get_pixel(screen, x=-0.05, y=0.5) == Color(r=1, g=1, b=1)
        assert PixelChecker.get_pixel(screen, x=1.05, y=0.5) == Color(r=9, g=9, b=9)
        assert PixelChecker.get_pixel(screen, x=0.5, y=-0.05) == Color(r=200, g=200, b=200)
        assert PixelChecker.get_pixel(screen, x=0.5, y=1.05) == Color(r=200, g=200, b=200)

    def test_check_pixel_match(self):
        screen = solid_screen(100, 150, 200)
        assert PixelChecker.check_pixel(screen, 0.5, 0.5, Color.of(100, 150, 200)) is True

    def test_check_pixel_within_tolerance(self):
        screen = solid_screen(100, 100, 100)
        assert (
            PixelChecker.check_pixel(screen, 0.0, 0.0, Color.of(115, 108, 98), tolerance=30) is True
        )

    def test_check_pixel_outside_tolerance(self):
        screen = solid_screen(0, 0, 0)
        assert (
            PixelChecker.check_pixel(screen, 0.0, 0.0, Color.of(255, 255, 255), tolerance=30)
            is False
        )

    def test_check_pixel_exact_tolerance_boundary(self):
        screen = solid_screen(0, 0, 0)
        # distance to (3,4,0) = 5.0
        target = Color.of(3, 4, 0)
        assert PixelChecker.check_pixel(screen, 0.0, 0.0, target, tolerance=5.0) is True
        assert PixelChecker.check_pixel(screen, 0.0, 0.0, target, tolerance=4.9) is False


class TestPixelCheckerBatch:
    def test_get_pixels_returns_list(self):
        screen = solid_screen(50, 60, 70)
        colors = PixelChecker.get_pixels(screen, [(0.0, 0.0), (0.1, 0.1), (0.2, 0.2)])
        assert len(colors) == 3
        assert all(c == Color(r=50, g=60, b=70) for c in colors)

    def test_get_pixels_empty(self):
        screen = solid_screen(0, 0, 0)
        assert PixelChecker.get_pixels(screen, []) == []

    def test_check_pixels_all_match(self):
        screen = solid_screen(50, 60, 70)
        rules = [
            PixelRule.of(0.0, 0.0, (50, 60, 70)),
            PixelRule.of(0.5, 0.5, (50, 60, 70)),
        ]
        results = PixelChecker.check_pixels(screen, rules)
        assert results == [True, True]

    def test_check_pixels_mixed(self):
        screen = solid_screen(50, 60, 70)
        rules = [
            PixelRule.of(0.0, 0.0, (50, 60, 70)),  # match
            PixelRule.of(0.0, 0.0, (200, 200, 200)),  # mismatch
        ]
        results = PixelChecker.check_pixels(screen, rules)
        assert results == [True, False]

    def test_check_pixels_empty(self):
        screen = solid_screen(0, 0, 0)
        assert PixelChecker.check_pixels(screen, []) == []


class TestCheckSignatureAll:
    def _sig(self, rules: list[PixelRule]) -> PixelSignature:
        return PixelSignature(name='test_all', rules=rules, strategy=MatchStrategy.ALL)

    def test_all_match(self):
        screen = solid_screen(100, 100, 100)
        sig = self._sig(
            [PixelRule.of(0.0, 0.0, (100, 100, 100)), PixelRule.of(0.5, 0.5, (100, 100, 100))]
        )
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is True
        assert result.matched_count == 2

    def test_one_mismatch_fails_all(self):
        screen = solid_screen(100, 100, 100)
        sig = self._sig(
            [
                PixelRule.of(0.0, 0.0, (100, 100, 100)),  # pass
                PixelRule.of(0.0, 0.0, (200, 200, 200)),  # fail
            ]
        )
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is False

    def test_empty_rules_matches(self):
        screen = solid_screen(0, 0, 0)
        sig = self._sig([])
        result = PixelChecker.check_signature(screen, sig)
        # all() of empty is True
        assert result.matched is True
        assert result.matched_count == 0
        assert result.total_count == 0

    def test_with_details_populates_details(self):
        screen = solid_screen(100, 100, 100)
        sig = self._sig([PixelRule.of(0.0, 0.0, (100, 100, 100))])
        result = PixelChecker.check_signature(screen, sig, with_details=True)
        assert len(result.details) == 1
        assert isinstance(result.details[0], PixelDetail)

    def test_without_details_empty_tuple(self):
        screen = solid_screen(100, 100, 100)
        sig = self._sig([PixelRule.of(0.0, 0.0, (100, 100, 100))])
        result = PixelChecker.check_signature(screen, sig, with_details=False)
        assert result.details == ()

    def test_details_contain_actual_color(self):
        r, g, b = 55, 66, 77
        screen = solid_screen(r, g, b)
        sig = self._sig([PixelRule.of(0.0, 0.0, (r, g, b))])
        result = PixelChecker.check_signature(screen, sig, with_details=True)
        detail = result.details[0]
        assert detail.actual == Color(r=r, g=g, b=b)
        assert detail.matched is True
        assert detail.distance == pytest.approx(0.0)

    def test_early_exit_on_mismatch_without_details(self):
        """ALL 模式无详情时遇到第一个失败直接返回，不再检查后续规则。"""
        screen = solid_screen(0, 0, 0)
        # 第一条规则就失败
        sig = self._sig(
            [
                PixelRule.of(0.0, 0.0, (255, 255, 255)),  # fail
                PixelRule.of(0.0, 0.0, (0, 0, 0)),  # would pass, but never checked
            ]
        )
        result = PixelChecker.check_signature(screen, sig, with_details=False)
        assert result.matched is False
        # matched_count 为 0（第二条没机会匹配）
        assert result.matched_count == 0


class TestCheckSignatureAny:
    def _sig(self, rules: list[PixelRule]) -> PixelSignature:
        return PixelSignature(name='test_any', rules=rules, strategy=MatchStrategy.ANY)

    def test_first_rule_matches(self):
        screen = solid_screen(50, 50, 50)
        sig = self._sig(
            [
                PixelRule.of(0.0, 0.0, (50, 50, 50)),  # match
                PixelRule.of(0.0, 0.0, (200, 200, 200)),  # never reached
            ]
        )
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is True

    def test_second_rule_matches(self):
        screen = solid_screen(50, 50, 50)
        sig = self._sig(
            [
                PixelRule.of(0.0, 0.0, (200, 200, 200)),  # fail
                PixelRule.of(0.0, 0.0, (50, 50, 50)),  # match
            ]
        )
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is True

    def test_none_matches(self):
        screen = solid_screen(50, 50, 50)
        sig = self._sig(
            [
                PixelRule.of(0.0, 0.0, (200, 200, 200)),
                PixelRule.of(0.0, 0.0, (210, 210, 210)),
            ]
        )
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is False

    def test_empty_rules_not_matched(self):
        screen = solid_screen(0, 0, 0)
        sig = self._sig([])
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is False


class TestCheckSignatureCount:
    def _sig(self, rules: list[PixelRule], threshold: int) -> PixelSignature:
        return PixelSignature(
            name='test_count',
            rules=rules,
            strategy=MatchStrategy.COUNT,
            threshold=threshold,
        )

    def test_meets_threshold(self):
        screen = solid_screen(0, 0, 0)
        sig = self._sig(
            [
                PixelRule.of(0.0, 0.0, (0, 0, 0)),  # match
                PixelRule.of(0.0, 0.0, (0, 0, 0)),  # match
                PixelRule.of(0.0, 0.0, (255, 0, 0), tolerance=1),  # fail
            ],
            threshold=2,
        )
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is True

    def test_below_threshold(self):
        screen = solid_screen(0, 0, 0)
        sig = self._sig(
            [
                PixelRule.of(0.0, 0.0, (0, 0, 0)),  # match
                PixelRule.of(0.0, 0.0, (255, 0, 0), tolerance=1),  # fail
                PixelRule.of(0.0, 0.0, (255, 0, 0), tolerance=1),  # fail
            ],
            threshold=2,
        )
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is False

    def test_threshold_exactly_zero_always_true(self):
        screen = solid_screen(0, 0, 0)
        sig = self._sig([PixelRule.of(0.0, 0.0, (255, 0, 0), tolerance=1)], threshold=0)
        result = PixelChecker.check_signature(screen, sig)
        assert result.matched is True


class TestIdentify:
    # 100x100 screen: x=0.10 → col 10, y=0.10 → row 10
    def _make_screen_with_marker(
        self, marker_color: tuple[int, int, int] = (0, 0, 0)
    ) -> np.ndarray:
        screen = np.full((100, 100, 3), 100, dtype=np.uint8)
        screen[10, 10] = marker_color  # row=10, col=10
        return screen

    def test_identify_returns_first_match(self):
        screen = self._make_screen_with_marker((200, 0, 0))
        page_a = PixelSignature(name='a', rules=[PixelRule.of(0.10, 0.10, (200, 0, 0))])
        page_b = PixelSignature(name='b', rules=[PixelRule.of(0.10, 0.10, (200, 0, 0))])
        result = PixelChecker.identify(screen, [page_a, page_b])
        assert result is not None
        assert result.signature_name == 'a'  # returns first

    def test_identify_returns_none_if_no_match(self):
        screen = solid_screen(50, 50, 50)
        sig = PixelSignature(name='x', rules=[PixelRule.of(0.0, 0.0, (200, 200, 200))])
        assert PixelChecker.identify(screen, [sig]) is None

    def test_identify_empty_list(self):
        screen = solid_screen(0, 0, 0)
        assert PixelChecker.identify(screen, []) is None

    def test_identify_skips_unmatched(self):
        screen = self._make_screen_with_marker((99, 0, 0))
        page_a = PixelSignature(
            name='a', rules=[PixelRule.of(0.10, 0.10, (200, 0, 0))]
        )  # wrong color
        page_b = PixelSignature(name='b', rules=[PixelRule.of(0.10, 0.10, (99, 0, 0))])  # correct
        result = PixelChecker.identify(screen, [page_a, page_b])
        assert result is not None
        assert result.signature_name == 'b'

    def test_identify_all_returns_all_matches(self):
        screen = solid_screen(100, 100, 100)
        r1 = PixelRule.of(0.0, 0.0, (100, 100, 100))
        r2 = PixelRule.of(0.0, 0.0, (100, 100, 100))
        sig_a = PixelSignature(name='a', rules=[r1])
        sig_b = PixelSignature(name='b', rules=[r2])
        results = PixelChecker.identify_all(screen, [sig_a, sig_b])
        names = [r.signature_name for r in results]
        assert 'a' in names
        assert 'b' in names

    def test_identify_all_empty_on_no_match(self):
        screen = solid_screen(0, 0, 0)
        sig = PixelSignature(name='x', rules=[PixelRule.of(0.0, 0.0, (255, 255, 255))])
        assert PixelChecker.identify_all(screen, [sig]) == []


class TestClassifyColor:
    BLOOD_COLORS: ClassVar[dict[str, Color]] = {
        'green': Color.of(117, 162, 69),
        'yellow': Color.of(51, 184, 246),
        'red': Color.of(89, 58, 230),
    }

    def _screen_with_pixel(self, r: int, g: int, b: int) -> np.ndarray:
        s = np.zeros((10, 10, 3), dtype=np.uint8)
        s[5, 5] = [r, g, b]
        return s

    # _screen_with_pixel 使用 10x10 屏幕，s[5,5] 对应 x=0.5, y=0.5
    def test_classify_green(self):
        screen = self._screen_with_pixel(117, 162, 69)
        result = PixelChecker.classify_color(screen, 0.5, 0.5, self.BLOOD_COLORS)
        assert result == 'green'

    def test_classify_yellow(self):
        screen = self._screen_with_pixel(51, 184, 246)
        result = PixelChecker.classify_color(screen, 0.5, 0.5, self.BLOOD_COLORS)
        assert result == 'yellow'

    def test_classify_undefined_color_returns_none(self):
        screen = self._screen_with_pixel(128, 128, 128)
        result = PixelChecker.classify_color(screen, 0.5, 0.5, self.BLOOD_COLORS, tolerance=5.0)
        assert result is None

    def test_classify_nearest_within_tolerance(self):
        # Slightly off from green
        screen = self._screen_with_pixel(115, 160, 72)
        result = PixelChecker.classify_color(screen, 0.5, 0.5, self.BLOOD_COLORS, tolerance=30)
        assert result == 'green'

    def test_classify_empty_map(self):
        screen = self._screen_with_pixel(100, 100, 100)
        assert PixelChecker.classify_color(screen, 0.5, 0.5, {}) is None


class TestIntegration:
    """模拟真实页面识别流程。"""

    def test_page_identification(self):
        # 100x100 合成屏幕，两个页面特征点位于不同坐标
        # main_page: (0.50, 0.50) 和 (0.20, 0.30)
        # map_page:  (0.80, 0.10) 和 (0.90, 0.20)
        main_page_sig = PixelSignature(
            name='main_page',
            rules=[
                PixelRule.of(0.50, 0.50, (201, 129, 54)),
                PixelRule.of(0.20, 0.30, (47, 253, 226)),
            ],
        )
        map_page_sig = PixelSignature(
            name='map_page',
            rules=[
                PixelRule.of(0.80, 0.10, (255, 200, 100)),
                PixelRule.of(0.90, 0.20, (200, 230, 80)),
            ],
        )

        # 构建「主页」截图：在对应相对坐标写入特征颜色
        # col=50,row=50 和 col=20,row=30
        screen = np.zeros((100, 100, 3), dtype=np.uint8)
        screen[50, 50] = [201, 129, 54]
        screen[30, 20] = [47, 253, 226]

        result = PixelChecker.identify(screen, [main_page_sig, map_page_sig])
        assert result is not None
        assert result.signature_name == 'main_page'

    def test_signature_yaml_round_trip(self):
        original = PixelSignature(
            name='fight_prepare',
            strategy=MatchStrategy.COUNT,
            threshold=2,
            rules=[
                PixelRule.of(0.50, 0.50, (10, 20, 30), tolerance=25.0),
                PixelRule.of(0.60, 0.70, (40, 50, 60)),
            ],
        )
        restored = PixelSignature.from_dict(original.to_dict())
        assert restored.name == original.name
        assert restored.strategy == original.strategy
        assert restored.threshold == original.threshold
        assert len(restored.rules) == len(original.rules)
        assert restored.rules[0].tolerance == 25.0
