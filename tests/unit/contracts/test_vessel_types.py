"""舰队契约的范围、稳定顺序以及识别代号校验。"""

from unittest.mock import Mock

import pytest
from autowsgr_native.vessel_type import VesselType

from autowsgr.contracts import vessel_types as contract
from autowsgr.types import ShipType


def test_v1_export_is_stable() -> None:
    expected = {
        'aadg': '防驱',
        'ap': '补给',
        'asdg': '导驱',
        'av': '装母',
        'bb': '战列',
        'bbg': '导战',
        'bbv': '航战',
        'bc': '战巡',
        'bg': '大巡',
        'bm': '重炮',
        'ca': '重巡',
        'cav': '航巡',
        'cg': '防巡',
        'cl': '轻巡',
        'clt': '雷巡',
        'cv': '航母',
        'cvl': '轻母',
        'dd': '驱逐',
        'kp': '导巡',
        'sc': '炮潜',
        'ss': '潜艇',
        'ssg': '导潜',
    }
    assert contract.fleet_vessel_type_contract() == {
        'schema_version': 1,
        'source': 'autowsgr_native.vessel_type.VesselType',
        'ship_types': [{'code': code, 'label': label} for code, label in expected.items()],
    }
    for code, label in expected.items():
        entry = contract.fleet_vessel_type_from_code(code.upper())
        assert entry.native == VesselType.from_english(code.upper())
        assert entry.label == entry.native.as_chinese() == label


def test_enemy_types_exclude_empty_slots_and_ocr_only_types() -> None:
    assert len(contract.ENEMY_VESSEL_LABELS) == 27
    assert contract.ENEMY_VESSEL_LABELS['NotDef'] == '调谐'
    assert contract.ENEMY_VESSEL_LABELS['Airfield'] == '机场'
    assert 'NO' not in contract.ENEMY_VESSEL_LABELS
    assert 'AABG' not in contract.ENEMY_VESSEL_LABELS
    for code in ('NO', 'AABG', 'Airfield', 'Elite', 'NotDef', 'Port', 'Fortress'):
        with pytest.raises(ValueError, match='不支持的舰队舰种'):
            contract.fleet_vessel_type_from_code(code)


def test_class_attributes_do_not_determine_fleet_membership(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = Mock(spec=['补给', 'EXTRA', 'from_english'])
    provider.from_english.side_effect = VesselType.from_english
    monkeypatch.setattr(contract, 'VesselType', provider)
    assert contract._load_fleet_types() == contract.FLEET_VESSEL_TYPES


@pytest.mark.parametrize(('code', 'label'), [('AP', '补给'), ('BG', '大巡'), ('NO', '无')])
def test_missing_or_reassigned_code_fails_early(
    monkeypatch: pytest.MonkeyPatch, code: str, label: str
) -> None:
    lookup = Mock()
    wrong = Mock()
    wrong.as_english.return_value = 'BG'
    wrong.as_chinese.return_value = '防战'
    lookup.from_english.side_effect = lambda key: (
        (wrong if key == 'BG' else None) if key == code else VesselType.from_english(key)
    )
    monkeypatch.setattr(contract, 'VesselType', lookup)
    with pytest.raises(RuntimeError, match=f'{code} / {label}'):
        contract._load_fleet_types()


@pytest.mark.parametrize(
    'entries',
    [
        (),
        (('BG', ShipType.CBG), ('BG', ShipType.BG)),
        (('AP', ShipType.NAP), ('EXTRA', ShipType.NAP)),
        (('NO', ShipType.CV),),
    ],
)
def test_invalid_fleet_table_fails_early(
    monkeypatch: pytest.MonkeyPatch, entries: tuple[tuple[str, ShipType], ...]
) -> None:
    monkeypatch.setattr(contract, '_FLEET', entries)
    with pytest.raises(RuntimeError, match='舰队'):
        contract._load_fleet_types()
