"""随包图鉴。运行时不联网，不依赖舰卡资料库或用户的 OCR 配置。"""

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from autowsgr.infra import get_logger, load_yaml
from autowsgr.types import ShipType


_DATA = Path(__file__).parent.parent / 'data'
BASE_SHIPNAME_GROUPS: dict[str, list[str]] = load_yaml(_DATA / 'shipnames.yaml')


class ShipMetadata(NamedTuple):
    """一张图鉴卡。基础卡指向自身，改造卡显式关联基础卡，非图鉴卡无关联。"""

    number: int
    name: str
    ship_type: str
    base_id: int | None


def index_names(groups: dict[str, list[str]]) -> dict[str, tuple[str, ...]]:
    """保留每个名称的全部编号，排除 Other 等非舰名分组。"""
    index = defaultdict(list)
    for group, names in groups.items():
        if group.startswith('No.'):
            for name in names:
                index[name].append(group)
    return {name: tuple(ids) for name, ids in index.items()}


_NAMES = index_names(BASE_SHIPNAME_GROUPS)


def _valid_base(number: int, base: int | None) -> bool:
    """校验生成器已明确给出的关联，绝不用编号偏移补缺失的关联。"""
    if base is None:
        return 8000 <= number < 9000
    return (
        type(base) is int
        and 0 < base < 1000
        and number in (base, base + 1000)
        and f'No.{base}' in BASE_SHIPNAME_GROUPS
    )


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('图鉴有重复键')
    return result


def _load_metadata(path: Path) -> tuple[dict[str, ShipMetadata], dict[str, str]]:
    """对照舰名表整批校验。缺一张卡也可能把同名异舰误当成唯一候选。"""
    try:
        data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_object)
        if type(data['schema']) is not int or data['schema'] != 1:
            raise ValueError('图鉴版本或结构不符')
        codes = {t.code for t in ShipType if t is not ShipType.OTHER}
        ships = {}
        for number, name, code, base in data['ships']:
            key = f'No.{number}'
            if (
                type(number) is not int
                or key in ships
                or BASE_SHIPNAME_GROUPS[key][0] != name
                or code not in codes
                or not _valid_base(number, base)
            ):
                raise ValueError(f'{key} 图鉴数据无效')
            ships[key] = ShipMetadata(number, name, code, base)

        if ships.keys() != {k for k in BASE_SHIPNAME_GROUPS if k.startswith('No.')}:
            raise ValueError('图鉴编号不完整')

        aliases = data['alias_candidates']
        # 对照表修订 126050 已核 117 项。允许周更新增，缩量须人工复核。
        required = {'42': '豹', '332': '鹰', '73': '柿'}
        if (
            not isinstance(aliases, dict)
            or len(aliases) < 117
            or not required.items() <= aliases.items()
            or len(set(aliases.values())) != len(aliases)
        ):
            raise ValueError('显示名候选不完整')
        for key, alias in aliases.items():
            if (
                not isinstance(alias, str)
                or not re.fullmatch(r'[\u3400-\u9fff]', alias)
                or ships[f'No.{key}'].base_id != int(key)
            ):
                raise ValueError('显示名候选无效')
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        get_logger('constants').warning('随包图鉴不可用，停用掉落匹配和计数：{}', exc)
        return {}, {}
    return ships, aliases


_SHIPS, _ALIAS_CANDIDATES = _load_metadata(_DATA / 'ship_metadata.json')


def get_ship_metadata(number: int) -> ShipMetadata | None:
    """按明确的图鉴编号查询，不按短名或编号偏移推断形态。"""
    return _SHIPS.get(f'No.{number}')


def representative_group(ids: tuple[str, ...]) -> str | None:
    """同名多卡仅在已核实为同一舰的不同形态时返回其中的基础组。"""
    if len(ids) == 1:
        return ids[0]
    if not ids or not _SHIPS:
        return None
    bases = {_SHIPS[key].base_id for key in ids}
    if len(bases) != 1:
        return None
    group = f'No.{bases.pop()}'
    return group if group in ids else None


def is_ship_name(name: str) -> bool:
    """仅检查随包编号组内的名称；调用方先按普通规则解析用户别名。"""
    return name in _NAMES


def _drop_ship(name: str) -> ShipMetadata | None:
    # 纯名称事件无法区分同名异舰，也无法排除豹、鹰等与未审显示名的碰撞。
    if name in _ALIAS_CANDIDATES.values():
        return None
    group = representative_group(_NAMES.get(name, ()))
    ship = _SHIPS.get(group) if group else None
    return ship if ship and ship.base_id is not None else None


def is_drop_name(name: str) -> bool:
    """普通事件计数资格。调用方先归一化用户别名，保留已登记的改名形态。"""
    return _drop_ship(name) is not None


def resolve_drop_name(name: str, ship_type: str) -> str | None:
    """严格路径只接受基础卡原文和本身的规范舰种，不借用改造舰种。"""
    # #674 仅实证了敷波的「柿」。调用方还须核对同帧菜单、单框与用户规则。
    if name == '柿' and name not in _NAMES:
        ship = _drop_ship('敷波')
        if not ship or ship.number != 73 or ship_type != 'DD':
            return None
    else:
        ship = _drop_ship(name)
    if ship is None or ship.base_id != ship.number or ship.ship_type != ship_type:
        return None
    return ship.name
