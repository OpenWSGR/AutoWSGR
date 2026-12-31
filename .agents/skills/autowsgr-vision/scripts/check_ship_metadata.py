"""从公开文本或同一批本地快照核对舰船数据，只输出报告和候选补丁。"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import sys
import time
from pathlib import Path

import requests
import yaml

import ship_metadata
import update_shipnames as names
from ship_candidate import pack, validate_metadata
from ship_sources import MetadataConflictError, read_sources


def _validate_existing(path: Path, current: names.Names):
    """拒绝用当前生成器降级未知版本或把损坏的输入当作正常更新。"""
    if path.is_symlink():
        raise ValueError('元数据文件不能是链接')
    if not path.exists():
        return
    validate_metadata(path.read_bytes(), current)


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


def _check(source: Path | None, save: Path | None) -> tuple[dict, str, tuple[bytes, bytes] | None]:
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
        return report, '', None
    report['metadata'] = details
    if conflicts:
        return report, '', None
    yaml_bytes = names.render(text, current, roster, candidate).encode()
    patch = _diff(names.YAML_PATH, yaml_bytes)
    patch += _diff(metadata, data)
    return report, patch, (yaml_bytes, data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--input', type=Path, help='从本地快照目录离线重放')
    source.add_argument('--save', type=Path, help='保存原文到新目录，仅供私下复核')
    parser.add_argument('--output', type=Path, help='如有差异，将报告和可用补丁写入新目录')
    parser.add_argument('--actions-base', help='周检专用，另存绑定 main 提交的候选数据')
    args = parser.parse_args(argv)
    if args.actions_base and not args.output:
        parser.error('--actions-base 需要 --output')
    try:
        names.check_destinations(args.save, args.output)
        report, patch, pair = _check(args.input, args.save)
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
                if args.actions_base and pair:
                    transfer = pack(args.actions_base, digest, *pair)
                    (args.output / 'pair.env').write_text(transfer, encoding='ascii')
    except (ValueError, OSError, RecursionError, requests.RequestException, yaml.YAMLError) as exc:
        # 代理、网络异常和解析器错误都可能携带外来文本。
        print(f'元数据核对失败 ({type(exc).__name__})', file=sys.stderr)
        return 2
    print(f'{state}-{digest}')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
