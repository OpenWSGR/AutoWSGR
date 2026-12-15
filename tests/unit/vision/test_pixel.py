"""像素规则、签名与匹配结果。"""

from __future__ import annotations

import pytest

from autowsgr.vision import (
    Color,
    MatchStrategy,
    PixelDetail,
    PixelMatchResult,
    PixelRule,
    PixelSignature,
)
from autowsgr.vision.pixel import CompositePixelSignature


class TestColor:
    def test_of_creates_rgb_color(self):
        c = Color.of(10, 20, 30)
        assert c.r == 10
        assert c.g == 20
        assert c.b == 30

    def test_from_rgb(self):
        c = Color.from_rgb(r=10, g=20, b=30)
        assert c.r == 10
        assert c.g == 20
        assert c.b == 30

    def test_from_bgr_tuple(self):
        c = Color.from_bgr_tuple((1, 2, 3))
        assert c == Color(r=3, g=2, b=1)

    def test_from_rgb_tuple(self):
        c = Color.from_rgb_tuple((10, 20, 30))
        assert c.r == 10
        assert c.g == 20
        assert c.b == 30

    def test_distance_same_color_is_zero(self):
        c = Color.of(100, 100, 100)
        assert c.distance(c) == pytest.approx(0.0)

    def test_distance_known_value(self):
        a = Color.of(0, 0, 0)
        b = Color.of(3, 4, 0)
        assert a.distance(b) == pytest.approx(5.0)

    def test_near_within_tolerance(self):
        a = Color.of(100, 150, 200)
        b = Color.of(105, 145, 192)
        dist = a.distance(b)
        assert a.near(b, tolerance=dist + 1)
        assert not a.near(b, tolerance=dist - 1)

    def test_near_default_tolerance_30(self):
        a = Color.of(100, 100, 100)
        b = Color.of(120, 110, 95)
        assert a.near(b)  # distance ≈ 22.9 < 30

    def test_as_rgb_tuple(self):
        c = Color.of(5, 10, 15)
        assert c.as_rgb_tuple() == (5, 10, 15)

    def test_as_bgr_tuple(self):
        c = Color.of(5, 10, 15)
        assert c.as_bgr_tuple() == (15, 10, 5)

    def test_repr(self):
        c = Color(r=3, g=2, b=1)
        assert 'Color' in repr(c)

    def test_immutable(self):
        c = Color.of(10, 20, 30)
        with pytest.raises((AttributeError, TypeError)):
            c.r = 99  # ty: ignore[invalid-assignment]  # 验证不可变性


class TestPixelRule:
    def test_basic_construction(self):
        r = PixelRule(x=70, y=485, color=Color.of(201, 129, 54))
        assert r.x == 70
        assert r.y == 485

    def test_of_convenience(self):
        r = PixelRule.of(10, 20, (50, 60, 70))
        assert r.color == Color(r=50, g=60, b=70)
        assert r.tolerance == 30.0

    def test_of_custom_tolerance(self):
        r = PixelRule.of(0, 0, (0, 0, 0), tolerance=15.0)
        assert r.tolerance == 15.0

    def test_from_dict_list_color(self):
        d = {'x': 10, 'y': 20, 'color': [50, 60, 70]}
        r = PixelRule.from_dict(d)
        assert r.x == 10
        assert r.color.r == 50

    def test_from_dict_with_tolerance(self):
        d = {'x': 5, 'y': 5, 'color': [10, 20, 30], 'tolerance': 40.0}
        r = PixelRule.from_dict(d)
        assert r.tolerance == 40.0

    def test_from_dict_dict_color(self):
        d = {'x': 0, 'y': 0, 'color': {'r': 3, 'g': 2, 'b': 1}}
        r = PixelRule.from_dict(d)
        assert r.color == Color(r=3, g=2, b=1)

    def test_from_dict_invalid_color_raises(self):
        with pytest.raises(TypeError, match='无法解析颜色'):
            PixelRule.from_dict({'x': 0, 'y': 0, 'color': 'bad'})

    def test_to_dict_round_trip(self):
        original = PixelRule.of(0.50, 0.85, (201, 129, 54), tolerance=25.0)
        d = original.to_dict()
        restored = PixelRule.from_dict(d)
        assert original == restored

    def test_immutable(self):
        r = PixelRule.of(0.0, 0.0, (0, 0, 0))
        with pytest.raises((AttributeError, TypeError)):
            r.x = 99  # ty: ignore[invalid-assignment]  # 验证不可变性


class TestMatchStrategy:
    def test_values(self):
        assert MatchStrategy.ALL.value == 'all'
        assert MatchStrategy.ANY.value == 'any'
        assert MatchStrategy.COUNT.value == 'count'

    def test_from_string(self):
        assert MatchStrategy('all') is MatchStrategy.ALL
        assert MatchStrategy('any') is MatchStrategy.ANY
        assert MatchStrategy('count') is MatchStrategy.COUNT


class TestPixelSignature:
    def _two_rules(self) -> list[PixelRule]:
        return [
            PixelRule.of(0.10, 0.20, (50, 60, 70)),
            PixelRule.of(0.30, 0.40, (80, 90, 100)),
        ]

    def test_list_rules_normalised_to_tuple(self):
        sig = PixelSignature(name='test', rules=self._two_rules())
        assert isinstance(sig.rules, tuple)

    def test_len(self):
        sig = PixelSignature(name='test', rules=self._two_rules())
        assert len(sig) == 2

    def test_default_strategy_all(self):
        sig = PixelSignature(name='test', rules=self._two_rules())
        assert sig.strategy == MatchStrategy.ALL

    def test_from_dict_minimal(self):
        d = {
            'name': 'main_page',
            'rules': [
                {'x': 0.10, 'y': 0.20, 'color': [50, 60, 70]},
            ],
        }
        sig = PixelSignature.from_dict(d)
        assert sig.name == 'main_page'
        assert len(sig) == 1
        assert sig.strategy == MatchStrategy.ALL

    def test_from_dict_with_strategy(self):
        d = {
            'name': 'any_page',
            'strategy': 'any',
            'rules': [{'x': 0.0, 'y': 0.0, 'color': [0, 0, 0]}],
        }
        sig = PixelSignature.from_dict(d)
        assert sig.strategy == MatchStrategy.ANY

    def test_from_dict_with_threshold(self):
        d = {
            'name': 'count_sig',
            'strategy': 'count',
            'threshold': 2,
            'rules': [
                {'x': 0.0, 'y': 0.0, 'color': [0, 0, 0]},
                {'x': 0.1, 'y': 0.0, 'color': [1, 1, 1]},
                {'x': 0.2, 'y': 0.0, 'color': [2, 2, 2]},
            ],
        }
        sig = PixelSignature.from_dict(d)
        assert sig.threshold == 2

    def test_to_dict_round_trip(self):
        rules = self._two_rules()
        sig = PixelSignature(name='pg', rules=rules, strategy=MatchStrategy.ANY)
        d = sig.to_dict()
        restored = PixelSignature.from_dict(d)
        assert restored.name == sig.name
        assert len(restored.rules) == len(sig.rules)
        assert restored.strategy == sig.strategy


class TestPixelMatchResult:
    def test_bool_true(self):
        r = PixelMatchResult(matched=True, signature_name='x', matched_count=3, total_count=3)
        assert bool(r) is True

    def test_bool_false(self):
        r = PixelMatchResult(matched=False, signature_name='x', matched_count=0, total_count=3)
        assert bool(r) is False

    def test_ratio_full_match(self):
        r = PixelMatchResult(matched=True, signature_name='x', matched_count=3, total_count=3)
        assert r.ratio == pytest.approx(1.0)

    def test_ratio_partial(self):
        r = PixelMatchResult(matched=False, signature_name='x', matched_count=1, total_count=4)
        assert r.ratio == pytest.approx(0.25)

    def test_ratio_zero_rules(self):
        r = PixelMatchResult(matched=False, signature_name='x', matched_count=0, total_count=0)
        assert r.ratio == pytest.approx(0.0)


class TestCompositePixelSignature:
    """CompositePixelSignature 构造、转换与长度。"""

    def test_constructor_list_to_tuple(self) -> None:
        sigs = [PixelSignature(name='a', rules=[PixelRule.of(0.1, 0.2, (1, 2, 3))])]
        comp = CompositePixelSignature(name='comp', signatures=sigs)
        assert isinstance(comp.signatures, tuple)
        assert comp.signatures == tuple(sigs)

    def test_len(self) -> None:
        comp = CompositePixelSignature(
            name='comp',
            signatures=[
                PixelSignature(name='a', rules=[PixelRule.of(0.1, 0.2, (1, 2, 3))]),
                PixelSignature(
                    name='b',
                    rules=[
                        PixelRule.of(0.3, 0.4, (4, 5, 6)),
                        PixelRule.of(0.5, 0.6, (7, 8, 9)),
                    ],
                ),
            ],
        )
        assert len(comp) == 3

    def test_len_empty(self) -> None:
        comp = CompositePixelSignature(name='empty', signatures=())
        assert len(comp) == 0

    def test_any_of(self) -> None:
        a = PixelSignature(name='a', rules=[PixelRule.of(0.1, 0.2, (1, 2, 3))])
        b = PixelSignature(name='b', rules=[PixelRule.of(0.3, 0.4, (4, 5, 6))])
        comp = CompositePixelSignature.any_of('either', a, b)
        assert comp.name == 'either'
        assert comp.signatures == (a, b)
        assert len(comp) == 2

    def test_frozen(self) -> None:
        comp = CompositePixelSignature(name='test', signatures=())
        with pytest.raises(AttributeError):
            comp.name = 'changed'  # ty: ignore[invalid-assignment]  # 验证不可变性


class TestPixelDetail:
    """PixelDetail 纯数据类。"""

    def test_attributes(self) -> None:
        rule = PixelRule.of(0.1, 0.2, (1, 2, 3))
        actual = Color(4, 5, 6)
        detail = PixelDetail(rule=rule, actual=actual, distance=5.0, matched=True)
        assert detail.rule == rule
        assert detail.actual == actual
        assert detail.distance == 5.0
        assert detail.matched is True

    def test_frozen(self) -> None:
        detail = PixelDetail(
            rule=PixelRule.of(0.0, 0.0, (0, 0, 0)),
            actual=Color(0, 0, 0),
            distance=0.0,
            matched=False,
        )
        with pytest.raises(AttributeError):
            detail.matched = True  # ty: ignore[invalid-assignment]  # 验证不可变性


def test_bgr_channel_order() -> None:
    assert Color.from_bgr(3, 2, 1) == Color.of(1, 2, 3)
