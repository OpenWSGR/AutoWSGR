"""随包图鉴、反查与掉落专用规则。"""

import json
from pathlib import Path

import pytest

from autowsgr.constants import (
    SHIPNAME_GROUPS,
    SHIPNAMES,
    get_ship_name_group_id,
    get_ship_name_group_ids,
    get_ship_name_variants,
    normalize_ship_name,
    set_ship_name_aliases,
    ship_name_identity,
)
from autowsgr.constants import ship_metadata as metadata
from autowsgr.constants.ship_metadata import (
    get_ship_metadata,
    is_drop_name,
    is_ship_name,
    resolve_drop_name,
)
from autowsgr.types import ShipType
from autowsgr.vision import ocr
from autowsgr.vision.ocr_rules import set_user_ship_name_aliases


def test_packaged_roster_and_explicit_links() -> None:
    cards = []
    for group, names in SHIPNAME_GROUPS.items():
        if group == 'Other':
            assert len(names) == 10
            assert not any(is_ship_name(n) or is_drop_name(n) for n in names)
            continue
        card = get_ship_metadata(int(group.removeprefix('No.')))
        assert card
        assert card.name == names[0]
        assert ShipType[card.ship_type] is not ShipType.OTHER
        for name in names:
            assert group in get_ship_name_group_ids(name)
        cards.append(card)

    assert len(cards) == 912
    assert get_ship_metadata(8038) is None
    assert {c.number for c in cards if c.base_id is None} == {8007, 8009, 8111, 8116}
    bases = {c.number: c for c in cards if c.number == c.base_id}
    assert len(bases) == 662
    assert all(n in bases for n in range(652, 665))
    refits = [(bases[c.base_id], c) for c in cards if c.base_id and c.number != c.base_id]
    assert len(refits) == 246
    assert sum(base.ship_type != refit.ship_type for base, refit in refits) == 28
    assert sum(base.name != refit.name for base, refit in refits) == 8


def test_new_submarines_match_exactly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, '_ship_name_match_confidence', 0.65)
    for name in ('S-189', 'U-10'):
        assert ocr._fuzzy_match(name, SHIPNAMES) == name
        assert resolve_drop_name(name, 'SS') == name


def test_ambiguous_name_does_not_select_last_card() -> None:
    assert get_ship_name_group_ids('无比') == ('No.331', 'No.661')
    assert get_ship_name_group_id('无比') is None
    assert get_ship_name_group_id('岛风') is None
    assert ship_name_identity('无比') != ship_name_identity('岛风')
    assert ship_name_identity('未知甲') != ship_name_identity('未知乙')
    assert get_ship_name_group_ids('') == ()


@pytest.mark.parametrize('number', [78, 226, 480, 602, 630])
def test_refit_does_not_replace_original_group(number: int) -> None:
    group = f'No.{number}'
    name = SHIPNAME_GROUPS[group][0]
    assert get_ship_name_group_ids(name) == (group, f'No.{number + 1000}')
    assert get_ship_name_group_id(name) == group
    assert ship_name_identity(name + '·改') == group


def test_reviewed_names_and_user_aliases_stay_separate() -> None:
    for group in ('No.273', 'No.1273'):
        assert SHIPNAME_GROUPS[group] == ['赛尔弗里吉', '塞尔弗里奇']
    assert ship_name_identity('塞尔弗里奇') == ship_name_identity('赛尔弗里吉')
    assert resolve_drop_name('塞尔弗里奇', 'DD') == '赛尔弗里吉'
    try:
        set_ship_name_aliases({'无比': '岚'})
        assert get_ship_name_group_ids('无比') == ('No.331', 'No.661')
        aliases = {'萍': '岚', '别名': '长跑训练', '豹': '龙田', '柚': '不存在的舰名'}
        assert set_user_ship_name_aliases(aliases) == 1
        assert get_ship_name_variants('岚') == ['岚', '萍']
        assert ship_name_identity('萍') == ship_name_identity('岚')
        assert is_drop_name(normalize_ship_name('萍') or '')
        assert not is_ship_name('萍')
        assert resolve_drop_name('萍', 'DD') is None
    finally:
        set_user_ship_name_aliases({})
    assert '萍' not in SHIPNAMES


def test_user_aliases_for_ambiguous_targets_preserve_text_not_card_numbers() -> None:
    targets = [
        name
        for name in SHIPNAMES
        if get_ship_name_group_ids(name) and get_ship_name_group_id(name) is None
    ]
    aliases = {f'自定义{name}': name for name in targets}
    assert len(aliases) == 23
    try:
        assert set_user_ship_name_aliases(aliases) == len(aliases)
        for alias, name in aliases.items():
            assert alias in SHIPNAMES
            assert get_ship_name_variants(name) == [name, alias]
            assert get_ship_name_group_ids(alias) == get_ship_name_group_ids(name)
            assert get_ship_name_group_id(alias) is None
            assert ship_name_identity(alias) == ship_name_identity(name) == name
            assert ocr._fuzzy_match(alias, SHIPNAMES) == name
            assert not is_drop_name(name)
            assert resolve_drop_name(alias, 'DD') is None
        assert SHIPNAME_GROUPS['No.331'] == SHIPNAME_GROUPS['No.661'] == ['无比']
    finally:
        set_user_ship_name_aliases({})
    assert aliases.keys().isdisjoint(SHIPNAMES)


def test_unreviewed_aliases_cannot_enter_drop_or_global_pool() -> None:
    candidates = metadata._ALIAS_CANDIDATES
    assert len(candidates) >= 117
    assert set(candidates.values()).intersection(SHIPNAMES) == {'豹', '鹰'}
    for number, name in candidates.items():
        card = get_ship_metadata(int(number))
        assert card
        assert not is_drop_name(name)
        expected = '敷波' if number == '73' else None
        assert resolve_drop_name(name, card.ship_type) == expected


@pytest.mark.parametrize(
    ('name', 'code'),
    [
        ('无比', 'BC'),
        ('岛风', 'DD'),
        ('拉菲', 'DD'),
        ('虎', 'CL'),
        ('虎', 'DD'),
        ('提尔比茨', 'BB'),
        ('戈本', 'BC'),
        ('豹', 'DD'),
        ('鹰', 'SS'),
    ],
)
def test_ship_names_unsafe_for_name_only_events(name: str, code: str) -> None:
    assert is_ship_name(name)
    assert not is_drop_name(name)
    assert resolve_drop_name(name, code) is None


def test_strict_drop_requires_base_form_and_exact_type() -> None:
    assert get_ship_metadata(1097) == (1097, '长春', 'ASDG', 97)
    assert get_ship_metadata(1602) == (1602, '密西西比', 'BG', 602)
    assert is_drop_name('长春')
    assert resolve_drop_name('长春', 'ASDG') is None
    assert resolve_drop_name('密西西比', 'BB') == '密西西比'
    assert resolve_drop_name('密西西比', 'BG') is None
    assert resolve_drop_name('格罗兹尼', 'KP') == '格罗兹尼'
    assert resolve_drop_name('格罗兹尼', 'CG') is None
    assert resolve_drop_name('空想', 'DD') == '空想'
    for code in ('dd', '驱逐舰', 'CV', '', 'OTHER', 'Elite'):
        assert resolve_drop_name('空想', code) is None
        assert resolve_drop_name('柿', code) is None
    for name in ('', '空想·改', ' 空想', '空想！', '长跑训练', '核心'):
        assert resolve_drop_name(name, 'DD') is None


def test_unavailable_metadata_disables_drops_without_losing_names(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / 'missing.json'
    ships, aliases = metadata._load_metadata(path)
    monkeypatch.setattr(metadata, '_SHIPS', ships)
    monkeypatch.setattr(metadata, '_ALIAS_CANDIDATES', aliases)
    assert is_ship_name('空想')
    assert get_ship_name_group_id('空想') is None
    assert not is_drop_name('空想')
    assert resolve_drop_name('柿', 'DD') is None
    assert resolve_drop_name('U-10', 'SS') is None


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        ('"schema":1', '"schema":2'),
        ('"schema":1', '"schema":2,"schema":1'),
        ('"2":"魟"', '"2":"甲","2":"魟"'),
        ('"2":"魟"', '"2":" "'),
        ('"2":"魟"', '"2":"A"'),
        ('[99,"空想","DD",99],', ''),
        ('[99,"空想","DD",99]', '[99,"空想","DD",99],[99,"空想","DD",99]'),
        ('[99,"空想","DD",99]', '[99,"空想","OTHER",99]'),
        ('[99,"空想","DD",99]', '[99,"敷波","DD",99]'),
        ('[1099,"空想","DD",99]', '[1099,"空想","DD",73]'),
        ('"42":"豹",', ''),
        ('"72":"柚"', '"1072":"柚"'),
        ('"72":"柚"', '"72":"柿"'),
        ('"ships":', ''),
    ],
)
def test_invalid_metadata_is_not_partially_trusted(tmp_path: Path, old: str, new: str) -> None:
    original = (metadata._DATA / 'ship_metadata.json').read_text(encoding='utf-8')
    assert old in original
    path = tmp_path / 'damaged.json'
    path.write_text(original.replace(old, new), encoding='utf-8')
    assert metadata._load_metadata(path) == ({}, {})


def test_too_deep_metadata(tmp_path: Path) -> None:
    path = tmp_path / 'ship_metadata.json'
    path.write_text('[' * 50_000 + ']' * 50_000, encoding='utf-8')
    assert metadata._load_metadata(path) == ({}, {})


def test_alias_candidates_can_grow_but_not_shrink_below_reviewed_minimum(tmp_path: Path) -> None:
    path = tmp_path / 'ship_metadata.json'
    original = (metadata._DATA / 'ship_metadata.json').read_text(encoding='utf-8')
    data = json.loads(original)
    candidates = data['alias_candidates']
    candidates['191'] = '甲'
    path.write_text(json.dumps(data), encoding='utf-8')
    assert metadata._load_metadata(path)[1]['191'] == '甲'
    del candidates['2']
    while len(candidates) > 116:
        candidates.popitem()
    path.write_text(json.dumps(data), encoding='utf-8')
    assert metadata._load_metadata(path) == ({}, {})
