"""从公开文本或同一批本地快照核对舰船数据，只输出报告和候选补丁。"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import requests
import yaml

import ship_metadata
import update_shipnames as names
from autowsgr.contracts.vessel_types import FLEET_VESSEL_TYPES
from ship_sources import MetadataConflictError, _unique, read_sources


def _validate_existing(path: Path, current: names.Names):
    """拒绝用当前生成器降级未知版本或把损坏的输入当作正常更新。"""
    if path.is_symlink():
        raise ValueError('元数据文件不能是链接')
    if not path.exists():
        return
    data = json.loads(path.read_bytes(), object_pairs_hook=_unique)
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


def _diff(path: Path, candidate: bytes) -> str:
    old = path.read_bytes() if path.exists() else b''
    if (old and not old.endswith(b'\n')) or not candidate.endswith(b'\n'):
        raise ValueError('数据文件末尾缺少换行')
    relative = f'autowsgr/data/{path.name}'
    return ''.join(
        difflib.unified_diff(
            old.decode().splitlines(keepends=True),
            candidate.decode().splitlines(keepends=True),
            fromfile=f'a/{relative}' if path.exists() else '/dev/null',
            tofile=f'b/{relative}',
        )
    )


def _check(source: Path | None, save: Path | None) -> tuple[dict, str]:
    raw = (source / 'roster.txt').read_bytes() if source else names.fetch_html()
    roster, info = names.snapshot(raw, source)
    text = names.YAML_PATH.read_bytes().decode()
    current, reserved = names.read_names(text)
    metadata = names.YAML_PATH.with_name('ship_metadata.json')
    _validate_existing(metadata, current)
    candidate = names.candidate_names(current, roster)
    conflicts = names.conflicts(current, roster, candidate, reserved, text)
    if source:
        sources = (source / 'sources.json').read_bytes()
    else:
        time.sleep(3)
        sources = ship_metadata.fetch_sources()
    batch = hashlib.sha256(raw + sources).hexdigest()
    if source and (source / 'batch.sha256').read_bytes() != batch.encode():
        raise ValueError('快照批次不匹配')
    if save:
        names.save(save, raw, info)
        with (save / 'sources.json').open('xb') as out:
            out.write(sources)
        with (save / 'batch.sha256').open('xb') as out:
            out.write(batch.encode())

    report: dict = {
        'roster': info,
        'batch_sha256': batch,
        'additions': {i: roster[i] for i in sorted(candidate.keys() - current.keys())},
        'conflicts': {
            str(i): {'current': current.get(i), 'expected': conflicts[i], 'wiki': roster[i]}
            for i in conflicts
        },
    }
    # 即使舰名已有冲突，也先让联合生成器验证五页正文结构。
    try:
        data, details = ship_metadata.build_metadata(roster, current, candidate, sources)
    except MetadataConflictError as exc:
        _, report['metadata'] = read_sources(sources)
        report['conflicts'] = {**report['conflicts'], 'metadata': str(exc)}
        return report, ''
    report['metadata'] = details
    if conflicts:
        return report, ''
    yaml_bytes = names.render(text, current, roster, candidate).encode()
    patch = _diff(names.YAML_PATH, yaml_bytes)
    patch += _diff(metadata, data)
    return report, patch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--input', type=Path, help='从本地快照目录离线重放')
    source.add_argument('--save', type=Path, help='保存原文到新目录，仅供私下复核')
    parser.add_argument('--output', type=Path, help='如有差异，将报告和可用补丁写入新目录')
    args = parser.parse_args(argv)
    try:
        names.check_destinations(args.save, args.output)
        report, patch = _check(args.input, args.save)
        issues = report['conflicts']
        if not (patch or issues):
            return 0
        # 只对待审核的变化去重。渲染时间、换装、上游修订等仍存于首次报告。
        delta = json.dumps([patch, issues, report['additions']], sort_keys=True)
        digest = hashlib.sha256(delta.encode()).hexdigest()
        state = 'conflict' if issues else 'candidate'
        report.update(status=state, digest=digest)
        if args.output:
            args.output.mkdir(mode=0o700)
            with (args.output / 'report.json').open('x', encoding='utf-8') as out:
                json.dump(report, out, ensure_ascii=False, indent=2)
                out.write('\n')
            if patch:
                with (args.output / 'candidate.patch').open('xb') as binary:
                    binary.write(patch.encode())
    except (ValueError, OSError, RecursionError, requests.RequestException, yaml.YAMLError) as exc:
        # 代理、网络异常和解析器错误都可能携带外来文本。
        print(f'元数据核对失败 ({type(exc).__name__})', file=sys.stderr)
        return 2
    print(f'{state}-{digest}')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
