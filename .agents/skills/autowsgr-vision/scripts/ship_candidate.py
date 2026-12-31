"""周检与写入端共用的配对校验。只依赖 Python 标准库和仓库内的舰种定义。"""

from __future__ import annotations

import base64
import hashlib
import json
import re

from autowsgr.contracts.vessel_types import FLEET_VESSEL_TYPES


PATHS = ('autowsgr/data/shipnames.yaml', 'autowsgr/data/ship_metadata.json')


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    if len(pairs) != len(dict(pairs)):
        raise ValueError('快照 JSON 字段重复')
    return dict(pairs)


def validate_metadata(raw: bytes, current: dict[int, list[str]], *, candidate: bool = False):
    data = json.loads(raw.decode(), object_pairs_hook=unique_fields)
    if (
        not isinstance(data, dict)
        or data.keys() != {'schema', 'ships', 'alias_candidates'}
        or type(data['schema']) is not int
        or data['schema'] != 1
        or not isinstance(data['ships'], list)
    ):
        raise ValueError('元数据版本或格式异常')
    codes = {v.code for v in FLEET_VESSEL_TYPES}
    seen = set()
    for row in data['ships']:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError('元数据行格式异常')
        i, name, code, base = row
        if (
            type(i) is not int
            or i in seen
            or i not in current
            or name != current[i][0]
            or not isinstance(code, str)
            or code not in codes
            or not (
                (base is None and 8000 <= i < 9000)
                or (
                    type(base) is int
                    and 0 < base < 1000
                    and base in current
                    and i in (base, base + 1000)
                )
            )
        ):
            raise ValueError('元数据与已收录舰船不符')
        seen.add(i)
    aliases = data['alias_candidates']
    if (
        seen != current.keys()
        or not isinstance(aliases, dict)
        or any(
            not re.fullmatch(r'[1-9][0-9]{0,2}', k)
            or int(k) not in seen
            or not isinstance(v, str)
            or not re.fullmatch(r'[\u3400-\u9fff]', v)
            for k, v in aliases.items()
        )
        or len(set(aliases.values())) != len(aliases)
    ):
        raise ValueError('元数据编号或显示名候选异常')
    if candidate and (
        len(aliases) < 117 or not {'42': '豹', '332': '鹰', '73': '柿'}.items() <= aliases.items()
    ):
        raise ValueError('显示名候选缺失')


def read_groups(raw: bytes) -> tuple[dict[int, list[str]], str]:
    """写端仅接受随包 YAML 的固定子集，保留 Other 原文。"""
    text, marker, other = raw.decode().partition('\nOther:')
    if not marker or not other or not raw.endswith(b'\n'):
        raise ValueError('缺少 Other')
    groups: dict[int, list[str]] = {}
    current = 0
    for line in text.split('\n'):
        header = re.fullmatch(r'No\.([1-9][0-9]{0,3}): # [\w·().（）-]{1,64}', line)
        if header and int(header[1]) > current:
            current = int(header[1])
            groups[current] = []
        elif current and re.fullmatch(r'  - "[\w·().（）-]{1,64}"', line):
            groups[current].append(line[5:-1])
        else:
            raise ValueError('舰名格式或顺序异常')
    if not groups or not all(groups.values()):
        raise ValueError('缺少舰名')
    return groups, other


def digest(names: bytes, metadata: bytes) -> str:
    return hashlib.sha256(names + b'\0' + metadata).hexdigest()


def seal(base: str, review: str, pair: str) -> str:
    if not re.fullmatch('[0-9a-f]{40}', base) or not re.fullmatch('[0-9a-f]{64}', review):
        raise ValueError('基底或报告摘要无效')
    return hashlib.sha256(f'{base}:{review}:{pair}'.encode()).hexdigest()


def pack(base: str, review: str, names: bytes, metadata: bytes) -> str:
    # 每个字段独占一行，外部文本不能产生 Actions 指令或设置其他输出。
    checksum = seal(base, review, digest(names, metadata))
    return (
        f'seal={checksum}\n'
        f'names={base64.b64encode(names).decode()}\n'
        f'metadata={base64.b64encode(metadata).decode()}\n'
    )
