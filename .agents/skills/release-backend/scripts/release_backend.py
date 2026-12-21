"""发布前核对版本与远端状态，PyPI 验收通过后再完成 GitHub Release。"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen


VERSION_PATTERN = r'[0-9][a-z0-9]*(?:\.[a-z0-9]+)*'


def source_version(source: Path) -> str:
    init = (source / 'autowsgr/__init__.py').read_text(encoding='utf-8')
    match = re.search(rf"""^__version__\s*=\s*['"]({VERSION_PATTERN})['"]""", init, re.MULTILINE)
    if not match:
        raise ValueError('Missing or invalid __version__ in autowsgr/__init__.py')
    return match[1]


def release_notes(source: Path, version: str) -> str:
    path = source / 'changelog' / f'v{version}.md'
    text = path.read_text(encoding='utf-8')
    if not text.strip():
        raise ValueError(f'Empty release notes: {path}')
    return text


def artifact_hashes(directory: Path, version: str) -> dict[str, str]:
    files = sorted((directory / 'dist').iterdir())
    expected = {f'autowsgr-{version}-py3-none-any.whl', f'autowsgr-{version}.tar.gz'}
    if {path.name for path in files} != expected:
        raise ValueError(f'Expected exactly {sorted(expected)} in dist')
    notes = directory / f'v{version}.md'
    if notes.is_file():
        files.append(notes)
    hashes = {}
    for path in files:
        with path.open('rb') as file:
            hashes[path.name] = hashlib.file_digest(file, 'sha256').hexdigest()
    return hashes


def prepare(source: Path, directory: Path) -> None:
    # 仅在只读构建任务的隔离环境中导入刚安装的 wheel。
    from importlib.metadata import version as installed_version

    import autowsgr

    version = source_version(source)
    if not autowsgr.__version__ == installed_version('autowsgr') == version:
        raise ValueError('Installed wheel version differs from the source version')
    if os.environ['TARGET_SHA'] == os.environ['GITHUB_SHA'] or (source / 'changelog').exists():
        notes = release_notes(source, version)
        (directory / f'v{version}.md').write_text(notes, encoding='utf-8', newline='\n')
    hashes = artifact_hashes(directory, version)
    with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
        print(f'version={version}', f'hashes={json.dumps(hashes)}', sep='\n', file=output)


def pypi_complete(version: str, expected: dict[str, str]) -> bool:
    """上传前一次核对所有已有文件，上传后要求两份发行文件均已可见。"""
    try:
        with urlopen(f'https://pypi.org/pypi/autowsgr/{version}/json', timeout=30) as response:
            data = json.load(response)
    except HTTPError as exc:
        if exc.code == 404:
            return False
        raise

    if (
        data['info']['name'].lower() != 'autowsgr'
        or data['info']['version'] != version
        or not data['urls']
    ):
        raise RuntimeError(f'Unexpected PyPI response for {version}')
    missing = expected.copy()
    for file in data['urls']:
        name = file['filename']
        if file['yanked'] or name not in missing or file['digests']['sha256'] != missing[name]:
            raise RuntimeError(f'Conflicting or yanked PyPI file: {name}')
        del missing[name]
    return not missing


def run(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()  # noqa: S603


def github_state(tag: str, sha: str) -> tuple[bool, bool]:
    """检查轻量或附注标签的实际提交，同时识别同名草稿。查询失败直接终止。"""
    ref = f'refs/tags/{tag}'
    raw = run('git', 'ls-remote', '--tags', 'origin', ref, f'{ref}^{{}}')
    refs = {name: oid for oid, name in (line.split() for line in raw.splitlines())}
    commit = refs.get(f'{ref}^{{}}', refs.get(ref))
    if raw and commit != sha:
        raise RuntimeError(f'{tag} points to {commit}, expected {sha}')
    state = run(
        'gh',
        'api',
        '--paginate',
        'repos/{owner}/{repo}/releases?per_page=100',
        '--jq',
        f'.[] | select(.tag_name == "{tag}") | {{draft, prerelease, target_commitish}}',
    )
    if state:
        info = json.loads(state)
        target = info['target_commitish']
        if (
            info['draft']
            or info['prerelease']
            or (re.fullmatch(r'[0-9a-f]{40}', target) and target != sha)
        ):
            raise RuntimeError(f'Conflicting GitHub Release for {tag}')
    return bool(commit), bool(state)


def finalize(tag: str, sha: str, notes: Path) -> None:
    tagged, released = github_state(tag, sha)
    if tagged and released:
        return
    if not released:
        # 只在补发尚无 changelog/ 的历史提交时由 GitHub 生成正文。
        args = ('--notes-file', str(notes)) if notes.is_file() else ('--generate-notes',)
        title = f'AutoWSGR {tag[1:]}'
        url = run('gh', 'release', 'create', tag, '--target', sha, '--title', title, *args)
        print(url)
    else:
        # 已有 Release 不改写正文，仅恢复缺失的标签。
        ref = f'refs/tags/{tag}'
        run('gh', 'api', 'repos/{owner}/{repo}/git/refs', '-f', f'ref={ref}', '-f', f'sha={sha}')
    if not all(github_state(tag, sha)):
        raise RuntimeError(f'Cannot verify GitHub Release and tag for {tag}')


def main(stage: str) -> None:
    if stage == 'notes':
        print(release_notes(Path.cwd(), source_version(Path.cwd())), end='')
        return
    temp = Path(os.environ['RUNNER_TEMP'])
    directory = temp / 'release'
    if stage == 'prepare':
        prepare(temp / 'source', directory)
        return
    version, sha = os.environ['VERSION'], os.environ['TARGET_SHA']
    if not re.fullmatch(VERSION_PATTERN, version) or not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise ValueError('Expected a valid version and a full commit SHA')
    tag = f'v{version}'
    notes = directory / f'{tag}.md'
    hashes = artifact_hashes(directory, version)
    if hashes != json.loads(os.environ['HASHES']):
        raise RuntimeError('Downloaded artifacts differ from the verified build')
    hashes.pop(notes.name, None)
    if stage == 'check':
        upload = not pypi_complete(version, hashes)
        github_state(tag, sha)
        with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
            print(f'upload={str(upload).lower()}', file=output)
    elif stage == 'finalize':
        for delay in (0, 2, 4, 8, 16):
            time.sleep(delay)
            if pypi_complete(version, hashes):
                finalize(tag, sha, notes)
                return
        raise RuntimeError(f'PyPI still missing files for {tag}')
    else:
        raise ValueError(f'Unknown release stage: {stage}')


if __name__ == '__main__':
    main(sys.argv[1])
