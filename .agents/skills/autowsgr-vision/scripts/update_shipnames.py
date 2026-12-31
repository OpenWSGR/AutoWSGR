"""核对舰娘图鉴。默认只读，写入仅接受已保存的快照。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

import requests
import yaml
from bs4 import BeautifulSoup, Tag


WIKI_URL = 'https://www.zjsnrwiki.com/wiki/舰娘图鉴'
YAML_PATH = Path(__file__).resolve().parents[4] / 'autowsgr/data/shipnames.yaml'
_SECTIONS = {
    '普通图鉴': range(1, 1000),
    '改造图鉴': range(1001, 2000),
    '非图鉴船只': range(8000, 9000),
}
_MIN_COUNTS = (662, 246, 4)  # 修订 126490。页头不包括非图鉴。
_CORRECTIONS = {273: '赛尔弗里吉', 1273: '赛尔弗里吉'}
# 修订 126490 对照旧版仅写短名的七条注释，其余消歧信息直接读 YAML。
_LEGACY_TITLES = {
    203: '伊丽莎白女王(00)',
    331: '无比(1916)',
    360: '虎(轻巡洋舰)',
    636: '活泼(导弹驱逐舰)',
    638: '虎(驱逐舰)',
    643: '活泼(驱逐舰)',
    644: '伊丽莎白女王(CVA-01)',
}
type Roster = dict[int, tuple[str, str, str]]
type Names = dict[int, list[str]]


def _only(parent: Tag, selector: str) -> Tag:
    matches = parent.select(selector)
    if len(matches) != 1:
        raise ValueError(f'需要唯一的 {selector}')
    return matches[0]


def _icon(portrait: Tag) -> str:
    icon = _only(portrait, 'img[style*="right:8%;top:0;width:30%"]')
    pattern = re.compile(r'https://www\.zjsnrwiki\.com/static/images/([a-z]+)\.webp$')
    match = pattern.fullmatch(str(icon.get('src')))
    if not match or len(portrait.find_all('img', src=pattern)) != 1:
        raise ValueError('图鉴舰种图标异常')
    return match[1].upper()


def _card(table: Tag) -> tuple[int, str, str, str]:
    rows = table.select(':scope > tbody > tr')
    if len(rows) != 3 or len(table.find_all(['td', 'th'])) != 3:
        raise ValueError('未识别的图鉴卡片布局')
    portrait, number, label = rows
    match = re.fullmatch(r'No\.\s*([1-9][0-9]{0,3})', _only(number, 'td > center > b').get_text())
    if not match or number.get_text(strip=True) != match[0] or len(table.find_all('a')) != 2:
        raise ValueError('图鉴编号或链接不完整')
    index = int(match[1])
    image = _only(portrait, 'a')
    link = _only(label, 'td > center > b > a')
    name = link.get_text()
    target = str(link.get('title', ''))
    if (
        _only(image, 'img').get('src')
        != f'https://0v0.zjsnrwiki.com/gameRes/M_NORMAL_WEBP/M_NORMAL_{index}.webp'
        or not all(re.fullmatch(r'[\w·().（）-]{1,64}', text) for text in (name, target))
        or any(
            a.get('title') != target or unquote(str(a.get('href'))) != f'/wiki/{target}'
            for a in (image, link)
        )
        or label.get_text(strip=True) != name
    ):
        raise ValueError(f'No.{index} 立绘、舰名或链接异常')
    return index, name, target, _icon(portrait)


def _duplicate_attribute(*_args):
    raise ValueError('图鉴标签属性重复')


def _add_card(roster: Roster, targets: set[str], numbers: range, table: Tag):
    index, name, target, raw = _card(table)
    if index in roster or index not in numbers:
        raise ValueError(f'No.{index} 重号或错栏')
    if index < 1000:
        if target in targets:
            raise ValueError('图鉴基础卡链接重复')
        targets.add(target)
    if 1000 < index < 2000:
        if index - 1000 not in roster or roster[index - 1000][1] != target:
            raise ValueError('图鉴改造卡缺少对应基础卡')
    elif name != target:
        raise ValueError(f'No.{index} 链接目标错误')
    roster[index] = name, target, raw


def parse_roster(html: str) -> Roster:
    soup = BeautifulSoup(html, 'html.parser', on_duplicate_attribute=_duplicate_attribute)
    root = _only(soup, '.mw-parser-output')
    header = re.fullmatch(
        r'目前游戏中已经实装共有([0-9]+)个普通图鉴、([0-9]+)个改造图鉴。',
        _only(root, 'big').get_text(),
    )
    headings = root.find_all('h2')
    if not header or [h.get('id') for h in headings] != list(_SECTIONS):
        raise ValueError('图鉴栏目变化')
    roster: Roster = {}
    counts = []
    targets = set()
    for heading, numbers in zip(headings, _SECTIONS.values(), strict=True):
        before = len(roster)
        if heading.parent is None or heading.parent.parent is not root:
            raise ValueError('图鉴标题位置异常')
        for grid in heading.parent.find_next_siblings():
            if grid.find('h2') or 'navbox' in grid.get_attribute_list('class'):
                break
            if grid.name != 'table':
                continue
            for cell in grid.select(':scope > tbody > tr > td'):
                if not cell.find() and not cell.get_text(strip=True):
                    continue
                _add_card(roster, targets, numbers, _only(cell, ':scope > table'))
        counts.append(len(roster) - before)
    if (
        counts[:2] != [int(header[1]), int(header[2])]
        or any(n < minimum for n, minimum in zip(counts, _MIN_COUNTS, strict=True))
        or len(root.select('img[src*="/M_NORMAL_"]')) != len(roster)
    ):
        raise ValueError('图鉴卡片数量不足或布局异常')
    return roster


def read_names(text: str) -> tuple[Names, set[str]]:
    data = yaml.safe_load(text)
    keys = re.findall(r'^(No\.[1-9][0-9]*|Other):', text, re.MULTILINE)
    if not isinstance(data, dict) or keys != list(data) or keys[-1:] != ['Other']:
        raise ValueError('舰名库格式异常或键重复')
    if not all(
        isinstance(group, list) and group and all(isinstance(s, str) and s.strip() for s in group)
        for group in data.values()
    ):
        raise ValueError('舰名库存在空名或无效别名')
    return {int(key[3:]): data[key] for key in keys[:-1]}, set(data['Other'])


def _variants(index: int, display: str) -> list[str]:
    short = re.sub(r'[\(（][^\)）]*[\)）]', '', display).removesuffix('·改')
    if not short:
        raise ValueError(f'No.{index} 缺少短名')
    if index in _CORRECTIONS and short == '塞尔弗里奇':
        return [_CORRECTIONS[index], short]
    return [short]


def candidate_names(current: Names, roster: Roster) -> Names:
    missing = current.keys() - roster.keys()
    if missing:
        raise ValueError(f'缺少已收录编号 {sorted(missing)}')
    return current | {i: _variants(i, roster[i][0]) for i in roster.keys() - current.keys()}


def conflicts(
    current: Names, roster: Roster, candidate: Names, reserved: set[str], text: str
) -> dict[int, str]:
    titles = _LEGACY_TITLES | {
        int(i): label.strip()
        for i, label in re.findall(
            r'^No\.([0-9]+):[ \t]*#[ \t]*(.*[(（].*[)）])[ \t]*$', text, re.MULTILINE
        )
    }
    aliases = {alias for group in current.values() for alias in group[1:]}
    return {
        i: titles.get(i, candidate[i][0])
        for i, (display, _, _) in roster.items()
        if _variants(i, display)[0] != candidate[i][0]
        or (
            i in current
            and titles.get(i, current[i][0]) != display
            and not (i in _CORRECTIONS and display == '塞尔弗里奇')
        )
        or candidate[i][0] in reserved
        or (i not in current and candidate[i][0] in aliases)
    }


def render(text: str, current: Names, roster: Roster, candidate: Names) -> str:
    # 只补充与首名完全一致的默认注释，保留手工注释、次名和 Other。
    for index, group in current.items():
        display = roster[index][0]
        if display != group[0] and display.startswith((group[0] + '(', group[0] + '（')):
            text = text.replace(f'No.{index}: # {group[0]}\n', f'No.{index}: # {display}\n')
    for i in sorted(candidate.keys() - current.keys()):
        following = min((n for n in current if n > i), default=None)
        anchor = f'No.{following}:' if following else 'Other:'
        pos = text.index('\n' + anchor) + 1 if not text.startswith(anchor) else 0
        block = f'No.{i}: # {roster[i][0]}\n' + ''.join(
            f'  - {json.dumps(name, ensure_ascii=False)}\n' for name in candidate[i]
        )
        text = text[:pos] + block + text[pos:]
    if read_names(text)[0] != candidate:
        raise ValueError('候选舰名库未通过回读校验')
    return text


def fetch_html(proxy: str | None = None, timeout: int = 20) -> bytes:
    with requests.Session() as client:
        client.trust_env = False
        response = client.get(
            WIKI_URL,
            headers={'User-Agent': 'AutoWSGR (https://github.com/OpenWSGR/AutoWSGR)'},
            proxies={'https': proxy} if proxy else None,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        )
        if response.status_code != 200:
            raise ValueError('图鉴请求失败')
        raw = bytearray()
        for chunk in response.iter_content(65536):
            raw.extend(chunk)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError('图鉴响应过大')
        return bytes(raw)


def snapshot(raw: bytes, source: Path | None) -> tuple[Roster, dict]:
    html = raw.decode('utf-8')
    revision = re.findall(r'"wgRevisionId":([1-9][0-9]*)(?=[,}])', html)
    if (
        any(
            len(re.findall(rf'"{key}"\s*:', html)) != 1
            for key in ('wgPageName', 'wgRevisionId', 'wgCurRevisionId')
        )
        or not re.search(r'"wgPageName":"舰娘图鉴"(?=[,}])', html)
        or len(revision) != 1
        or re.findall(r'"wgCurRevisionId":([1-9][0-9]*)(?=[,}])', html) != revision
    ):
        raise ValueError('图鉴修订缺失或不一致')
    info = {
        'url': WIKI_URL,
        'revision': int(revision[0]),
        'sha256': hashlib.sha256(raw).hexdigest(),
    }
    if source and json.loads((source / 'roster.json').read_bytes()) != info:
        raise ValueError('图鉴快照校验失败')
    return parse_roster(html), info


def save(folder: Path, raw: bytes, info: dict):
    folder.mkdir(mode=0o700)
    with (folder / 'roster.txt').open('xb') as out:
        out.write(raw)
    with (folder / 'roster.json').open('x', encoding='utf-8') as out:
        json.dump(info, out, ensure_ascii=False)


def check_destinations(*paths: Path | None):
    """即使库或备份尚不存在，也不能让快照或候选占用保留位置。"""
    protected = {'shipnames.yaml', 'ship_metadata.json'}
    protected.update({f'{name}.old' for name in protected})
    for path in paths:
        if path and path.name.casefold() in protected and path.parent.samefile(YAML_PATH.parent):
            raise ValueError('不能占用数据或备份路径')


def _replace(original: bytes, updated: bytes):
    if (
        YAML_PATH.is_symlink()
        or YAML_PATH.stat().st_nlink != 1
        or YAML_PATH.read_bytes() != original
    ):
        raise ValueError('目标为链接或已变化')
    with YAML_PATH.with_suffix('.yaml.old').open('xb') as backup:
        backup.write(original)
    with TemporaryDirectory(dir=YAML_PATH.parent) as folder:
        temp = Path(folder) / YAML_PATH.name
        temp.write_bytes(updated)
        temp.replace(YAML_PATH)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, help='离线读取快照目录')
    parser.add_argument('--proxy')
    parser.add_argument('--timeout', type=int, default=20)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='只读（默认）')
    mode.add_argument('--save', type=Path, help='保存到新快照目录')
    mode.add_argument('--output', type=Path, help='另存候选 YAML 到新文件')
    mode.add_argument(
        '--write',
        action='store_true',
        help='仅限独立舰名库，需 --input。有配套 JSON 时用 check_ship_metadata.py 生成联合补丁',
    )
    args = parser.parse_args(argv)
    if args.write and not args.input:
        parser.error('--write 需要 --input')
    try:
        check_destinations(args.save, args.output)
        metadata = YAML_PATH.with_name('ship_metadata.json')
        if args.write and (metadata.exists() or metadata.is_symlink()):
            print(
                '已有配套图鉴，禁止单独写入舰名。请用 check_ship_metadata.py --output 新目录 生成联合补丁。',
                file=sys.stderr,
            )
            return 2
        original = YAML_PATH.read_bytes()
        text = original.decode()
        current, reserved = read_names(text)
        raw = (
            (args.input / 'roster.txt').read_bytes()
            if args.input
            else fetch_html(args.proxy, args.timeout)
        )
        roster, info = snapshot(raw, args.input)
        candidate = candidate_names(current, roster)
        issues = conflicts(current, roster, candidate, reserved, text)
        additions = sorted(candidate.keys() - current.keys())
        print(f'{info}，新增 {additions}，名称冲突编号 {sorted(issues)}')
        if args.save:
            save(args.save, raw, info)
        if not issues:
            updated = render(text, current, roster, candidate).encode()
            if args.output:
                with args.output.open('xb') as out:
                    out.write(updated)
            if args.write and updated != original:
                _replace(original, updated)
            return int(updated != original)
    except (OSError, ValueError, requests.RequestException, yaml.YAMLError) as exc:
        print(f'图鉴核对失败 ({type(exc).__name__})', file=sys.stderr)
        return 2
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
