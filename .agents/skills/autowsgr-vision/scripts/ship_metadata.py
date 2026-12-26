"""按编号联表。候选只含已核对的舰种、舰系和防碰撞数据，来源证据另存报告。"""

from __future__ import annotations

import json
import re
from collections import defaultdict

from ship_sources import MetadataConflictError, fetch_sources, read_ships, read_sources


__all__ = ['build_metadata', 'fetch_sources']


type Roster = dict[int, tuple[str, str, str]]
type Names = dict[int, list[str]]
type Ships = dict[int, dict[str, str]]

# 与随包读取器一致。修改这些约束前须共同审核已实证的映射和同名保护。
_MIN_ALIASES = 117
_REQUIRED_ALIASES = {42: '豹', 332: '鹰', 73: '柿'}


def _short(name: str) -> str:
    return re.sub(r'[（(][^）)]*[）)]$', '', name).strip()


def _families(roster: Roster, ships: Ships, names: Names) -> dict[int, int | None]:
    bases = {}
    families = {}
    for number, (display, target, icon_raw) in sorted(roster.items()):
        raw = ships[number]['raw']
        if icon_raw != raw:
            raise MetadataConflictError(f'编号 {number} 图标 {icon_raw} 与数据库 {raw} 不符')
        db_name = ships[number]['name']
        if not display or not target or not names[number] or _short(display) not in names[number]:
            raise MetadataConflictError(f'图鉴与本地舰名冲突 {number}')
        if 0 < number < 1000:
            if (
                display != db_name
                or target != display
                or target in bases
                or db_name.endswith('·改')
            ):
                raise MetadataConflictError(f'基础舰名称或链接冲突 {number}')
            bases[target] = number
            families[number] = number
        elif 1000 < number < 2000:
            # 先由同一页面的唯一链接确定身份，再用编号、改造条件和名称互证。
            base = bases.get(target)
            if (
                base is None
                or base + 1000 != number
                or 'modLv' not in ships[base]
                or db_name != (display + '·改' if display == target else display)
            ):
                raise MetadataConflictError(f'改造依据冲突 {number}')
            families[number] = base
        elif 8000 <= number < 9000 and number != 8038:
            expected = display + '（儿童节）' if number in (8007, 8111) else display
            if db_name != expected or display != target:
                raise MetadataConflictError(f'非图鉴名称冲突 {number}')
            families[number] = None
        else:
            raise MetadataConflictError(f'未审核的编号 {number}')
    if {n for n in roster if 'modLv' in ships[n]} != {
        b for n, b in families.items() if b and n != b
    }:
        raise MetadataConflictError('数据库可改造舰与图鉴改造关系不一致')
    return families


type AliasRow = tuple[str, str, str | None, str, str]


def _alias_rows(source: str) -> list[AliasRow]:
    header = '!编号!!日语舰名!!中文舰名\n!中文舰级!!和谐舰名!!拼音!!和谐舰级\n|-\n'
    if source.count(header) != 1:
        raise ValueError('未识别日系舰名对照表')
    table, end, _ = source.split(header)[1].partition('\n|}')
    if not end:
        raise ValueError('日系舰名对照表不完整')
    rows = []
    for row in table.split('\n|-\n'):
        cells = row.removeprefix('|').replace('\n|', '||').split('||')
        if len(cells) != 7 or not all(cell.strip() for cell in cells):
            raise ValueError('日系舰名格式异常，需完整七列')
        number, _, cn, _, alias, _, _ = cells
        match = re.fullmatch(r'(No|NO|N0)\. ([1-9][0-9]{0,2})', number)
        link = re.fullmatch(r'\[\[([^|\]]+)(?:\|([^|\]]+))?\]\]', cn)
        label = re.fullmatch(r'\[\[([\u3400-\u9fff])(?:\(和谐名\))?\]\]', alias)
        if not match or not link or not label:
            raise ValueError(f'日系舰名格式异常 {number}')
        rows.append((number, link[1], link[2], alias, label[1]))
    return rows


def _aliases(
    rows: list[AliasRow], ships: Ships, groups: dict[str, list[int]], report: dict
) -> dict[int, str]:
    suggestions = []
    candidates = {}
    for number, target, display, alias, letter in rows:
        key = int(number.split()[1])
        if (
            key in candidates
            or (not number.startswith('No.') and number not in {'NO. 525', 'N0. 529'})
            or letter in candidates.values()
            or key not in ships
            or ships[key]['name'] != target
            or ships[key].get('country') != "'日本'"
            or (display and display != _short(target))
        ):
            raise MetadataConflictError(f'日系舰名编号、链接或候选冲突 {number}')
        candidates[key] = letter
        collisions = groups.get(letter, [])
        suggestions.append(
            {
                'id': key,
                'number': number,
                'target': target,
                'source': alias,
                'candidate': letter,
                'status': '冲突' if collisions else '待核实',
                'collisions': collisions,
                'same_name': groups.get(_short(target), []),
            }
        )
    # 修订 126050 尚无这五艘的对照。不得因表格截断静默撤销重名保护。
    japanese = {n for n, ship in ships.items() if n < 1000 and ship.get('country') == "'日本'"}
    missing = japanese - candidates.keys()
    if missing - {191, 435, 436, 486, 510}:
        raise MetadataConflictError(f'日系舰名对照缺号 {sorted(missing)}')
    if len(candidates) < _MIN_ALIASES:
        raise MetadataConflictError(f'显示名候选缩量至 {len(candidates)} 项')
    for key, expected in _REQUIRED_ALIASES.items():
        if candidates.get(key) != expected:
            raise MetadataConflictError(
                f'显示名候选 No.{key} 应为 {expected}，实际为 {candidates.get(key)}'
            )
    report['missing_aliases'] = sorted(missing)
    report['aliases'] = suggestions
    return dict(sorted(candidates.items()))


def _compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def build_metadata(
    roster: Roster, current: Names, candidate: Names, sources: bytes
) -> tuple[bytes, dict]:
    """离线核对。返回候选文件内容和审查报告，不写磁盘，不注册 OCR 别名。"""
    documents, report = read_sources(sources)
    for number, (_, _, icon_raw) in roster.items():
        if not isinstance(icon_raw, str) or not re.fullmatch('[A-Z]+', icon_raw):
            raise ValueError(f'舰种图标格式异常 {number}')
    alias_rows = _alias_rows(documents['日系舰名对照表'])
    ships = read_ships(documents, report)
    if (
        not roster
        or roster.keys() != candidate.keys()
        or any(candidate.get(n) != v for n, v in current.items())
    ):
        raise MetadataConflictError('图鉴与候选编号不符或本地人工修正、别名变化')
    if missing := roster.keys() - ships.keys():
        raise MetadataConflictError(f'数据库缺少图鉴编号 {sorted(missing)}')
    excluded = sorted(ships.keys() - roster.keys())
    if excluded and (excluded != [8038] or ships[8038]['name'] != '欧根亲王（圣诞节）'):
        raise MetadataConflictError(f'数据库出现未核对编号 {excluded}')
    families = _families(roster, ships, candidate)
    groups = defaultdict(list)
    changes = []
    rows = []
    for number, base in families.items():
        names = candidate[number]
        for name in names:
            groups[name].append(number)
        code = ships[number]['code']
        if (
            base
            and base != number
            and (code != ships[base]['code'] or names[0] != candidate[base][0])
        ):
            changes.append(number)
        rows.append(_compact([number, names[0], code, base]))
    report['excluded'] = excluded
    report['form_changes'] = changes
    report['types'] = {n: [v['name'], v['raw'], v['code']] for n, v in sorted(ships.items())}
    report['ambiguous'] = {k: v for k, v in groups.items() if len(v) > 1}
    aliases = _aliases(alias_rows, ships, groups, report)
    text = (
        '{"schema":1,"ships":[\n'
        + ',\n'.join(rows)
        + '\n],"alias_candidates":'
        + _compact(aliases)
        + '}\n'
    )
    return text.encode(), report
