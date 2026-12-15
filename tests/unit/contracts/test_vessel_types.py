"""舰队契约的范围、稳定顺序以及识别代号校验。"""

import json
import subprocess
import sys

import pytest

from autowsgr.contracts import vessel_types as contract
from autowsgr.types import EnemyOnlyType, ShipType


def test_v2_export_is_stable() -> None:
    expected = {
        'aadg': '防驱',
        'ap': '补给',
        'asdg': '导驱',
        'av': '装母',
        'bb': '战列',
        'bbg': '导战',
        'bbv': '航战',
        'bc': '战巡',
        'bg': '防战',
        'bm': '重炮',
        'ca': '重巡',
        'cav': '航巡',
        'cbg': '大巡',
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
        'schema_version': 2,
        'source': 'autowsgr.types.ShipType',
        'ship_types': [{'code': code, 'label': label} for code, label in expected.items()],
    }
    for code, label in expected.items():
        ship = contract.FLEET_VESSEL_TYPE_BY_CODE[code]
        assert ship is ShipType[code.upper()]
        assert ship.value == label
        assert ship.code == code.upper()
        assert contract.ENEMY_VESSEL_LABELS[ship.code] == label
        assert contract.ENEMY_VESSEL_CODES[label] == ship.code


def test_library_with_schema_requires_the_complete_fleet_table() -> None:
    labels = {ship.code.lower(): ship.value for ship in contract.FLEET_VESSEL_TYPES}
    with pytest.raises(ValueError, match='缺少舰种对照表'):
        contract.validate_ship_library_types({'schema_version': 4})
    manifest = {'schema_version': 5, 'labels': {'ship_types': labels}}
    contract.validate_ship_library_types(manifest)
    del labels['bg']
    with pytest.raises(ValueError, match='不完整'):
        contract.validate_ship_library_types(manifest)


def test_enemy_extras_and_empty_slots_do_not_enter_fleets() -> None:
    extras = {'Elite': '旗舰', 'Fortress': '要塞', 'Port': '港口', 'Airfield': '机场', '?': '调谐'}
    assert {item.code: item.value for item in EnemyOnlyType} == extras
    assert all(item.name.isupper() for item in (*ShipType, *EnemyOnlyType))
    assert len(contract.ENEMY_VESSEL_LABELS) == 28
    assert len(contract.ENEMY_VESSEL_CODES) == 28
    for code, label in extras.items():
        assert contract.ENEMY_VESSEL_LABELS[code] == label
        assert contract.ENEMY_VESSEL_CODES[label] == code
        assert code.lower() not in contract.FLEET_VESSEL_TYPE_BY_CODE
    assert ShipType.OTHER not in contract.FLEET_VESSEL_TYPES
    for code in ('NO', 'NAP', 'AABG', 'NotDef', 'OTHER'):
        assert code not in contract.ENEMY_VESSEL_LABELS


def test_contract_exports_without_installed_packages() -> None:
    output = subprocess.check_output(
        [sys.executable, '-X', 'utf8', '-S', '-m', 'autowsgr.contracts.vessel_types'],
    )
    assert json.loads(output) == contract.fleet_vessel_type_contract()
