"""从主仓舰种枚举导出编队、规则和节点共用的字典。"""

from __future__ import annotations

import json
import sys
from types import MappingProxyType
from typing import TYPE_CHECKING

from autowsgr.types import EnemyOnlyType, ShipType


if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


CONTRACT_SCHEMA_VERSION = 2

FLEET_VESSEL_TYPES = tuple(
    sorted((ship for ship in ShipType if ship is not ShipType.OTHER), key=lambda ship: ship.code)
)
"""玩家舰种按百科缩写排序，不受敌舰识别模板覆盖范围影响。"""

FLEET_VESSEL_TYPE_BY_CODE: Mapping[str, ShipType] = MappingProxyType(
    {ship.code.lower(): ship for ship in FLEET_VESSEL_TYPES},
)
FLEET_RECOGNITION_CODES = tuple(ship.code for ship in FLEET_VESSEL_TYPES)

_ALL_VESSELS = (*FLEET_VESSEL_TYPES, *EnemyOnlyType)
ENEMY_VESSEL_LABELS: Mapping[str, str] = MappingProxyType(
    {ship.code: ship.value for ship in _ALL_VESSELS},
)
"""敌方编成可含玩家舰种和敌方专属项，空槽 NO 不计入。"""
ENEMY_VESSEL_CODES: Mapping[str, str] = MappingProxyType(
    {ship.value: ship.code for ship in _ALL_VESSELS},
)

if len(ENEMY_VESSEL_LABELS) != len(_ALL_VESSELS) or len(ENEMY_VESSEL_CODES) != len(_ALL_VESSELS):
    raise ValueError('玩家舰种和敌方专属项的缩写、简称必须分别唯一')


def validate_destroy_filter(ship_types: Sequence[ShipType] | None) -> None:
    """解装和保留列表都只能指定解装页有筛选按钮的舰种。"""
    for ship_type in ship_types or ():
        _ = ship_type.relative_position_in_destroy


def validate_ship_library_types(manifest: Mapping[str, object]) -> None:
    """先核对资料库声明的舰种，避免把旧版的大巡 bg 静默当作防战。"""
    labels = manifest.get('labels')
    if labels is None and 'schema_version' not in manifest:
        # 独立的精简船卡清单只有 ships，直接使用主仓代码。
        return
    declared = labels.get('ship_types') if isinstance(labels, dict) else None
    if not isinstance(declared, dict) or not declared:
        raise ValueError('舰船资料库缺少舰种对照表，请更新资料库')
    for code, label in declared.items():
        ship = FLEET_VESSEL_TYPE_BY_CODE.get(code)
        if ship is None or ship.value != label:
            raise ValueError(f'舰船资料库的舰种 {code} / {label} 与后端不一致，请更新资料库')
    if declared.keys() != FLEET_VESSEL_TYPE_BY_CODE.keys():
        raise ValueError('舰船资料库的舰种对照表不完整，请更新资料库')


def fleet_vessel_type_contract() -> dict[str, object]:
    """返回供 GUI 生成代码使用的版本化 JSON 契约。"""
    return {
        'schema_version': CONTRACT_SCHEMA_VERSION,
        'source': 'autowsgr.types.ShipType',
        'ship_types': [
            {'code': item.code.lower(), 'label': item.value} for item in FLEET_VESSEL_TYPES
        ],
    }


def main() -> None:
    """向标准输出写出 JSON 契约。"""
    sys.stdout.write(f'{json.dumps(fleet_vessel_type_contract(), ensure_ascii=False)}\n')


if __name__ == '__main__':
    main()
