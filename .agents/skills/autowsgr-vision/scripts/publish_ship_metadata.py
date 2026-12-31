"""只在主仓 main 周检中运行。只读本次作业输出，在专用分支维护一条待审提交。"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from urllib.parse import urlencode

from ship_candidate import PATHS, digest, read_groups, seal, validate_metadata


REPO = 'OpenWSGR/AutoWSGR'
REMOTE = f'https://github.com/{REPO}.git'
BRANCH = 'automation/ship-metadata'
REF = f'refs/heads/{BRANCH}'
MAIN = 'refs/heads/main'
BOT = 'github-actions[bot]'
BOT_ID = 41898282
TITLE = 'chore(data): 更新舰船图鉴与舰名'
BODY = (
    '由 [Ship metadata 周检](https://github.com/OpenWSGR/AutoWSGR/actions/workflows/ship-metadata.yml)生成。请核对审核包与文件差异。'
    '更新在同一分支，已有审核意见请对照最新提交。若 CI 等待批准，请有写权限的维护者检查后选择 Approve workflows to run。'
)


def _git(*args: str, data: bytes | None = None, **env: str) -> str:
    # 不转发远端输出、提交正文或错误文本给 Actions 命令解析器。
    environment = os.environ | env
    if 'push' not in args:
        environment.pop('GH_TOKEN', None)
    return (
        subprocess.run(  # noqa: S603
            ['git', *args],  # noqa: S607
            input=data,
            env=environment,
            check=True,
            capture_output=True,
        )
        .stdout.decode()
        .removesuffix('\n')
    )


def _api(path: str, payload: dict | None = None) -> list[dict]:
    activity = path.startswith('activity?')
    args = (
        ['--method', 'POST', '--input', '-']
        if payload
        else ([] if activity else ['--paginate', '--slurp'])
    )
    response = subprocess.run(  # noqa: S603
        ['gh', 'api', f'repos/{REPO}/{path}', *args],  # noqa: S607
        input=json.dumps(payload).encode() if payload else None,
        capture_output=True,
        check=True,
    )
    result = json.loads(response.stdout)
    if payload:
        return [result]
    if activity:
        return result
    if not isinstance(result, list) or not result or not all(isinstance(p, list) for p in result):
        raise ValueError('查询失败')
    return [item for page in result for item in page]


def _oid(value: str) -> str:
    if not re.fullmatch('[0-9a-f]{40}', value):
        raise ValueError('提交无效')
    return value


def _candidate(base: str) -> tuple[bytes, bytes]:
    names = base64.b64decode(os.environ['NAMES'], validate=True)
    metadata = base64.b64decode(os.environ['METADATA'], validate=True)
    review = os.environ['REPORT'].removeprefix('ship-candidate-')
    if (
        os.environ['REPORT'] != f'ship-candidate-{review}'
        or seal(base, review, digest(names, metadata)) != os.environ['SEAL']
        or _git('rev-parse', 'HEAD') != base
    ):
        raise ValueError('候选与报告或基底不匹配')
    existing, other = read_groups(_git('show', f'{base}:{PATHS[0]}').encode() + b'\n')
    groups, reserved = read_groups(names)
    if not existing.items() <= groups.items() or other != reserved:
        raise ValueError('已审核舰名、别名或战例变化')
    validate_metadata(metadata, groups, candidate=True)
    return names, metadata


def _tree(base: str, pair: tuple[bytes, bytes]) -> str:
    # 仅在临时 runner 的 Git 索引中从基树替换固定 blob。绝不应用外部补丁或检出远端分支。
    _git('read-tree', base)
    for path, content in zip(PATHS, pair, strict=True):
        entry = _git('ls-tree', base, '--', path)
        if not (entry.startswith('100644 blob ') or (not entry and path == PATHS[1])):
            raise ValueError('基底文件类型异常')
        blob = _oid(_git('hash-object', '-w', '--stdin', data=content))
        _git('update-index', '--add', '--cacheinfo', f'100644,{blob},{path}')
    tree = _oid(_git('write-tree'))
    if tree == _git('rev-parse', f'{base}^{{tree}}'):
        raise ValueError('没有差异')
    return tree


def _message(checksum: str) -> str:
    return f'{TITLE}\n\nShip-Metadata-SHA256: {checksum}'


def _bot(user: dict) -> bool:
    return user['login'] == BOT and user['id'] == BOT_ID and user['type'] == 'Bot'


def _verify_push(head: str, *, fresh: bool = False):
    # 作者字段可伪造，必须同时核对 GitHub 记录的实际推送者，包括上次推送后开 PR 失败的情况。
    query = urlencode({'ref': REF, 'per_page': 1})
    for delay in (0, 2, 5) if fresh else (0,):
        time.sleep(delay)
        items = _api(f'activity?{query}')
        if items and items[0]['after'] == head:
            event = items[0]
            if (
                event['ref'] == REF
                and _bot(event['actor'])
                and event['activity_type'] in {'branch_creation', 'push', 'force_push'}
            ):
                return
            break
    raise ValueError('无法确认分支推送者或提交')


def _owned_head(head: str):
    _verify_push(head)
    _git('fetch', '--no-tags', '--depth=2', REMOTE, REF)
    if _git('rev-parse', 'FETCH_HEAD') != head:
        raise ValueError('分支已变化')
    parent = _oid(_git('show', '-s', '--format=%P', head))
    files = set(_git('diff', '--no-renames', '--name-only', parent, head).splitlines())
    if not files or not files <= set(PATHS):
        raise ValueError('已有提交范围异常')
    blobs = []
    for path in PATHS:
        if not _git('ls-tree', head, '--', path).startswith('100644 blob '):
            raise ValueError('已有文件类型异常')
        blobs.append((_git('show', f'{head}:{path}') + '\n').encode())
    checksum = digest(*blobs)
    if _git('show', '-s', '--format=%an%n%cn%n%B', head) != f'{BOT}\n{BOT}\n{_message(checksum)}\n':
        raise ValueError('非自动化提交')


def _pulls() -> list[dict]:
    query = urlencode({'state': 'all', 'head': f'OpenWSGR:{BRANCH}', 'per_page': 100})
    pulls = []
    for pr in _api(f'pulls?{query}'):
        if pr['state'] == 'closed':
            if not _closed_review(pr):
                continue
        else:
            _check_open(pr)
        # 推送本身会改变仓库的 pushed_at 等信息，只保留稳定的状态字段。
        pulls.append({'number': pr['number'], 'state': pr['state'], 'sha': _oid(pr['head']['sha'])})
    return pulls


def _same_branch(pr: dict) -> bool:
    return (
        pr['head']['repo']['full_name'] == REPO
        and pr['head']['ref'] == BRANCH
        and pr['base']['repo']['full_name'] == REPO
        and type(pr['number']) is int
        and pr['number'] > 0
    )


def _check_open(pr: dict):
    if (
        pr['state'] != 'open'
        or pr['merged_at'] is not None
        or not _bot(pr['user'])
        or not _same_branch(pr)
        or pr['base']['ref'] != 'main'
    ):
        raise ValueError('待审 PR 不属于本自动化')


def _closed_review(pr: dict) -> bool:
    # 关闭记录不授予分支写权。只用未合并的 bot PR 判断是否拒绝过相同候选，
    # 即使关闭前人工改投其他 base，也仍核对该 PR 的提交。
    if pr['merged_at'] is not None:
        if (
            not isinstance(pr['merged_at'], str)
            or datetime.fromisoformat(pr['merged_at']).tzinfo is None
        ):
            raise ValueError('合并时间异常')
        return False
    user = pr['user']
    if (
        user['type'] in {'User', 'Bot'}
        and isinstance(user['login'], str)
        and user['login']
        and user['login'] != BOT
        and type(user['id']) is int
        and user['id'] > 0
        and user['id'] != BOT_ID
    ):
        return False
    if not _bot(user) or not _same_branch(pr):
        raise ValueError('无法确认关闭记录的归属')
    return True


def _open(pulls: list[dict], head: str) -> int | None:
    opened = [p for p in pulls if p['state'] == 'open']
    if not opened:
        return None
    (pr,) = opened
    if pr['sha'] != head:
        raise ValueError('待审 PR 与分支头不符')
    return pr['number']


def _closed(pulls: list[dict], checksum: str) -> bool:
    for pr in pulls:
        if pr['state'] == 'open':
            continue
        # 即使原分支已删或 main 已前进，仍按两份完整内容辨认被拒绝的候选。
        number = pr['number']
        commits = _api(f'pulls/{number}/commits')
        if not commits or commits[-1]['sha'] != pr['sha']:
            raise ValueError('无法核对关闭记录')
        if any(c['commit']['message'].rstrip() == _message(checksum) for c in commits):
            return True
    return False


def _refs(base: str) -> str:
    rows = _git('ls-remote', '--refs', REMOTE, MAIN, REF)
    refs = {ref: _oid(sha) for sha, ref in (row.split('\t') for row in rows.splitlines())}
    if refs[MAIN] != base:
        raise ValueError('主线已前进')
    return refs.get(REF, '')


def _commit(base: str, tree: str, checksum: str) -> str:
    email = f'{BOT_ID}+{BOT}@users.noreply.github.com'
    return _oid(
        _git(
            'commit-tree',
            tree,
            '-p',
            base,
            '-m',
            _message(checksum),
            GIT_AUTHOR_NAME=BOT,
            GIT_COMMITTER_NAME=BOT,
            GIT_AUTHOR_EMAIL=email,
            GIT_COMMITTER_EMAIL=email,
        )
    )


def _push(commit: str, old: str):
    _git(
        '-c',
        'credential.helper=',
        '-c',
        'credential.helper=!gh auth git-credential',
        'push',
        '--no-follow-tags',
        f'--force-with-lease={REF}:{old}',
        REMOTE,
        f'{commit}:{REF}',
    )


def publish() -> str:
    if (
        os.environ['GITHUB_REPOSITORY'] != REPO
        or os.environ['GITHUB_REF'] != MAIN
        or os.environ['GITHUB_EVENT_NAME'] not in {'workflow_dispatch', 'schedule'}
    ):
        raise ValueError('仅允许主仓 main')
    base = _oid(os.environ['GITHUB_SHA'])
    pair = _candidate(base)
    checksum = digest(*pair)
    tree = _tree(base, pair)
    head = _refs(base)
    pulls = _pulls()
    number = _open(pulls, head)
    if _closed(pulls, checksum):
        return '同一候选已被人工关闭，未推送或重开 PR。'
    if head:
        _owned_head(head)
    if not head or _git('show', '-s', '--format=%P %T', head) != f'{base} {tree}':
        commit = _commit(base, tree, checksum)
        # PR 查询可能分页，结束后再核对两条 ref，实际推送仍需精确租约。
        if _pulls() != pulls or _refs(base) != head:
            raise ValueError('推送前状态变化')
        _push(commit, head)
        head = commit
        _verify_push(head, fresh=True)
    if not number:
        # GitHub 按分支名创建 PR，写前复核不能替代对响应和最终状态的检查。
        if _pulls() != pulls or _refs(base) != head:
            raise ValueError('开 PR 前状态变化')
        created = _api('pulls', {'base': 'main', 'head': BRANCH, 'title': TITLE, 'body': BODY})
        (pr,) = created
        _check_open(pr)
        if pr['head']['sha'] != head:
            raise ValueError('新建 PR 的提交不符')
        number = pr['number']
    if not number or _open(_pulls(), head) != number or _refs(base) != head:
        raise ValueError('未确认待审 PR')
    return f'待审 PR https://github.com/{REPO}/pull/{number} ，提交 {head}。'


def main() -> int:
    try:
        result = publish()
    except Exception as exc:
        print(
            f'::error::未确认周检 PR（{type(exc).__name__}）。分支或 PR 可能已写入。请先核对两条分支、PR 头和写权限，审核包见 check 作业。'
        )
        return 1
    print(result)
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
        summary.write(result + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
