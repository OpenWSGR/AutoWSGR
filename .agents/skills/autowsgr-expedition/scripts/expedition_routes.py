"""核对本地 NGA 远征计算器原件，按地图编号生成离线数值表。"""

from __future__ import annotations

import argparse
import hashlib
import re
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import yaml
from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, TypeAdapter

from autowsgr.types import ShipType


if TYPE_CHECKING:
    from xml.etree.ElementTree import Element


type Stock = tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt, NonNegativeInt]


class Row(NamedTuple):
    base: Stock
    minutes: PositiveInt
    flagship: PositiveInt


class Condition(NamedTuple):
    name: str
    size: PositiveInt
    required: dict[ShipType, PositiveInt]


class Correction(BaseModel, extra='forbid'):
    resource: Literal['油', '弹', '钢', '铝']
    expected: NonNegativeInt
    value: NonNegativeInt
    reason: str = Field(min_length=1)


class Supplement(BaseModel, extra='forbid'):
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    conditions: dict[str, Condition]
    corrections: dict[str, Correction]


class Route(NamedTuple):
    key: str
    minutes: int
    base: Stock
    flagship: int
    size: int
    required: dict[ShipType, int]


_DATA = Path(__file__).resolve().parents[1] / 'references'
SNAPSHOT = _DATA / 'routes.yaml'
RULES = Supplement.model_validate(yaml.safe_load((_DATA / 'conditions.yaml').read_bytes()))
_RESOURCES = '油弹钢铝'
_STOCK = TypeAdapter(Stock)
_LIMIT = 4 * 1024 * 1024
_HEADERS = {
    'A': '章节',
    'B': '油',
    'C': '弹',
    'D': '钢',
    'E': '铝',
    'F': '单次时长(时)',
    'AE': '旗舰等级',
}


def _order(key: str) -> tuple[int, ...]:
    return tuple(map(int, key.split('-')))


def snapshot(*, verify: bool = True) -> dict[str, Row]:
    data = SNAPSHOT.read_bytes()
    rows = TypeAdapter(dict[str, Row]).validate_python(yaml.safe_load(data))
    if verify and data != _render(rows):
        raise ValueError('离线表的版本或格式已变，请用 expedition_routes.py 对照原件重新生成')
    return rows


def _render(rows: dict[str, Row]) -> bytes:
    lines = [
        '# 由 expedition_routes.py 从原始 xlsx 生成，勿手改。国服修正另见 conditions.yaml。',
        f'# SHA-256 {RULES.sha256}',
        '# 地图: [[油, 弹, 钢, 铝], 分钟, 旗舰最低等级]',
    ]
    for key in sorted(rows, key=_order):
        base, minutes, level = rows[key]
        lines.append(f'{key}: [{list(base)}, {minutes}, {level}]')
    return ('\n'.join(lines) + '\n').encode()


def assemble(rows: dict[str, Row]) -> list[Route]:
    """只按地图和字段修正。原表已改时，不能悄悄覆盖新数值。"""
    corrected = rows.copy()
    for key, fix in RULES.corrections.items():
        index = _RESOURCES.index(fix.resource)
        original = rows[key].base[index] if key in rows else None
        if original != fix.expected:
            raise ValueError(
                f'{key} {fix.resource}修正失效，预期原值 {fix.expected}，实际 {original}，请重新核对'
            )
        base = list(rows[key].base)
        base[index] = fix.value
        corrected[key] = rows[key]._replace(base=_STOCK.validate_python(base))
    if rows.keys() != RULES.conditions.keys():
        missing = sorted(RULES.conditions.keys() - rows.keys())
        extra = sorted(rows.keys() - RULES.conditions.keys())
        raise ValueError(f'原表缺图 {missing}，缺编队条件 {extra}')
    routes = []
    for key, (name, size, required) in RULES.conditions.items():
        if (
            not name.strip()
            or size > 6
            or sum(required.values()) > size
            or ShipType.OTHER in required
        ):
            raise ValueError(f'{key} 的名称或编队条件有误')
        base, minutes, level = corrected[key]
        routes.append(Route(key, minutes, base, level, size, required))
    return routes


def _read(archive: ZipFile, name: str) -> bytes:
    if archive.getinfo(name).file_size > _LIMIT or archive.namelist().count(name) != 1:
        raise ValueError(f'工作簿成员过大或重复 {name}')
    return archive.read(name)


def source_bytes(path: Path) -> bytes:
    """只读原件或仅含一个 xlsx 的 ZIP，不向磁盘解压。"""
    if path.stat().st_size > _LIMIT:
        raise ValueError('远征工作簿或压缩包过大')
    if path.suffix.lower() == '.xlsx':
        return path.read_bytes()
    with ZipFile(path) as outer:
        names = outer.namelist()
        if len(names) != 1 or not names[0].lower().endswith('.xlsx'):
            raise ValueError('请提供原始 xlsx 或只包含该文件的 ZIP')
        return _read(outer, names[0])


def _xml(book: ZipFile, name: str) -> Element:
    # 普通离线计算不依赖开发环境。换表时与仓库的安装工具共用安全 XML 解析器。
    from defusedxml import ElementTree

    return ElementTree.fromstring(_read(book, name), forbid_dtd=True)


def _ranking_sheet(book: ZipFile) -> Element:
    sheets = _xml(book, 'xl/workbook.xml').findall('{*}sheets/{*}sheet')
    matches = [s for s in sheets if '远征加权排名' in s.get('name', '')]
    if len(matches) != 1:
        raise ValueError('找不到唯一的远征加权排名工作表')
    rid = matches[0].attrib[
        '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
    ]
    rels = _xml(book, 'xl/_rels/workbook.xml.rels')
    (rel,) = (r for r in rels if r.get('Id') == rid)
    target = rel.attrib['Target'].removeprefix('/xl/')
    if rel.get('TargetMode') == 'External' or not re.fullmatch(
        r'worksheets/sheet[0-9]+\.xml', target
    ):
        raise ValueError('远征工作表引用无效')
    return _xml(book, 'xl/' + target)


def _text(node: Element) -> str:
    return ''.join(t.text or '' for t in node.findall('.//{*}t')).strip()


def _cell(cell: Element, strings: list[str]) -> str:
    if cell.find('{*}f') is not None:
        raise ValueError(f'{cell.get("r")} 必须是原始值，不能使用公式缓存')
    kind = cell.get('t', 'n')
    value = cell.findtext('{*}v', '')
    if kind == 's' and value.isdecimal() and int(value) < len(strings):
        return strings[int(value)]
    if kind == 'inlineStr':
        return _text(cell)
    if kind != 'n':
        raise ValueError(f'{cell.get("r")} 的单元格类型或共享字符串无效')
    return value


def _fields(row: Element, strings: list[str]) -> dict[str, str]:
    fields = {}
    for cell in row.findall('{*}c'):
        ref = cell.attrib['r']
        col = ref.rstrip('0123456789')
        if col not in _HEADERS:
            continue
        if col in fields or ref != col + row.attrib['r']:
            raise ValueError(f'重复或错位的单元格 {ref}')
        fields[col] = _cell(cell, strings)
    return fields


def _number(value: str, multiplier: int = 1) -> int:
    if not re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,15})?', value):
        raise ValueError(f'无效数值 {value!r}')
    scaled = Decimal(value) * multiplier
    if scaled != int(scaled):
        raise ValueError('资源、分钟和旗舰等级必须为整数')
    return int(scaled)


def parse_workbook(data: bytes) -> dict[str, Row]:
    with ZipFile(BytesIO(data)) as book:
        sheet = _ranking_sheet(book)
        strings = []
        if 'xl/sharedStrings.xml' in book.namelist():
            strings = [_text(s) for s in _xml(book, 'xl/sharedStrings.xml').findall('{*}si')]
    rows: dict[str, Row] = {}
    header = False
    for row in sheet.findall('{*}sheetData/{*}row'):
        fields = _fields(row, strings)
        if fields.get('A') == '章节':
            if header or fields != _HEADERS:
                raise ValueError('表头重复或列名、时长单位与预期不符')
            header = True
        elif header and any(fields.values()):
            key = fields.get('A', '')
            if key == 'I0-1':  # 第 24 版用大写 I 代替了数字 1。
                key = '10-1'
            if not re.fullmatch(r'[1-9][0-9]*-[1-9][0-9]*', key) or key in rows:
                raise ValueError(f'地图编号无效或重复 {key!r}')
            if fields.keys() != _HEADERS.keys():
                raise ValueError(f'{key} 缺少源字段')
            base = _STOCK.validate_python([_number(fields[c]) for c in 'BCDE'])
            minutes, level = _number(fields['F'], 60), _number(fields['AE'])
            if not any(base) or not minutes or not level:
                raise ValueError(f'{key} 的总收益、时长和旗舰等级必须大于零')
            rows[key] = Row(base, minutes, level)
    if not rows:
        raise ValueError('没有有效的远征表头或数据行')
    return rows


def _compare(rows: dict[str, Row]) -> None:
    old = snapshot(verify=False) if SNAPSHOT.exists() else {}
    for key in sorted(rows.keys() | old.keys(), key=_order):
        if key not in old:
            print(f'新增 {key} {rows[key]}')
        elif key not in rows:
            print(f'删除 {key} {old[key]}')
        elif old[key] != rows[key]:
            before, after = old[key], rows[key]
            for label, a, b in zip(
                (*_RESOURCES, '分钟', '旗舰等级'),
                (*before.base, before.minutes, before.flagship),
                (*after.base, after.minutes, after.flagship),
                strict=True,
            ):
                if a != b:
                    print(f'改值 {key} {label} {a} → {b}')
    for key, fix in RULES.corrections.items():
        print(f'复核修正 {key} {fix.resource} {fix.expected} → {fix.value}，{fix.reason}')


def workbook(path: Path, *, review: bool = False) -> dict[str, Row]:
    try:
        data = source_bytes(path)
        digest = hashlib.sha256(data).hexdigest()
        if review:
            print(f'xlsx SHA-256 {digest}')
        elif digest != RULES.sha256:
            raise ValueError('xlsx SHA-256 与固定版本不符，请先用 expedition_routes.py 核对')
        rows = parse_workbook(data)
    except ImportError as exc:
        raise ValueError('读取 xlsx 需要项目 dev 依赖中的 defusedxml') from exc
    except (BadZipFile, KeyError, ParseError, RuntimeError) as exc:
        raise ValueError(f'工作簿结构或压缩格式无效 {exc}') from exc
    if review:
        _compare(rows)
        assemble(rows)
        if digest != RULES.sha256:
            raise ValueError('xlsx SHA-256 与固定版本不符，请核实来源和版本')
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='本地原版 xlsx 或首楼 ZIP')
    parser.add_argument('--write', action='store_true', help='核对版本和补充条件后更新 routes.yaml')
    args = parser.parse_args()
    try:
        rows = workbook(args.source, review=True)
        generated = _render(rows)
        if args.write:
            SNAPSHOT.write_bytes(generated)
        if SNAPSHOT.read_bytes() != generated:
            raise ValueError('离线表与原件不一致，核实后用 --write 更新')
        print(f'通过，{len(rows)} 张地图与固定版本逐字段一致')
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
