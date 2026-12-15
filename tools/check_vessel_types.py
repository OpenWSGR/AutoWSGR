"""抓取舰R百科的舰船类型表，与主仓已审核的舰种和参考缩写核对。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from autowsgr.contracts.vessel_types import ENEMY_VESSEL_LABELS, FLEET_VESSEL_TYPES
from autowsgr.types import ShipType


_API = 'https://www.zjsnrwiki.com/api.php'
_PAGE = '舰船类型'
_HEADER = ['全称', '二字简称', '字母缩写']
# 与 Native 历史结果码不同的百科缩写。防战仅有 OCR 支持。
_REFERENCE_CODES = {'大巡': 'CBG', '防战': 'BG', '调谐': '?'}

# 页面中的导巡缩写使用西里尔字母。仅替换已知同形字，保留大小写。
_LOOKALIKES = str.maketrans(
    'АВСЕНІЈКМОРЅТХУасеһіјорѕху'  # noqa: RUF001
    'ΑΒϹΕΗΙΚΜΝΟΡΤΧΥΖϲϳορ',  # noqa: RUF001
    'ABCEHIJKMOPSTXYacehijopsxyABCEHIKMNOPTXYZcjop',
)
_FULL_WIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}


@dataclass(frozen=True)
class WikiVessel:
    full_name: str
    label: str
    code: str
    enemy_only: bool


def normalize_code(raw: str) -> str:
    code = raw.translate(_FULL_WIDTH).translate(_LOOKALIKES)
    if not re.fullmatch(r'[A-Za-z0-9_]+|\?', code):
        raise ValueError(f'无法识别的百科缩写 {raw!r}')
    return code


def fetch_snapshot() -> bytes:
    # 同时保留 wikitext，供 Native 的离线工具独立检查全称和缩写。
    response = requests.get(
        _API,
        params={
            'action': 'parse',
            'page': _PAGE,
            'prop': 'text|wikitext|revid',
            'format': 'json',
            'formatversion': '2',
        },
        headers={'User-Agent': 'AutoWSGR (https://github.com/OpenWSGR/AutoWSGR)'},
        timeout=20,
    )
    response.raise_for_status()
    return response.content


def _read_tables(html: str) -> list[WikiVessel]:
    tables = []
    for table in BeautifulSoup(html, 'html.parser').select('table.wikitable'):
        rows = [
            [cell.get_text(strip=True) for cell in row.find_all(['td', 'th'], recursive=False)]
            for row in table.find_all('tr')
        ]
        if rows and rows[0] == _HEADER:
            tables.append(rows[1:])
    if len(tables) != 2 or len(tables[0]) < 20 or len(tables[1]) < 3:
        raise ValueError('未识别出完整的玩家舰种表和敌方专属表，请核对页面结构')
    vessels = []
    for index, rows in enumerate(tables):
        for cells in rows:
            if len(cells) != 3 or not all(cells):
                raise ValueError(f'舰种表行不完整 {cells!r}')
            name, label, raw = cells
            vessels.append(WikiVessel(name, label, normalize_code(raw), index == 1))
    for field in ('label', 'full_name', 'code'):
        values = [getattr(item, field) for item in vessels]
        if len(set(values)) != len(values):
            raise ValueError(f'舰种表的 {field} 归一化后有重复项')
    return vessels


def parse_snapshot(raw: bytes) -> tuple[int, list[WikiVessel]]:
    payload = json.loads(raw)
    page = payload.get('parse') if isinstance(payload, dict) else None
    if not isinstance(page, dict) or page.get('title') != _PAGE:
        raise ValueError('需要舰船类型页面的 MediaWiki parse JSON')
    revision, html = page.get('revid'), page.get('text')
    source = page.get('wikitext')
    if (
        not isinstance(revision, int)
        or isinstance(revision, bool)
        or revision <= 0
        or not isinstance(html, str)
        or not isinstance(source, str)
        or not source.strip()
    ):
        raise ValueError('百科响应缺少版本、页面内容或 wikitext')
    return revision, _read_tables(html)


def differences(vessels: list[WikiVessel]) -> list[str]:
    player = {v.label for v in FLEET_VESSEL_TYPES} | {ShipType.AABG.value}
    expected = {label: code for code, label in ENEMY_VESSEL_LABELS.items()} | _REFERENCE_CODES
    changes = []
    for vessel in vessels:
        previous = expected.pop(vessel.label, None)
        if previous is None:
            changes.append(f'新增 {vessel.full_name} / {vessel.label} / {vessel.code}')
            continue
        if previous != vessel.code:
            changes.append(f'缩写变化 {vessel.label} {previous} → {vessel.code}')
        if vessel.enemy_only != (vessel.label not in player):
            changes.append(f'所属表变化 {vessel.label}')
    changes.extend(f'缺失 {label} / {code}' for label, code in sorted(expected.items()))
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--input', type=Path, help='离线读取已保存的 JSON')
    source.add_argument('--save', type=Path, help='将通过结构检查的原始响应保存到新文件')
    parser.add_argument('--list', action='store_true', help='列出所有识别到的舰种和参考缩写')
    args = parser.parse_args(argv)
    try:
        raw = args.input.read_bytes() if args.input else fetch_snapshot()
        revision, vessels = parse_snapshot(raw)
        changes = differences(vessels)
        if args.save:
            with args.save.open('xb') as stream:
                stream.write(raw)
    except (OSError, ValueError, requests.RequestException) as exc:
        print(f'核对失败，{exc}', file=sys.stderr)
        return 2
    print(f'舰R百科《{_PAGE}》版本 {revision}，共 {len(vessels)} 项，{len(changes)} 处差异')
    known = '、'.join(f'{name} {code}' for name, code in _REFERENCE_CODES.items())
    print(f'已登记的百科缩写为{known}，不改变识别代号。')
    if args.list:
        for vessel in vessels:
            group = '敌方专属' if vessel.enemy_only else '玩家'
            print(group, vessel.full_name, vessel.label, vessel.code, sep='\t')
    for change in changes:
        print(change)
    return int(bool(changes))


if __name__ == '__main__':
    raise SystemExit(main())
