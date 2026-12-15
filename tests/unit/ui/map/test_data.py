"""地图标题、章节数据与面板索引。"""

from __future__ import annotations

from autowsgr.ui.map.data import (
    CHAPTER_MAP_COUNTS,
    CLICK_PANEL,
    MAP_DATABASE,
    PANEL_TO_INDEX,
    MapPanel,
    parse_map_title,
)


class TestParseMapTitle:
    def test_standard_format(self):
        info = parse_map_title('9-5南大洋群岛')
        assert info is not None
        assert info.chapter == 9
        assert info.map_num == 5
        assert info.name == '南大洋群岛'

    def test_with_slash(self):
        info = parse_map_title('9-5/南大洋群岛')
        assert info is not None
        assert info.chapter == 9
        assert info.map_num == 5
        assert info.name == '南大洋群岛'

    def test_with_spaces(self):
        info = parse_map_title('3 - 4 星洲海峡')
        assert info is not None
        assert info.chapter == 3
        assert info.map_num == 4
        # DB name takes precedence
        assert info.name == '星洲海峡'

    def test_numbers_only(self):
        info = parse_map_title('1-1')
        assert info is not None
        assert info.chapter == 1
        assert info.map_num == 1
        # 数据库中有 (1,1) → "母港附近海域"
        assert info.name == '母港附近海域'

    def test_numbers_only_unknown(self):
        """未在数据库中的编号保持空名称。"""
        info = parse_map_title('1-9')
        assert info is not None
        assert info.chapter == 1
        assert info.map_num == 9
        assert info.name == ''

    def test_with_full_width_slash(self):
        info = parse_map_title('5-3／马耳他附近海域')  # noqa: RUF001
        assert info is not None
        assert info.chapter == 5
        assert info.map_num == 3
        assert info.name == '马耳他附近海域'

    def test_em_dash(self):
        info = parse_map_title('7—2珊瑚海')
        assert info is not None
        assert info.chapter == 7
        assert info.map_num == 2

    def test_invalid_text(self):
        assert parse_map_title('无效文本') is None
        assert parse_map_title('') is None
        assert parse_map_title('abc') is None

    def test_raw_text_preserved(self):
        raw = '9-5/南大洋群岛'
        info = parse_map_title(raw)
        assert info is not None
        assert info.raw_text == raw

    # ── OCR 校正测试 ──

    def test_ocr_correction_951(self):
        """OCR 读出 "9-51南大洋群岛" → 应校正为 9-5 南大洋群岛。"""
        info = parse_map_title('9-51南大洋群岛')
        assert info is not None
        assert info.chapter == 9
        assert info.map_num == 5
        assert info.name == '南大洋群岛'

    def test_ocr_correction_911(self):
        """OCR 读出 "9-11地峡外海" → 应校正为 9-1 地峡外海。"""
        info = parse_map_title('9-11地峡外海')
        assert info is not None
        assert info.chapter == 9
        assert info.map_num == 1
        assert info.name == '地峡外海'

    def test_ocr_correction_uses_db_name(self):
        """OCR 校正后使用数据库名称。"""
        info = parse_map_title('9-51大洋群岛')
        assert info is not None
        assert info.chapter == 9
        assert info.map_num == 5
        # 使用数据库名称而非 OCR 残余
        assert info.name == '南大洋群岛'

    def test_single_digit_preferred(self):
        """单位数匹配优先于多位数 (如 "1-1" 不被拆成 "1-1")。"""
        info = parse_map_title('1-1母港附近海域')
        assert info is not None
        assert info.chapter == 1
        assert info.map_num == 1
        assert info.name == '母港附近海域'

    def test_ocr_correction_81(self):
        """OCR 读出 "8-11百慕大中心海域" → 应校正为 8-1。"""
        info = parse_map_title('8-11百慕大中心海域')
        assert info is not None
        assert info.chapter == 8
        assert info.map_num == 1
        assert info.name == '百慕大中心海域'


class TestMapDatabase:
    def test_all_chapters_present(self):
        """数据库包含 1-10 章。"""
        chapters = {ch for ch, _ in MAP_DATABASE}
        assert chapters == set(range(1, 11))

    def test_chapter_map_counts(self):
        """每章至少 1 张地图（早期章节 4+，新章节可能只有 1 张）。"""
        for ch in range(1, 11):
            assert ch in CHAPTER_MAP_COUNTS
            assert CHAPTER_MAP_COUNTS[ch] >= 1

    def test_known_maps(self):
        """抽检几个已知地图。"""
        assert MAP_DATABASE[(1, 1)] == '母港附近海域'
        assert MAP_DATABASE[(9, 5)] == '南大洋群岛'
        assert MAP_DATABASE[(5, 5)] == '直布罗陀要塞'
        assert MAP_DATABASE[(8, 5)] == '地峡海湾'

    def test_total_map_count(self):
        """总地图数量检查 (9章, 共 ~40+ 张)。"""
        assert len(MAP_DATABASE) >= 40


def test_parse_map_title_chapter_ten() -> None:
    """解析两位数章节号。"""
    result = parse_map_title('10-1极地海峡')
    assert result is not None
    assert result.chapter == 10
    assert result.map_num == 1
    assert result.name == '极地海峡'


def test_panel_to_index_is_bijection() -> None:
    """PANEL_TO_INDEX 应为每个 MapPanel 成员分配唯一且连续的索引。"""
    assert set(PANEL_TO_INDEX.keys()) == set(MapPanel)
    indices = list(PANEL_TO_INDEX.values())
    assert sorted(indices) == list(range(len(MapPanel)))
    assert len(set(indices)) == len(indices)


def test_click_panel_keys_match_map_panel() -> None:
    """CLICK_PANEL 的键应恰好覆盖所有 MapPanel 成员。"""
    assert set(CLICK_PANEL.keys()) == set(MapPanel)
