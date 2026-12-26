"""只提取百科指定格式的数据字面量。拒绝猜测未知语法、来源和舰种。"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter

import requests

from autowsgr.contracts.vessel_types import FLEET_VESSEL_TYPES
from check_vessel_types import WikiVessel, differences, normalize_code


_DATABASE = '模块:数据库/舰娘'
_PATCH = '模块:特殊数据/舰娘'
_TITLES = ('舰船类型', _DATABASE, _PATCH, '模块:舰娘', '日系舰名对照表')
_LIMIT = 4 * 1024 * 1024
# 模块:舰娘 127506，清空 typeName 表体后的 UTF-8 SHA256。其余文本有任何
# 变化都先人工复核取船、提前返回、改造关系和导出，不尝试解释 Lua 控制流。
_CONSUMER_SHA256 = '4e87e9291010742e8daada1c44fbb48d817648fd03b3d31ff55de9e023c7b173'


class MetadataConflictError(ValueError):
    """已识别来源中需要人工复核的语义冲突。"""


def fetch_sources() -> bytes:
    """一次请求固定五个标题，返回带修订号的原始响应供离线复核。"""
    params = {
        'action': 'query',
        'format': 'json',
        'formatversion': '2',
        'prop': 'revisions',
        'rvprop': 'ids|timestamp|content',
        'rvslots': 'main',
        'titles': '|'.join(_TITLES),
        'maxlag': '5',
    }
    with requests.Session() as session:
        session.trust_env = False  # 不读取 netrc 或环境代理凭据
        with session.get(
            'https://www.zjsnrwiki.com/api.php',
            params=params,
            stream=True,
            timeout=(5, 20),
            headers={'User-Agent': 'AutoWSGR (https://github.com/OpenWSGR/AutoWSGR)'},
            allow_redirects=False,
        ) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError('百科响应状态异常')
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > _LIMIT:
                    raise ValueError('百科响应过大')
            return bytes(data)


def _unique(pairs: list[tuple[str, object]]) -> dict:
    if len(pairs) != len(dict(pairs)):
        raise ValueError('快照 JSON 字段重复')
    return dict(pairs)


def read_sources(raw: bytes) -> tuple[dict[str, str], dict]:
    documents = {}
    sources = {}
    revisions = set()
    if len(raw) > _LIMIT:
        raise ValueError('百科快照过大')
    try:
        payload = json.loads(raw, object_pairs_hook=_unique)
        if payload['batchcomplete'] is not True or 'continue' in payload or 'error' in payload:
            raise ValueError('百科查询未完成')
        for page in payload['query']['pages']:
            title = page['title']
            (revision,) = page['revisions']
            number = revision['revid']
            slot = revision['slots']['main']
            content = slot['content']
            model = 'Scribunto' if title in {_DATABASE, _PATCH, '模块:舰娘'} else 'wikitext'
            if (
                title in documents
                or type(number) is not int
                or number <= 0
                or number in revisions
                or slot['contentmodel'] != model
                or not isinstance(content, str)
                or not content.strip()
            ):
                raise ValueError('百科页面或修订重复，或修订号、页面模型、内容异常')
            revisions.add(number)
            documents[title] = content
            sources[title] = {
                'revision': number,
                'sha256': hashlib.sha256(content.encode()).hexdigest(),
            }
    except (KeyError, TypeError, RecursionError) as exc:
        raise ValueError('需要完整的百科 revisions JSON') from exc
    if documents.keys() != set(_TITLES):
        raise ValueError('百科页面缺失或来源变化')
    return documents, {'sources': sources, 'sha256': hashlib.sha256(raw).hexdigest()}


# 数据库中的 CG 指导巡。只有在消费模块的全称与审核过的业务码一致时才转换。
_RAW = {'KP': 'CG', 'CG': 'CGAA', 'ASDG': 'DDG', 'AADG': 'DDGAA', 'BG': 'BBGAA'}
_STRING = r"'(?:[^'\\\n]|\\')*'"
_VALUE = rf'{_STRING}|-?[0-9]+(?:\.[0-9]+)?'
_FIELD = re.compile(rf'\s*([a-zA-Z_][a-zA-Z0-9_]*)=({_VALUE})\s*(?:,|\Z)')


def _fields(text: str) -> dict[str, str]:
    """保留引号，避免把字符串编号当成整数。"""
    fields = {}
    text = text.strip()
    pos = 0
    while pos < len(text):
        match = _FIELD.match(text, pos)
        if not match or match[1] in fields:
            raise ValueError('数据库或舰种映射字段重复或非字面量')
        fields[match[1]] = match[2]
        pos = match.end()
    return fields


def _type_codes(taxonomy: str, consumer: str) -> dict[str, str]:
    tables = re.findall(
        r'^! 全称 !! 二字简称 !! 字母缩写\n(.*?)^\|\}', taxonomy, re.MULTILINE | re.DOTALL
    )
    if len(tables) != 2:
        raise ValueError('未找到玩家和敌方专属舰种两表')
    vessels = []
    for index, table in enumerate(tables):
        for row in table.removeprefix('|-\n').strip().split('\n|-\n'):
            name, label, code = (
                s.strip().removeprefix("''").removesuffix("''")
                for s in row.removeprefix('|').split('||')
            )
            vessels.append(WikiVessel(name, label, normalize_code(code), index == 1))
    (mapping,) = re.finditer(r'^local typeName = \{([^{}]*)\}$', consumer, re.MULTILINE)
    control = consumer[: mapping.start(1)] + consumer[mapping.end(1) :]
    if hashlib.sha256(control.encode()).hexdigest() != _CONSUMER_SHA256:
        raise ValueError('舰种映射来源变化，请复核消费模块控制流')
    actual = _fields(mapping[1])
    if changes := differences(vessels):
        raise MetadataConflictError('舰种表变化 ' + ', '.join(changes))
    expected = {_RAW.get(v.code, v.code): v for v in FLEET_VESSEL_TYPES}
    # 消费表另列 CF，但没有对应的数据库实例，出现时需人工确认。
    if actual.pop('CF', None) != "'航空巡洋舰'" or actual != {
        raw: repr(v.full_name) for raw, v in expected.items()
    }:
        raise MetadataConflictError('数据库舰种代码或全称变化，请核对 typeName')
    return {raw: v.code for raw, v in expected.items()}


def _unquote(value: str) -> str:
    return value[1:-1].replace("\\'", "'")


def _database(source: str) -> dict[str, dict[str, str]]:
    records = {}
    # 从头逐段消费。统计表不参与舰种判定，只跳过其独立块。
    block = re.compile(
        rf'^(ships|stats)\[({_STRING})\] = \{{\n(.*?)^ *\}}$', re.MULTILINE | re.DOTALL
    )
    prefix = 'local ships = { }\nlocal stats = { }\n'
    if not source.startswith(prefix):
        raise ValueError('数据库声明变化')
    end = len(prefix)
    for match in block.finditer(source):
        gap = source[end : match.start()]
        if any(line and not re.fullmatch(r'--[^\[]*', line) for line in gap.splitlines()):
            raise ValueError('数据库出现未知语句')
        end = match.end()
        if match[1] == 'stats':
            stat = r'(?:NaN|-?[0-9]+(?:\.[0-9]+)?)'
            if 'ships' in match[3] or not all(
                re.fullmatch(rf' +[a-zA-Z]+ = {{ mean={stat}, stddev={stat} }},?', line)
                for line in match[3].splitlines()
            ):
                raise ValueError('统计块出现非数值字段')
            continue
        name = _unquote(match[2])
        if not name or name in records:
            raise ValueError(f'数据库空名或重名 {name}')
        records[name] = _fields(match[3])
    tail = [line for line in source[end:].splitlines() if line and not re.fullmatch('-{2,}', line)]
    if not records or tail != ['return { ships=ships, stats=stats }']:
        raise ValueError('数据库不完整或返回结构变化')
    return records


def _patch_calls(source: str) -> list[tuple[str, str, str]]:
    header, _, body = source.partition('\npatchShips(')
    # 除缺失目标时的日志外，写入条件与操作必须保持原样。
    operation = re.sub(
        r'\n    else\n        mw\.log\("[^"\n]*" \.\. tostring\(name\)\)\n', '\n', header
    )
    if not body or ' '.join(operation.split()) != (
        f'local data = require("{_DATABASE}") '
        'local function patchShips(data, name, attribute, value) '
        'if data.ships[name] then data.ships[name][attribute] = value end end'
    ):
        raise ValueError('补丁来源或写入方式变化')
    calls, _, footer = ('patchShips(' + body).partition('\ndata.byIndex = { }')
    if (
        ' '.join(footer.split())
        != 'for name, ship in pairs(data.ships) do data.byIndex[ship.index] = name end return data'
    ):
        raise ValueError('补丁索引构造方式变化')
    patches = []
    for line in calls.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(rf'patchShips\(data, ({_STRING}), ({_STRING}), ({_VALUE})\)', line)
        if not match:
            raise ValueError('补丁必须是单行字面量')
        name, key, value = _unquote(match[1]), _unquote(match[2]), match[3]
        if key == 'country' and not _valid_country(value):
            raise ValueError('补丁国籍格式异常')
        patches.append((name, key, value))
    return patches


def _apply_patches(patches: list[tuple[str, str, str]], records: dict[str, dict[str, str]]) -> dict:
    seen = {}
    repeated = []
    counts = Counter()
    for name, key, value in patches:
        if name not in records or key not in {
            'country',
            'realType',
            'CV_cn',
            'CV_jp',
            'entity',
            '萌王',
        }:
            raise MetadataConflictError(f'补丁目标缺失或未审核字段 {name} {key}')
        if (name, key) in seen:
            if seen[name, key] != value:
                raise MetadataConflictError(f'补丁冲突 {name} {key}')
            repeated.append([name, key])
        seen[name, key] = value
        counts[key] += 1
        records[name][key] = value
    return {'counts': dict(counts), 'repeated': repeated}


def _valid_country(value: str) -> bool:
    return value.startswith("'") and bool(_unquote(value).strip())


def read_ships(documents: dict[str, str], report: dict) -> dict[int, dict[str, str]]:
    records = _database(documents[_DATABASE])
    patches = _patch_calls(documents[_PATCH])
    ships = {}
    skins = set()
    for name, fields in records.items():
        index = fields.get('index', '')
        if re.fullmatch(r"'[1-9][0-9]*_[1-9][0-9]*'", index):
            if index in skins or 'type' in fields or 'modLv' in fields:
                raise ValueError(f'换装编号重复或混入舰船字段 {name}')
            skins.add(index)
            continue
        if not re.fullmatch('[1-9][0-9]{0,3}', index) or int(index) in ships:
            raise ValueError(f'数据库编号缺失、重复或异常 {name}')
        raw = fields.get('type', '')
        if not re.fullmatch("'[A-Z]+'", raw):
            raise ValueError(f'数据库舰种格式异常 {name}')
        if not _valid_country(fields.get('country', '')):
            raise ValueError(f'数据库国籍格式异常 {name}')
        if 'modLv' in fields and not re.fullmatch('[1-9][0-9]*', fields['modLv']):
            raise ValueError(f'数据库改造等级格式异常 {name}')
        fields.update(name=name, raw=_unquote(raw))
        ships[int(index)] = fields
    # 五页结构检查完毕后，再核对语义并应用补丁。
    codes = _type_codes(documents['舰船类型'], documents['模块:舰娘'])
    report['patches'] = _apply_patches(patches, records)
    for ship in ships.values():
        raw = ship['raw']
        if raw not in codes:
            raise MetadataConflictError(f'未知数据库舰种 {ship["name"]} {raw}')
        ship['code'] = codes[raw]
    report['skins'] = len(skins)
    return ships
