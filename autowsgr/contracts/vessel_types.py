"""AutoWSGR 支持的舰种、识别代号和舰队 API 契约。"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from autowsgr_native.vessel_type import VesselType

from autowsgr.types import ShipType


if TYPE_CHECKING:
    from collections.abc import Mapping


CONTRACT_SCHEMA_VERSION = 1

# 左侧是已发布的识别代号。右侧是旧计划和 OCR 使用的领域枚举。
# 增加 Native 枚举或 Wiki 条目不会自动扩大舰队 API 的可选范围。
_FLEET: tuple[tuple[str, ShipType], ...] = (
    ('AADG', ShipType.AADG),
    ('AP', ShipType.NAP),
    ('ASDG', ShipType.ASDG),
    ('AV', ShipType.AV),
    ('BB', ShipType.BB),
    ('BBG', ShipType.BG),
    ('BBV', ShipType.BBV),
    ('BC', ShipType.BC),
    ('BG', ShipType.CBG),
    ('BM', ShipType.BM),
    ('CA', ShipType.CA),
    ('CAV', ShipType.CAV),
    ('CG', ShipType.CG),
    ('CL', ShipType.CL),
    ('CLT', ShipType.CLT),
    ('CV', ShipType.CV),
    ('CVL', ShipType.CVL),
    ('DD', ShipType.DD),
    ('KP', ShipType.KP),
    ('SC', ShipType.SC),
    ('SS', ShipType.SS),
    ('SSG', ShipType.SSG),
)
_ENEMY_ONLY = (
    ('Airfield', '机场'),
    ('Elite', '旗舰'),
    ('Fortress', '要塞'),
    ('NotDef', '调谐'),
    ('Port', '港口'),
)


@dataclass(frozen=True, slots=True)
class FleetVesselType:
    """一个可用于舰队规则的舰种。"""

    code: str
    label: str
    native: VesselType


def _load_fleet_types() -> tuple[FleetVesselType, ...]:
    fleet = tuple((code, ship.value) for code, ship in _FLEET)
    entries = (*fleet, *_ENEMY_ONLY, ('NO', '无'))
    codes = {code.lower() for code, _ in entries}
    labels = {label for _, label in entries}
    if not fleet or len(codes) != len(entries) or len(labels) != len(entries):
        raise RuntimeError('舰队舰种表为空或有重复项')

    native_types: dict[str, VesselType] = {}
    errors = []
    for code, label in entries:
        native = VesselType.from_english(code)
        if native is None or native.as_english() != code or native.as_chinese() != label:
            actual = '缺失' if native is None else f'{native.as_english()} / {native.as_chinese()}'
            errors.append(f'预期 {code} / {label}，实际 {actual}')
            continue
        native_types[code] = native
    if errors:
        raise RuntimeError('autowsgr_native 舰种不兼容，请核对锁定版本。' + '。'.join(errors))
    return tuple(FleetVesselType(code.lower(), label, native_types[code]) for code, label in fleet)


FLEET_VESSEL_TYPES = _load_fleet_types()
"""舰队 API 支持的普通舰种，顺序与 v1 导出一致。"""

FLEET_RECOGNITION_CODES = tuple(code for code, _ in _FLEET)
"""旧计划中的表达式最终查询这些大写识别代号。"""

ENEMY_VESSEL_LABELS: Mapping[str, str] = MappingProxyType(
    {code: ship.value for code, ship in _FLEET} | dict(_ENEMY_ONLY),
)
"""节点推断、校准和回放共用的识别代号，排除空槽 NO。"""

FLEET_VESSEL_TYPE_BY_CODE: Mapping[str, FleetVesselType] = MappingProxyType(
    {vessel_type.code: vessel_type for vessel_type in FLEET_VESSEL_TYPES},
)
"""小写 canonical code 到 native 舰种契约的只读映射。"""


LEGACY_SHIP_TYPE_ALIASES: Mapping[str, str] = MappingProxyType(
    {
        'cf': 'cv',
        'cgaa': 'cg',
        'cbg': 'bg',
        'ddg': 'asdg',
        'ddgaa': 'aadg',
    },
)
"""旧版 API/GUI 舰种代码到 canonical code 的兼容映射。"""

LEGACY_RULE_FIELD_ALIASES: Mapping[str, str] = MappingProxyType({'NAP': 'AP', 'CBG': 'BG'})
"""旧规则字段到识别代号的兼容映射。裸 BG 有歧义，在规则入口拒绝。"""


def fleet_vessel_type_from_code(value: str) -> FleetVesselType:
    """校验并返回一个 canonical 舰队舰种。"""
    code = value.strip().lower()
    vessel_type = FLEET_VESSEL_TYPE_BY_CODE.get(code)
    if vessel_type is None:
        allowed = ', '.join(FLEET_VESSEL_TYPE_BY_CODE)
        raise ValueError(f'不支持的舰队舰种: {value!r}, 可选值: {allowed}')
    return vessel_type


def fleet_vessel_type_contract() -> dict[str, object]:
    """返回供 GUI 生成代码使用的稳定 JSON 契约。"""
    return {
        'schema_version': CONTRACT_SCHEMA_VERSION,
        'source': 'autowsgr_native.vessel_type.VesselType',
        'ship_types': [
            {
                'code': vessel_type.code,
                'label': vessel_type.label,
            }
            for vessel_type in FLEET_VESSEL_TYPES
        ],
    }


def main() -> None:
    """向标准输出写出 JSON 契约。"""
    sys.stdout.write(
        f'{json.dumps(fleet_vessel_type_contract(), ensure_ascii=False)}\n',
    )


if __name__ == '__main__':
    main()
