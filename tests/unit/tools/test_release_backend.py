"""离线运行发布脚本各阶段。拦截所有 CLI 和 HTTP 调用，绝不连接真实仓库或 PyPI。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from email.message import Message
from io import BytesIO
from pathlib import Path
from subprocess import CalledProcessError
from urllib.error import HTTPError

import pytest
import yaml

import release_backend as release


SHA = 'a' * 40
OTHER = 'b' * 40
VERSION = '2.1.9.post1'
TAG = f'v{VERSION}'
WHEEL = f'autowsgr-{VERSION}-py3-none-any.whl'
SDIST = f'autowsgr-{VERSION}.tar.gz'
HASHES = {name: hashlib.sha256(name.encode()).hexdigest() for name in (WHEEL, SDIST)}
NOTES = '## 升级注意事项\n\n- 请检查 `config.yaml`。\n\n## 修复\n\n- 修复识别问题。\n'
ARTIFACT_HASHES = {**HASHES, f'{TAG}.md': hashlib.sha256(NOTES.encode()).hexdigest()}
WRITES = [WHEEL, SDIST, 'tag', 'release']


@dataclass
class Registry:
    """保留模拟远端状态，支持在写入前或写入后丢失响应。"""

    dist: Path
    files: dict[str, str] = field(default_factory=dict)
    tag: str = ''
    released: bool = False
    writes: list[str] = field(default_factory=list)
    fail: str = ''
    lost_response: str = ''
    notes: str | None = NOTES

    def query(self, url: str, *, timeout: int) -> BytesIO:
        assert url == f'https://pypi.org/pypi/autowsgr/{VERSION}/json'
        assert timeout > 0
        if self.fail == 'pypi':
            raise HTTPError(url, 503, 'Unavailable', Message(), None)
        if not self.files or self.fail == 'invisible':
            raise HTTPError(url, 404, 'Not Found', Message(), None)
        urls = [
            {'filename': name, 'digests': {'sha256': digest}, 'yanked': self.fail == 'yanked'}
            for name, digest in self.files.items()
        ]
        info = {'name': 'autowsgr', 'version': VERSION}
        return BytesIO(json.dumps({'info': info, 'urls': urls}).encode())

    def run(self, *args: str, cwd: Path | None = None) -> str:
        if args[:2] == ('git', 'ls-remote'):
            assert args[3:] == ('origin', f'refs/tags/{TAG}', f'refs/tags/{TAG}^{{}}')
            if self.fail == 'read-tag':
                raise CalledProcessError(128, args)
            return f'{self.tag}\trefs/tags/{TAG}' if self.tag else ''
        if args[:3] == ('gh', 'api', '--paginate'):
            if self.fail == 'read-release':
                raise CalledProcessError(1, args)
            if not self.released and self.fail not in {'draft', 'wrong-target'}:
                return ''
            return json.dumps(
                {
                    'draft': self.fail == 'draft',
                    'prerelease': False,
                    'target_commitish': OTHER if self.fail == 'wrong-target' else 'main',
                }
            )
        action = self.classify(args, cwd)
        if self.fail == action:
            raise CalledProcessError(1, args)
        if action in WRITES:
            self.writes.append(action)
            if action == 'tag':
                self.tag = SHA
            elif action == 'release':
                self.released = True
            else:
                self.files[action] = HASHES[action]
        if self.lost_response == action:
            raise CalledProcessError(1, args)
        return ''

    def classify(self, args: tuple[str, ...], cwd: Path | None) -> str:
        if args[:2] == ('uv', 'build'):
            assert cwd == self.dist.parents[1] / 'source'
            self.dist.mkdir(parents=True, exist_ok=True)
            for name in HASHES:
                (self.dist / name).write_bytes(name.encode())
            return 'build'
        if args[:3] == ('uv', 'publish', '--dry-run'):
            assert {Path(name).name for name in args[-2:]} == set(HASHES)
            assert not any(arg.endswith('.md') for arg in args)
            return 'validate'
        if args[:2] == ('uv', 'run'):
            assert '--isolated' in args
            assert '-I' in args
            assert str(self.dist / WHEEL) in args
            return 'install'
        if args[:2] == ('uv', 'publish'):
            assert '--token' not in args
            assert '--check-url' in args
            action = Path(args[-1]).name
            assert action not in self.files
            return action
        if args[:4] == ('gh', 'api', '--method', 'POST'):
            assert not self.tag
            assert self.files == HASHES
            assert f'ref=refs/tags/{TAG}' in args
            assert f'sha={SHA}' in args
            return 'tag'
        assert args[:4] == ('gh', 'release', 'create', TAG)
        assert '--verify-tag' in args
        assert args[args.index('--target') + 1] == SHA
        if self.notes is None:
            assert '--generate-notes' in args
            assert '--notes-file' not in args
        else:
            assert '--generate-notes' not in args
            path = Path(args[args.index('--notes-file') + 1])
            assert path.read_text(encoding='utf-8') == self.notes
        assert self.tag == SHA
        assert self.files == HASHES
        assert not self.released
        return 'release'


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    registry = Registry(tmp_path / 'release' / 'dist')
    source = tmp_path / 'source' / 'autowsgr'
    source.mkdir(parents=True)
    (source / '__init__.py').write_text(f'__version__ = "{VERSION}"', encoding='utf-8')
    changelog = tmp_path / 'source' / 'changelog'
    changelog.mkdir()
    (changelog / f'{TAG}.md').write_text(NOTES, encoding='utf-8')
    monkeypatch.setattr(release, 'run', registry.run)
    monkeypatch.setattr(release, 'urlopen', registry.query)
    monkeypatch.setattr(release.time, 'sleep', lambda _: None)
    monkeypatch.setenv('RUNNER_TEMP', str(tmp_path))
    monkeypatch.setenv('GITHUB_OUTPUT', str(tmp_path / 'outputs'))
    monkeypatch.setenv('TARGET_SHA', SHA)
    monkeypatch.setenv('GITHUB_SHA', SHA)
    monkeypatch.setenv('VERSION', VERSION)
    monkeypatch.setenv('HASHES', json.dumps(ARTIFACT_HASHES))
    monkeypatch.setenv('UV_PUBLISH_TOKEN', 'test-only')
    return registry


def publish() -> None:
    for stage in ('check', 'publish', 'finalize'):
        release.main(stage)


def test_repository_release_notes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR 合入前就检查真实源码版本和日志，预览不依赖 Actions 环境。"""
    root = Path(__file__).resolve().parents[3]
    monkeypatch.chdir(root)
    release.main('notes')
    path = root / 'changelog' / f'v{release.source_version(root)}.md'
    assert capsys.readouterr().out == path.read_text(encoding='utf-8')


def test_first_release_and_noop_retry(registry: Registry, tmp_path: Path) -> None:
    changelog = tmp_path / 'source' / 'changelog'
    (changelog / 'v2.1.9.md').write_text('上个版本', encoding='utf-8')
    release.main('build')
    outputs = dict(line.split('=', 1) for line in (tmp_path / 'outputs').read_text().splitlines())
    assert outputs['version'] == VERSION
    assert json.loads(outputs['hashes']) == ARTIFACT_HASHES
    # 发布任务只读下载的产物，不依赖当前工作树的正文。
    (changelog / f'{TAG}.md').unlink()
    publish()
    assert registry.writes == WRITES
    registry.writes.clear()
    publish()
    assert not registry.writes


@pytest.mark.parametrize('problem', ['empty', 'wrong-version', 'missing-directory'])
def test_invalid_notes_stop_before_publication(
    registry: Registry, tmp_path: Path, problem: str
) -> None:
    path = tmp_path / 'source' / 'changelog' / f'{TAG}.md'
    if problem == 'empty':
        path.write_text(' \n', encoding='utf-8')
    elif problem == 'wrong-version':
        path.rename(path.with_name('v2.1.9.md'))
    else:
        path.unlink()
        path.parent.rmdir()
    with pytest.raises((ValueError, FileNotFoundError), match=TAG):
        release.main('build')
    assert not (tmp_path / 'outputs').exists()
    assert not registry.writes


def test_repair_release_before_changelog(
    registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('GITHUB_SHA', OTHER)
    path = tmp_path / 'source' / 'changelog' / f'{TAG}.md'
    path.unlink()
    # 新流程下的历史版本仍必须有对应日志。
    with pytest.raises(FileNotFoundError):
        release.main('build')
    path.parent.rmdir()
    registry.notes = None
    registry.tag = SHA
    registry.files.update(HASHES)
    release.main('build')
    outputs = dict(line.split('=', 1) for line in (tmp_path / 'outputs').read_text().splitlines())
    monkeypatch.setenv('HASHES', outputs['hashes'])
    publish()
    assert registry.writes == ['release']


@pytest.mark.parametrize('remove', [True, False])
def test_modified_notes_stop_all_writes(registry: Registry, remove: bool) -> None:
    release.main('build')
    path = registry.dist.parent / f'{TAG}.md'
    if remove:
        path.unlink()
    else:
        path.write_text('已修改', encoding='utf-8')
    with pytest.raises(RuntimeError, match='differ'):
        publish()
    assert not registry.writes


@pytest.mark.parametrize('failure', ['build', 'validate', 'install'])
def test_build_failure(registry: Registry, failure: str, tmp_path: Path) -> None:
    registry.fail = failure
    with pytest.raises(CalledProcessError):
        release.main('build')
    assert not registry.writes
    assert not (tmp_path / 'outputs').exists()
    registry.fail = ''
    release.main('build')
    publish()
    assert registry.writes == WRITES


@pytest.mark.parametrize('failure', WRITES)
@pytest.mark.parametrize('after_write', [False, True])
def test_resume_after_failure(registry: Registry, failure: str, after_write: bool) -> None:
    release.main('build')
    if after_write:
        registry.lost_response = failure
    else:
        registry.fail = failure
    with pytest.raises(CalledProcessError):
        publish()
    assert registry.writes == WRITES[: WRITES.index(failure) + int(after_write)]
    registry.fail = registry.lost_response = ''
    publish()
    assert registry.writes == WRITES


@pytest.mark.parametrize('released', [False, True])
@pytest.mark.parametrize('existing', [None, WHEEL, SDIST])
def test_repair_old_tag(registry: Registry, released: bool, existing: str | None) -> None:
    registry.tag = SHA
    registry.released = released
    if existing:
        registry.files[existing] = HASHES[existing]
    release.main('build')
    publish()
    assert registry.writes == [name for name in (WHEEL, SDIST) if name != existing] + (
        [] if released else ['release']
    )


@pytest.mark.parametrize('failure', ['read-tag', 'read-release', 'pypi', 'draft', 'wrong-target'])
def test_failed_query_or_draft_stops_all_writes(registry: Registry, failure: str) -> None:
    release.main('build')
    registry.fail = failure
    with pytest.raises((CalledProcessError, HTTPError, RuntimeError)):
        publish()
    assert not registry.writes


def test_tag_conflict_at_build_and_after_preflight(registry: Registry) -> None:
    registry.tag = OTHER
    with pytest.raises(RuntimeError, match='points to'):
        release.main('build')
    registry.tag = ''
    release.main('check')
    registry.tag = OTHER
    with pytest.raises(RuntimeError, match='points to'):
        release.main('publish')
    assert not registry.writes


def test_annotated_tag_uses_peeled_commit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    output = f'{OTHER}\trefs/tags/{TAG}\n{SHA}\trefs/tags/{TAG}^{{}}'
    monkeypatch.setattr(release, 'run', lambda *_: output)
    assert release.Release(VERSION, SHA, tmp_path).check_tag()
    with pytest.raises(RuntimeError, match='points to'):
        release.Release(VERSION, OTHER, tmp_path).check_tag()


def test_tag_conflict_after_upload_stops_release(registry: Registry) -> None:
    release.main('build')
    release.main('check')
    release.main('publish')
    registry.tag = OTHER
    with pytest.raises(RuntimeError, match='points to'):
        release.main('finalize')
    assert registry.writes == [WHEEL, SDIST]


def test_restore_missing_tag_only(registry: Registry) -> None:
    registry.files.update(HASHES)
    registry.released = True
    release.main('build')
    publish()
    assert registry.writes == ['tag']


@pytest.mark.parametrize('failure', ['different-hash', 'yanked', 'modified-build', 'extra-file'])
def test_conflicting_files_stop_all_writes(registry: Registry, failure: str) -> None:
    release.main('build')
    registry.fail = failure
    if failure == 'modified-build':
        (registry.dist / WHEEL).write_bytes(b'changed')
    elif failure == 'extra-file':
        (registry.dist / 'other.whl').touch()
    else:
        registry.files[SDIST] = HASHES[SDIST] if failure == 'yanked' else '0' * 64
    with pytest.raises(RuntimeError, match=r'Expected exactly|differ|Conflicting'):
        publish()
    assert not registry.writes


def test_verify_before_tagging(registry: Registry) -> None:
    release.main('build')
    registry.fail = 'invisible'
    with pytest.raises(RuntimeError, match='still missing'):
        publish()
    assert registry.writes == [WHEEL, SDIST]
    registry.fail = ''
    publish()
    assert registry.writes == WRITES


def test_token_only_needed_for_missing_files(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    release.main('build')
    monkeypatch.delenv('UV_PUBLISH_TOKEN')
    with pytest.raises(RuntimeError, match='PYPI_API_TOKEN'):
        publish()
    assert not registry.writes
    registry.files.update(HASHES)
    publish()
    assert registry.writes == ['tag', 'release']


def test_workflow_separates_build_from_privileged_release() -> None:
    root = Path(__file__).resolve().parents[3]
    script = Path(release.__file__).resolve().relative_to(root).as_posix()
    workflow = root / '.github/workflows/release.yml'
    config = yaml.safe_load(workflow.read_text(encoding='utf-8'))
    build = config['jobs']['build']
    publish_job = config['jobs']['release']
    assert config['permissions'] == {'contents': 'read'}
    assert 'permissions' not in build
    assert 'secrets.' not in str(build)
    assert publish_job['needs'] == 'build'
    assert 'needs.build.outputs.version' in publish_job['concurrency']['group']
    assert publish_job['concurrency']['cancel-in-progress'] is False
    assert 'needs.build.outputs.artifact' in str(publish_job['steps'])
    upload = next(step for step in build['steps'] if step.get('id') == 'upload')
    download = next(
        step for step in publish_job['steps'] if 'download-artifact' in step.get('uses', '')
    )
    assert upload['with']['path'] == download['with']['path'] == '${{ runner.temp }}/release'
    # 有写权限的任务只检出解释器版本和实际测试的发布脚本，四个阶段都用隔离模式。
    checkout = next(
        step
        for step in publish_job['steps']
        if step.get('uses', '').startswith('actions/checkout@')
    )
    assert checkout['with']['sparse-checkout-cone-mode'] is False
    assert checkout['with']['sparse-checkout'].splitlines() == ['/.python-version', f'/{script}']
    invoke = f'uv run --no-project python -I {script}'
    build_step = next(step for step in build['steps'] if step.get('id') == 'build')
    assert build_step['run'] == f'{invoke} build'
    commands = [step for step in publish_job['steps'] if 'run' in step]
    assert [step['run'] for step in commands] == [
        f'{invoke} {stage}' for stage in ('check', 'publish', 'finalize')
    ]
    assert 'secrets.PYPI_API_TOKEN' in commands[1]['env']['UV_PUBLISH_TOKEN']
    assert all('secrets.' not in str(step) for step in commands if step != commands[1])
