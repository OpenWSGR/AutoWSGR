"""坐标读取、节点查询和活动入口解析。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from autowsgr.combat.node_fusion.coordinates import (
    MapNodeData,
    NodePosition,
    _resolve_event_map_path,
)


if TYPE_CHECKING:
    from pathlib import Path


class TestResolveEventMapPath:
    """_resolve_event_map_path 中文命名 glob 测试 (自包含, 不依赖真实数据)。"""

    @pytest.fixture
    def event_root(self, tmp_path: Path) -> Path:
        """构造含中文命名地图文件的临时活动目录。"""
        d = tmp_path / '20260730'
        d.mkdir()
        yaml_body = 'A:\n  position: [0.1, 0.2]\n  next: []\n'
        (d / '激斗漩涡-Ex-1-α.yaml').write_text(yaml_body, encoding='utf-8')
        (d / '激斗漩涡-Ex-1-β.yaml').write_text(yaml_body, encoding='utf-8')
        (d / '激斗漩涡H-Ex-1-α.yaml').write_text(yaml_body, encoding='utf-8')
        (d / '激斗漩涡H-Ex-1-β.yaml').write_text(yaml_body, encoding='utf-8')
        return tmp_path

    def test_hard_alpha(self, event_root: Path) -> None:
        path = _resolve_event_map_path(event_root, '20260730', 'H', 1, 'a')
        assert path is not None
        assert path.name == '激斗漩涡H-Ex-1-α.yaml'

    def test_easy_alpha_excludes_hard(self, event_root: Path) -> None:
        """E 章 glob 须排除文件名含 H-Ex 的困难文件。"""
        path = _resolve_event_map_path(event_root, '20260730', 'E', 1, 'a')
        assert path is not None
        assert path.name == '激斗漩涡-Ex-1-α.yaml'

    def test_beta(self, event_root: Path) -> None:
        path = _resolve_event_map_path(event_root, '20260730', 'H', 1, 'b')
        assert path is not None
        assert path.name == '激斗漩涡H-Ex-1-β.yaml'

    def test_missing_returns_none(self, event_root: Path) -> None:
        assert _resolve_event_map_path(event_root, '20260730', 'H', 99, 'a') is None

    def test_no_entrance_legacy_naming(self, event_root: Path) -> None:
        """entrance=None 走旧命名 {chapter}-{map}.yaml。"""
        (event_root / '20260730' / 'H-1.yaml').write_text(
            'A:\n  position: [0.1, 0.2]\n  next: []\n',
            encoding='utf-8',
        )
        path = _resolve_event_map_path(event_root, '20260730', 'H', 1, None)
        assert path is not None
        assert path.name == 'H-1.yaml'


class TestLoadEvent:
    """MapNodeData.load_event 集成测试 (加载真实包数据文件)。"""

    def test_load_real_hard_alpha(self):
        """加载真实激斗漩涡 H1 α 地图文件。"""
        data = MapNodeData.load_event('20260730', 'H', 1, 'a')
        assert data is not None
        assert 'A' in data
        # 入口节点 α 已映射为起始点 '0' (不再以 α 命名)
        assert '0' in data
        assert 'α' not in data

    def test_entrance_remapped_to_zero(self):
        """活动入口节点 α/β 映射为 '0', 且 '0' 的 next 指向真实节点。"""
        data = MapNodeData.load_event('20260730', 'H', 1, 'a')
        assert data is not None
        start = data.get('0')
        assert start is not None
        assert len(start.next_nodes) > 0  # α → [A, B, C]

    def test_load_real_easy_alpha(self):
        """加载真实激斗漩涡 E1 α 地图文件。"""
        data = MapNodeData.load_event('20260730', 'E', 1, 'a')
        assert data is not None
        assert 'A' in data

    def test_missing_returns_none(self):
        assert MapNodeData.load_event('20260730', 'H', 99, 'a') is None


class TestParse:
    """MapNodeData._parse 对新格式 YAML 的严格解析。"""

    def test_dual_entrance_file_is_rejected(self):
        """数据规范要求 α/β 入口按入口拆分为单独文件；混在一个文件里直接拒绝。"""
        raw = {
            'α': {'position': [0.1, 0.2], 'next': ['A']},
            'β': {'position': [0.9, 0.2], 'next': ['B']},
        }
        with pytest.raises(ValueError, match='Duplicate map node'):
            MapNodeData._parse(raw)

    def test_malformed_position_is_skipped_with_warning(self):
        raw = {
            'A': {'position': [0.1], 'next': ['B']},  # 长度不足
            'B': {'position': 'bad', 'next': []},  # 非列表
            'C': {'position': [0.5, 0.5], 'next': ['B']},  # 正常
        }
        data = MapNodeData._parse(raw)
        assert list(data.node_names) == ['C']

    def test_invalid_next_falls_back_to_empty_list(self):
        raw = {
            'A': {'position': [0.5, 0.5], 'next': None},  # YAML 空值
            'B': {'position': [0.5, 0.6], 'next': 'ABC'},  # 字符串不得逐字符拆分
        }
        data = MapNodeData._parse(raw)
        for name in ('A', 'B'):
            node = data.get(name)
            assert node is not None
            assert node.next_nodes == []


class TestNodePosition:
    """NodePosition 数据类测试。"""

    def test_defaults(self) -> None:
        pos = NodePosition(name='A', x=0.5, y=0.5)
        assert pos.name == 'A'
        assert pos.x == 0.5
        assert pos.y == 0.5
        assert pos.next_nodes == []

    def test_with_next_nodes(self) -> None:
        pos = NodePosition(name='A', x=0.1, y=0.2, next_nodes=['B', 'C'])
        assert pos.next_nodes == ['B', 'C']


class TestMapNodeData:
    """MapNodeData 解析与查询测试。"""

    def test_parse_standard_format(self) -> None:
        raw = {
            '0': {'position': [0.1, 0.2], 'next': ['A']},
            'A': {'position': [0.3, 0.4], 'next': ['B']},
            'B': {'position': [0.5, 0.6], 'next': []},
        }
        data = MapNodeData._parse(raw)
        assert len(data) == 3
        assert 'A' in data
        assert data.get('A') == NodePosition(name='A', x=0.3, y=0.4, next_nodes=['B'])

    def test_node_names_excludes_zero(self) -> None:
        raw = {
            '0': {'position': [0.0, 0.0], 'next': ['A']},
            'A': {'position': [0.1, 0.1], 'next': []},
        }
        data = MapNodeData._parse(raw)
        assert data.node_names == ['A']

    def test_contains(self) -> None:
        data = MapNodeData._parse({'A': {'position': [0.1, 0.2], 'next': []}})
        assert 'A' in data
        assert 'Z' not in data

    def test_get_missing_returns_none(self) -> None:
        data = MapNodeData._parse({})
        assert data.get('X') is None

    def test_parse_ignores_invalid_value(self) -> None:
        raw = {'A': 'invalid'}
        data = MapNodeData._parse(raw)
        assert 'A' not in data
