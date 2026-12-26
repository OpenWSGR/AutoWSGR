"""真实本地 Git 租约与树，GitHub 读写均用替身，不读取账号或访问网络。"""

from __future__ import annotations

import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

import publish_ship_metadata as pr
from ship_candidate import PATHS, pack


pytestmark = pytest.mark.skipif(sys.platform == 'win32', reason='写入作业只在 Linux 运行')
ROOT = Path(__file__).resolve().parents[3]
NAMES, DATA = ((ROOT / path).read_bytes() for path in PATHS)
BOT = {'login': pr.BOT, 'id': 41898282, 'type': 'Bot'}
REVIEW = 'a' * 64
git = pr._git


def _transfer(names: bytes = NAMES, data: bytes = DATA):
    output = pack(os.environ['GITHUB_SHA'], REVIEW, names, data)
    for line in output.splitlines():
        key, value = line.split('=', 1)
        os.environ[key.upper()] = value


class GitHub:
    def __init__(self):
        self.pulls: list[dict] = []
        self.actor = BOT
        self.deny = False
        self.missing = False
        self.stale = False
        self.pushes = 0

    @property
    def head(self) -> str:
        return git('--git-dir', pr.REMOTE, 'rev-parse', pr.REF)

    def api(self, path: str, payload: dict | None = None) -> list[dict]:
        if path.startswith('activity?'):
            if self.missing:
                return []
            return [
                {
                    'ref': pr.REF,
                    'actor': self.actor,
                    'after': 'a' * 40 if self.stale else self.head,
                    'activity_type': 'branch_creation' if self.pushes == 1 else 'force_push',
                }
            ]
        if path.startswith('pulls?'):
            for pull in self.pulls:
                pull['base']['repo']['pushed_at'] = self.pushes
                if pull['state'] == 'open':
                    pull['head']['sha'] = self.head
            return deepcopy(self.pulls)
        if path.endswith('/commits'):
            sha = self.pulls[int(path.split('/')[1]) - 1]['head']['sha']
            return [{'sha': sha, 'commit': {'message': git('show', '-s', '--format=%B', sha)}}]
        assert path == 'pulls'
        assert payload == {
            'head': pr.BRANCH,
            'base': 'main',
            'title': pr.TITLE,
            'body': pr.BODY,
        }
        if self.deny:
            raise PermissionError('::warning::private')
        repo = {'full_name': pr.REPO}
        self.pulls.append(
            {
                'number': len(self.pulls) + 1,
                'user': BOT,
                'state': 'open',
                'merged_at': None,
                'head': {'repo': repo, 'ref': pr.BRANCH, 'sha': self.head},
                'base': {'repo': repo, 'ref': 'main'},
            }
        )
        return self.pulls[-1:]

    def run(self, *args: str, **kwargs) -> str:
        if 'push' in args:
            self.pushes += 1
            assert args[-2] == pr.REMOTE
            assert args[-1].endswith(':' + pr.REF)
        return git(*args, **kwargs)


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    monkeypatch.delenv('GH_TOKEN', raising=False)
    monkeypatch.setattr(pr, 'REMOTE', str(tmp_path / 'origin.git'))
    git('init', '--bare', '-b', 'main', pr.REMOTE)
    git('init', '-b', 'main')
    git('config', 'user.name', 'test')
    git('config', 'user.email', 'test@example.invalid')
    names = Path(PATHS[0])
    names.parent.mkdir(parents=True)
    names.write_bytes(NAMES.replace(b'(1916)', b''))
    git('add', PATHS[0])
    git('commit', '-m', 'base')
    git('push', pr.REMOTE, 'main')
    monkeypatch.setenv('GITHUB_SHA', git('rev-parse', 'HEAD'))
    monkeypatch.setenv('GITHUB_REPOSITORY', pr.REPO)
    monkeypatch.setenv('GITHUB_REF', pr.MAIN)
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'schedule')
    monkeypatch.setenv('REPORT', 'ship-candidate-' + REVIEW)
    for key in ('NAMES', 'METADATA', 'SEAL'):
        monkeypatch.setenv(key, '')
    _transfer()
    api = GitHub()
    monkeypatch.setattr(pr, '_api', api.api)
    monkeypatch.setattr(pr, '_git', api.run)
    monkeypatch.setattr(pr.time, 'sleep', lambda _: None)
    return api


def test_review_lifecycle(remote: GitHub):
    assert '/pull/1' in pr.publish()
    first = remote.head
    assert git('show', '-s', '--format=%P', first) == os.environ['GITHUB_SHA']
    assert set(git('diff', '--name-only', 'HEAD', first).splitlines()) == set(PATHS)
    for path, blob in zip(PATHS, (NAMES, DATA), strict=True):
        assert git('rev-parse', f'{first}:{path}') == git('hash-object', '--stdin', data=blob)
    assert '/pull/1' in pr.publish()
    assert remote.pushes == 1
    _transfer(data=DATA.replace(b'"BC"', b'"BB"', 1))
    assert '/pull/1' in pr.publish()
    assert remote.head != first
    assert remote.pushes == 2
    assert git('show', '-s', '--format=%P', remote.head) == os.environ['GITHUB_SHA']
    remote.pulls[0]['state'] = 'closed'
    assert '人工关闭' in pr.publish()
    assert remote.pushes == 2
    git('--git-dir', pr.REMOTE, 'update-ref', '-d', pr.REF)
    assert '人工关闭' in pr.publish()
    assert remote.pushes == 2
    _transfer()
    assert '/pull/2' in pr.publish()
    assert remote.pushes == 3


def test_denial_and_retry(remote: GitHub, capsys: pytest.CaptureFixture):
    remote.deny = True
    assert pr.main() == 1
    message = capsys.readouterr().out
    assert '未确认' in message
    assert 'private' not in message
    remote.deny = False
    assert '/pull/1' in pr.publish()
    assert remote.pushes == 1


def test_missing_activity_and_wrong_actor(remote: GitHub):
    remote.missing = True
    with pytest.raises(ValueError, match=r'推送者'):
        pr.publish()
    assert not remote.pulls
    remote.missing = False
    remote.stale = True
    with pytest.raises(ValueError, match=r'推送者'):
        pr.publish()
    remote.stale = False
    remote.actor = BOT | {'id': 1}
    with pytest.raises(ValueError, match=r'推送者'):
        pr.publish()
    remote.actor = BOT
    assert '/pull/1' in pr.publish()
    remote.pulls[0]['user'] = BOT | {'login': 'human'}
    with pytest.raises(ValueError, match=r'PR'):
        pr.publish()
    assert remote.pushes == 1


def test_occupied_and_manual_head(remote: GitHub):
    git('push', pr.REMOTE, f'HEAD:{pr.REF}')
    remote.actor = BOT | {'type': 'User'}
    with pytest.raises(ValueError, match=r'推送者'):
        pr.publish()
    assert not remote.pushes
    git('--git-dir', pr.REMOTE, 'update-ref', '-d', pr.REF)
    remote.actor = BOT
    pr.publish()
    manual = git('commit-tree', 'HEAD^{tree}', '-p', remote.head, '-m', 'manual')
    git('push', pr.REMOTE, f'{manual}:{pr.REF}')
    with pytest.raises(ValueError, match=r'文件类型|非自动化'):
        pr.publish()
    assert remote.head == manual
    assert remote.pushes == 1


@pytest.mark.parametrize('existing', [True, False])
def test_lease_loses_race(remote: GitHub, monkeypatch: pytest.MonkeyPatch, existing: bool):
    if existing:
        pr.publish()
        _transfer(data=DATA.replace(b'"BC"', b'"BB"', 1))
    push = pr._push

    def race(*args) -> str:
        git('--git-dir', pr.REMOTE, 'update-ref', pr.REF, os.environ['GITHUB_SHA'])
        return push(*args)

    monkeypatch.setattr(pr, '_push', race)
    with pytest.raises(subprocess.CalledProcessError):
        pr.publish()
    assert remote.head == os.environ['GITHUB_SHA']


def test_reject_before_publish(remote: GitHub, monkeypatch: pytest.MonkeyPatch):
    for key, value in [
        ('REPORT', 'ship-conflict-' + REVIEW),
        ('SEAL', '0' * 64),
        ('GITHUB_SHA', 'b' * 40),
        ('GITHUB_REF', 'refs/heads/Main'),
        ('GITHUB_EVENT_NAME', 'pull_request'),
        ('NAMES', '::error::'),
    ]:
        with monkeypatch.context() as patch:
            patch.setenv(key, value)
            with pytest.raises(ValueError, match=r'候选|主仓|base64'):
                pr.publish()
    for names, data in [
        (NAMES + b'other: value\n', DATA),
        (NAMES, DATA.replace(b'[1,"', b'[1,"other', 1)),
        (NAMES.replace(b'No.1:', b'No.1: !!python/object:'), DATA),
    ]:
        _transfer(names, data)
        with pytest.raises(ValueError, match=r'舰名|元数据'):
            pr.publish()
    assert not remote.pushes
    assert not remote.pulls


def test_main_moves_and_rebase(remote: GitHub, monkeypatch: pytest.MonkeyPatch):
    pr.publish()
    old = remote.head
    base = git('commit-tree', 'HEAD^{tree}', '-p', 'HEAD', '-m', 'advance')
    git('push', pr.REMOTE, f'{base}:{pr.MAIN}')
    with pytest.raises(ValueError, match='主线'):
        pr.publish()
    assert remote.head == old
    git('update-ref', 'HEAD', base)
    monkeypatch.setenv('GITHUB_SHA', base)
    _transfer()
    assert '/pull/1' in pr.publish()
    assert git('show', '-s', '--format=%P', remote.head) == base
    assert remote.pushes == 2


def test_reject_link_and_empty_delta(remote: GitHub):
    tree = pr._tree(os.environ['GITHUB_SHA'], (NAMES, DATA))
    same = git('commit-tree', tree, '-m', 'same')
    with pytest.raises(ValueError, match='没有差异'):
        pr._tree(same, (NAMES, DATA))
    target = git('hash-object', '-w', '--stdin', data=b'other')
    git('update-index', '--cacheinfo', f'120000,{target},{PATHS[1]}')
    link = git('commit-tree', git('write-tree'), '-m', 'link')
    with pytest.raises(ValueError, match='文件类型'):
        pr._tree(link, (NAMES, DATA))
    assert not remote.pushes


@pytest.mark.parametrize('merged', [False, True])
def test_human_history_does_not_reserve_branch(remote: GitHub, merged: bool):
    pr.publish()
    prior = remote.pulls[0]
    prior.update(state='closed', user={'login': 'human', 'id': 42, 'type': 'User'})
    if merged:
        prior['merged_at'] = '2026-12-26T11:00:00Z'
    git('--git-dir', pr.REMOTE, 'update-ref', '-d', pr.REF)
    _transfer(data=DATA.replace(b'"BC"', b'"BB"', 1))
    assert '/pull/2' in pr.publish()
    assert remote.pushes == 2


def test_retargeted_bot_review(remote: GitHub):
    pr.publish()
    prior = remote.pulls[0]
    prior['base']['ref'] = 'other'
    with pytest.raises(ValueError, match='PR'):
        pr.publish()
    prior['state'] = 'closed'
    git('--git-dir', pr.REMOTE, 'update-ref', '-d', pr.REF)
    assert '人工关闭' in pr.publish()
    assert remote.pushes == 1
    _transfer(data=DATA.replace(b'"BC"', b'"BB"', 1))
    assert '/pull/2' in pr.publish()
    assert remote.pushes == 2


def test_closed_history_does_not_authorize_current_branch(remote: GitHub):
    pr.publish()
    prior = remote.pulls[0]
    prior.update(state='closed', user={'login': 'human', 'id': 42, 'type': 'User'})
    remote.actor = prior['user']
    _transfer(data=DATA.replace(b'"BC"', b'"BB"', 1))
    with pytest.raises(ValueError, match='推送者'):
        pr.publish()
    assert remote.pushes == 1


def test_merged_retargeted_bot_does_not_veto_new_review(remote: GitHub):
    pr.publish()
    prior = remote.pulls[0]
    prior.update(state='closed', merged_at='2026-12-26T11:00:00Z')
    prior['base']['ref'] = 'other'
    git('--git-dir', pr.REMOTE, 'update-ref', '-d', pr.REF)
    assert '/pull/2' in pr.publish()
    assert remote.pushes == 2


def test_unknown_history_stops_before_push(remote: GitHub):
    pr.publish()
    prior = remote.pulls[0]
    git('--git-dir', pr.REMOTE, 'update-ref', '-d', pr.REF)
    _transfer(data=DATA.replace(b'"BC"', b'"BB"', 1))
    for changes in [
        {'state': 'unknown'},
        {'state': 'closed', 'merged_at': True},
        {'state': 'closed', 'user': BOT | {'id': 1}},
        {'state': 'closed', 'user': BOT | {'login': 'human'}},
    ]:
        remote.pulls[0] = prior | changes
        with pytest.raises(ValueError, match=r'PR|合并时间|归属'):
            pr.publish()
    assert remote.pushes == 1


@pytest.mark.parametrize(('listing', 'ref'), [(2, pr.MAIN), (3, pr.MAIN), (3, pr.REF)])
def test_ref_moves_during_pr_pagination(
    remote: GitHub, monkeypatch: pytest.MonkeyPatch, listing: int, ref: str
):
    reads = 0
    new = git('commit-tree', 'HEAD^{tree}', '-p', 'HEAD', '-m', 'concurrent')

    def api(path: str, payload: dict | None = None) -> list[dict]:
        nonlocal reads
        response = remote.api(path, payload)
        if path.startswith('pulls?'):
            reads += 1
            if reads == listing:
                git('push', pr.REMOTE, f'+{new}:{ref}')
        return response

    monkeypatch.setattr(pr, '_api', api)
    with pytest.raises(ValueError, match=r'主线|开 PR 前'):
        pr.publish()
    assert not remote.pulls
    assert remote.pushes == (0 if listing == 2 else 1)
    assert git('--git-dir', pr.REMOTE, 'rev-parse', ref) == new


@pytest.mark.parametrize('failure', ['timeout', 'wrong_sha', 'replaced'])
def test_post_may_have_succeeded(
    remote: GitHub, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, failure: str
):
    def api(path: str, payload: dict | None = None) -> list[dict]:
        if not payload:
            return remote.api(path)
        if failure == 'replaced':
            git('--git-dir', pr.REMOTE, 'update-ref', pr.REF, os.environ['GITHUB_SHA'])
            remote.actor = {'login': 'human', 'id': 42, 'type': 'User'}
        result = deepcopy(remote.api(path, payload))
        if failure == 'timeout':
            raise TimeoutError('::error::private')
        if failure == 'wrong_sha':
            result[0]['head']['sha'] = 'a' * 40
        return result

    monkeypatch.setattr(pr, '_api', api)
    assert pr.main() == 1
    message = capsys.readouterr().out
    assert '可能已写入' in message
    assert 'private' not in message
    if failure == 'replaced':
        with pytest.raises(ValueError, match='推送者'):
            pr.publish()
        assert remote.head == os.environ['GITHUB_SHA']
    else:
        assert '/pull/1' in pr.publish()
    assert len(remote.pulls) == 1
    assert remote.pushes == 1
