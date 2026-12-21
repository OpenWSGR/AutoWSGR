"""离线运行发布脚本各阶段。拦截所有 CLI 和 HTTP 调用，绝不连接真实仓库或 PyPI。"""

import hashlib
import importlib.metadata
import json
from email.message import Message
from io import BytesIO
from pathlib import Path
from subprocess import CalledProcessError
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
import yaml

import autowsgr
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
RELEASE = json.dumps({'draft': False, 'prerelease': False, 'target_commitish': 'main'})
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Mock:
    command = Mock(return_value='')
    monkeypatch.setattr(release, 'run', command)
    return command


@pytest.fixture
def pypi(monkeypatch: pytest.MonkeyPatch) -> Mock:
    query = Mock()
    monkeypatch.setattr(release, 'urlopen', query)
    monkeypatch.setattr(release.time, 'sleep', lambda _: None)
    return query


def response(*names: str, yanked: bool = False, digest: str | None = None) -> BytesIO:
    files = [
        {'filename': name, 'digests': {'sha256': digest or HASHES.get(name)}, 'yanked': yanked}
        for name in names
    ]
    info = {'name': 'autowsgr', 'version': VERSION}
    return BytesIO(json.dumps({'info': info, 'urls': files}).encode())


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / 'source'
    (root / 'autowsgr').mkdir(parents=True)
    (root / 'autowsgr/__init__.py').write_text(f'__version__ = "{VERSION}"', encoding='utf-8')
    (root / 'changelog').mkdir()
    (root / 'changelog' / f'{TAG}.md').write_text(NOTES, encoding='utf-8')
    dist = tmp_path / 'release' / 'dist'
    dist.mkdir(parents=True)
    for name in HASHES:
        (dist / name).write_bytes(name.encode())
    monkeypatch.setattr(autowsgr, '__version__', VERSION)
    monkeypatch.setattr(importlib.metadata, 'version', lambda _: VERSION)
    monkeypatch.setenv('RUNNER_TEMP', str(tmp_path))
    monkeypatch.setenv('GITHUB_OUTPUT', str(tmp_path / 'outputs'))
    monkeypatch.setenv('TARGET_SHA', SHA)
    monkeypatch.setenv('GITHUB_SHA', SHA)
    return root


@pytest.fixture
def prepared(source: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    release.main('prepare')
    output = source.parent / 'outputs'
    values = dict(line.split('=', 1) for line in output.read_text().splitlines())
    assert values['version'] == VERSION
    assert json.loads(values['hashes']) == ARTIFACT_HASHES
    monkeypatch.setenv('VERSION', values['version'])
    monkeypatch.setenv('HASHES', values['hashes'])
    output.unlink()
    return source.parent / 'release'


def test_repository_release_notes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR 合入前就检查真实源码版本和日志，预览不依赖 Actions 环境。"""
    monkeypatch.chdir(ROOT)
    release.main('notes')
    path = ROOT / 'changelog' / f'v{release.source_version(ROOT)}.md'
    assert capsys.readouterr().out == path.read_text(encoding='utf-8')


@pytest.mark.parametrize('problem', ['empty', 'wrong-version', 'missing-directory', 'wrong-wheel'])
def test_invalid_build_stops_before_publication(
    source: Path,
    problem: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = source / 'changelog' / f'{TAG}.md'
    if problem == 'empty':
        path.write_text(' \n', encoding='utf-8')
    elif problem == 'wrong-version':
        path.rename(path.with_name('v2.1.9.md'))
    elif problem == 'missing-directory':
        path.unlink()
        path.parent.rmdir()
    else:
        monkeypatch.setattr(importlib.metadata, 'version', lambda _: '2.1.9')
    with pytest.raises((ValueError, FileNotFoundError), match=f'{TAG}|wheel version'):
        release.main('prepare')
    assert not (source.parent / 'outputs').exists()


def test_only_historical_commits_without_changelog_use_generated_notes(
    source: Path,
    monkeypatch: pytest.MonkeyPatch,
    cli: Mock,
) -> None:
    monkeypatch.setenv('GITHUB_SHA', OTHER)
    path = source / 'changelog' / f'{TAG}.md'
    path.unlink()
    with pytest.raises(FileNotFoundError):
        release.main('prepare')
    path.parent.rmdir()
    release.main('prepare')
    assert not (source.parent / 'release' / path.name).exists()
    cli.side_effect = ['', '', 'url', f'{SHA} refs/tags/{TAG}', RELEASE]
    release.finalize(TAG, SHA, source.parent / 'release' / path.name)
    assert '--generate-notes' in cli.call_args_list[2].args


@pytest.mark.parametrize('name', [f'{TAG}.md', f'dist/{WHEEL}', 'dist/extra.whl'])
@pytest.mark.parametrize('stage', ['check', 'finalize'])
def test_modified_artifacts_stop_before_remote_access(
    prepared: Path,
    name: str,
    stage: str,
    cli: Mock,
    pypi: Mock,
) -> None:
    (prepared / name).write_bytes(b'changed')
    with pytest.raises((RuntimeError, ValueError), match=r'Expected exactly|differ'):
        release.main(stage)
    cli.assert_not_called()
    pypi.assert_not_called()


@pytest.mark.parametrize('files', [(), (WHEEL,), (SDIST,), (WHEEL, SDIST)])
def test_preflight_checks_pypi_even_for_existing_release(
    prepared: Path,
    pypi: Mock,
    cli: Mock,
    files: tuple[str, ...],
) -> None:
    cli.side_effect = [f'{SHA} refs/tags/{TAG}', RELEASE]
    if files:
        pypi.return_value = response(*files)
    else:
        pypi.side_effect = HTTPError('', 404, 'Not Found', Message(), None)
    release.main('check')
    pypi.assert_called_once_with(f'https://pypi.org/pypi/autowsgr/{VERSION}/json', timeout=30)
    assert (prepared.parent / 'outputs').read_text().strip() == (
        'upload=false' if len(files) == 2 else 'upload=true'
    )


@pytest.mark.parametrize('problem', ['yanked', 'unexpected', 'different-hash', 'unavailable'])
def test_conflicting_files_or_failed_query_stop_publication(
    prepared: Path,
    pypi: Mock,
    cli: Mock,
    problem: str,
) -> None:
    if problem == 'unavailable':
        pypi.side_effect = HTTPError('', 503, 'Unavailable', Message(), None)
    elif problem == 'unexpected':
        pypi.return_value = response(WHEEL, 'unexpected.whl')
    elif problem == 'different-hash':
        pypi.return_value = response(SDIST, digest='0' * 64)
    else:
        pypi.return_value = response(SDIST, yanked=True)
    with pytest.raises((RuntimeError, HTTPError)):
        release.main('check')
    assert not (prepared.parent / 'outputs').exists()
    cli.assert_not_called()


@pytest.mark.parametrize(
    'problem', ['read-tag', 'read-release', 'wrong-target', 'draft', 'prerelease']
)
def test_github_conflict_or_error_blocks_upload(
    prepared: Path,
    pypi: Mock,
    cli: Mock,
    problem: str,
) -> None:
    pypi.return_value = response(WHEEL)
    error = CalledProcessError(1, ['query'])
    info = json.loads(RELEASE)
    if problem == 'wrong-target':
        info['target_commitish'] = OTHER
    else:
        info[problem] = True
    cli.side_effect = [
        error if problem == 'read-tag' else '',
        error if problem == 'read-release' else json.dumps(info),
    ]
    with pytest.raises((RuntimeError, CalledProcessError)):
        release.main('check')
    assert not (prepared.parent / 'outputs').exists()


def test_annotated_tag_uses_peeled_commit(cli: Mock) -> None:
    refs = f'{OTHER}\trefs/tags/{TAG}\n{SHA}\trefs/tags/{TAG}^{{}}'
    cli.side_effect = [refs, '', refs]
    assert release.github_state(TAG, SHA) == (True, False)
    with pytest.raises(RuntimeError, match='points to'):
        release.github_state(TAG, OTHER)


@pytest.mark.usefixtures('prepared')
def test_wait_for_both_files_before_writing_github(pypi: Mock, cli: Mock) -> None:
    pypi.side_effect = lambda *_args, **_kwargs: response(WHEEL)
    with pytest.raises(RuntimeError, match='still missing'):
        release.main('finalize')
    cli.assert_not_called()
    pypi.side_effect = [response(WHEEL), response(WHEEL, SDIST)]
    cli.return_value = f'{OTHER} refs/tags/{TAG}'
    with pytest.raises(RuntimeError, match='points to'):
        release.main('finalize')
    assert cli.call_count == 1


@pytest.mark.parametrize(('tagged', 'released'), [(False, False), (True, False), (False, True)])
def test_resume_github_and_retry_without_rewriting(
    prepared: Path,
    pypi: Mock,
    cli: Mock,
    tagged: bool,
    released: bool,
) -> None:
    pypi.side_effect = [response(WHEEL, SDIST), response(WHEEL, SDIST)]
    ref = f'{SHA} refs/tags/{TAG}'
    # 模拟 GitHub 写入成功但响应丢失。下次执行应只读取状态。
    cli.side_effect = [
        ref if tagged else '',
        RELEASE if released else '',
        CalledProcessError(1, ['gh']),
    ]
    with pytest.raises(CalledProcessError):
        release.main('finalize')
    args = cli.call_args.args
    if released:
        assert args[:3] == ('gh', 'api', 'repos/{owner}/{repo}/git/refs')
        assert f'ref=refs/tags/{TAG}' in args
        assert f'sha={SHA}' in args
    else:
        assert args[:4] == ('gh', 'release', 'create', TAG)
        assert args[args.index('--target') + 1] == SHA
        assert '--verify-tag' not in args
        notes = Path(args[args.index('--notes-file') + 1])
        assert notes == prepared / f'{TAG}.md'
        assert notes.read_text(encoding='utf-8') == NOTES
    cli.reset_mock()
    cli.side_effect = [ref, RELEASE]
    release.main('finalize')
    assert cli.call_args_list[0].args[:2] == ('git', 'ls-remote')
    assert cli.call_args_list[1].args[:3] == ('gh', 'api', '--paginate')


def test_workflow_separates_build_from_privileged_release() -> None:
    script = Path(release.__file__).resolve().relative_to(ROOT).as_posix()
    workflow = ROOT / '.github/workflows/release.yml'
    config = yaml.safe_load(workflow.read_text(encoding='utf-8'))
    build = config['jobs']['build']
    publish_job = config['jobs']['release']
    assert config['permissions'] == {'contents': 'read'}
    assert 'permissions' not in build
    assert 'environment' not in build
    assert 'secrets.' not in str(config)
    assert publish_job['if'] == (
        "github.repository == 'OpenWSGR/AutoWSGR' && github.ref == 'refs/heads/main'"
    )
    assert publish_job['environment'] == 'pypi'
    assert publish_job['permissions'] == {'contents': 'write', 'id-token': 'write'}
    assert publish_job['needs'] == 'build'
    assert 'needs.build.outputs.version' in publish_job['concurrency']['group']
    assert publish_job['concurrency']['cancel-in-progress'] is False
    assert 'needs.build.outputs.artifact' in str(publish_job['steps'])
    upload = next(step for step in build['steps'] if step.get('id') == 'upload')
    download = next(
        step for step in publish_job['steps'] if 'download-artifact' in step.get('uses', '')
    )
    assert upload['with']['path'] == download['with']['path'] == '${{ runner.temp }}/release'
    assert download['with']['digest-mismatch'] == 'error'
    assert config['env']['RELEASE_SCRIPT'] == script
    build_commands = [step['run'] for step in build['steps'] if 'run' in step]
    assert 'git merge-base --is-ancestor' in build_commands[0]
    assert 'uv build' in build_commands[1]
    assert 'uv publish --dry-run --trusted-publishing never' in build_commands[1]
    assert '--isolated' in build_commands[2]
    assert 'python -I "$RELEASE_SCRIPT" prepare' in build_commands[2]
    checkout = publish_job['steps'][0]['with']
    assert checkout['sparse-checkout-cone-mode'] is False
    assert checkout['sparse-checkout'].splitlines() == ['/.python-version', f'/{script}']
    check, upload, finish = [step for step in publish_job['steps'] if 'run' in step]
    assert check['run'].endswith('python -I "$RELEASE_SCRIPT" check')
    assert finish['run'].endswith('python -I "$RELEASE_SCRIPT" finalize')
    assert check['env'] == finish['env'] == {'GH_TOKEN': '${{ github.token }}'}
    assert upload['if'] == "steps.check.outputs.upload == 'true'"
    assert 'UV_PUBLISH_TOKEN' not in str(config)
    assert not upload.get('continue-on-error')
    assert 'uv publish --no-config --trusted-publishing always' in upload['run']
    assert '--check-url https://pypi.org/simple "$RUNNER_TEMP"/release/dist/*' in upload['run']
