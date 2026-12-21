"""各阶段只补齐缺失的发布状态。由 release.yml 在隔离的构建和发布 job 中调用。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen


def run(*args: str, cwd: Path | None = None) -> str:
    # 只调用固定的 CLI，参数以独立字符串传递，不经过 shell。
    return subprocess.run(  # noqa: S603
        args, cwd=cwd, check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def source_version(source: Path) -> str:
    init = (source / 'autowsgr/__init__.py').read_text(encoding='utf-8')
    match = re.search(r"""^__version__\s*=\s*['"]([^'"]+)['"]""", init, re.MULTILINE)
    if not match:
        raise ValueError('Missing __version__ in autowsgr/__init__.py')
    return match[1]


def release_notes(source: Path, version: str) -> str:
    path = source / 'changelog' / f'v{version}.md'
    text = path.read_text(encoding='utf-8')
    if not text.strip():
        raise ValueError(f'Empty release notes: {path}')
    return text


@dataclass(frozen=True)
class Release:
    version: str
    sha: str
    dist: Path

    def __post_init__(self) -> None:
        if not re.fullmatch(r'[0-9][a-z0-9]*(?:\.[a-z0-9]+)*', self.version):
            raise ValueError(f'Invalid release version: {self.version!r}')
        if not re.fullmatch(r'[0-9a-f]{40}', self.sha):
            raise ValueError(f'Expected a full commit SHA: {self.sha!r}')

    @property
    def tag(self) -> str:
        return f'v{self.version}'

    @property
    def wheel(self) -> str:
        return f'autowsgr-{self.version}-py3-none-any.whl'

    @property
    def notes(self) -> Path:
        return self.dist.parent / f'{self.tag}.md'

    def artifact_hashes(self) -> dict[str, str]:
        expected = {self.wheel, f'autowsgr-{self.version}.tar.gz'}
        files = sorted(self.dist.iterdir())
        if {path.name for path in files} != expected:
            raise RuntimeError(f'Expected exactly {sorted(expected)} in {self.dist}')
        if self.notes.is_file():
            files.append(self.notes)
        hashes = {}
        for path in files:
            with path.open('rb') as file:
                hashes[path.name] = hashlib.file_digest(file, 'sha256').hexdigest()
        return hashes

    def check_tag(self) -> bool:
        """ls-remote 无匹配时成功且输出为空。网络、权限等错误必须终止发布。"""
        ref = f'refs/tags/{self.tag}'
        output = run('git', 'ls-remote', '--tags', 'origin', ref, f'{ref}^{{}}')
        if not output:
            return False
        refs = {name: oid for oid, name in (line.split() for line in output.splitlines())}
        # annotated tag 的 ref 指向 tag 对象，^{} 才是实际提交。
        commit = refs.get(f'{ref}^{{}}', refs[ref])
        if commit != self.sha:
            raise RuntimeError(f'{self.tag} points to {commit}, expected {self.sha}')
        return True

    def check_release(self) -> bool:
        # 查询完整列表，包括草稿。只有成功查询且没有匹配项才允许创建。
        state = run(
            'gh',
            'api',
            '--paginate',
            'repos/{owner}/{repo}/releases?per_page=100',
            '--jq',
            f'.[] | select(.tag_name == "{self.tag}") | {{draft, prerelease, target_commitish}}',
        )
        if not state:
            return False
        info = json.loads(state)
        if info['draft'] or info['prerelease']:
            raise RuntimeError(f'Found a draft or prerelease for {self.tag}')
        # 旧流程通常记录分支名，新流程记录完整 SHA。不能用分支当前的 HEAD 替代旧标签。
        target = info['target_commitish']
        if re.fullmatch(r'[0-9a-f]{40}', target) and target != self.sha:
            raise RuntimeError(f'GitHub Release {self.tag} targets {target}, expected {self.sha}')
        return True

    def missing_files(self, hashes: dict[str, str]) -> list[str]:
        """先检查所有已有文件，避免上传一个文件后才发现另一个同名文件冲突。"""
        url = f'https://pypi.org/pypi/autowsgr/{self.version}/json'
        try:
            with urlopen(url, timeout=30) as response:
                data = json.load(response)
        except HTTPError as exc:
            if exc.code == 404:
                return list(hashes)
            raise

        if (
            data['info']['name'].lower() != 'autowsgr'
            or data['info']['version'] != self.version
            or not data['urls']
        ):
            raise RuntimeError(f'Unexpected PyPI response for {self.tag}')
        missing = hashes.copy()
        for file in data['urls']:
            name = file['filename']
            if file['yanked'] or name not in missing or file['digests']['sha256'] != missing[name]:
                raise RuntimeError(f'Conflicting or yanked PyPI file: {name}')
            del missing[name]
        return list(missing)

    def publish(self, hashes: dict[str, str]) -> None:
        missing = self.missing_files(hashes)
        if not missing:
            print(f'PyPI already has both verified files for {self.tag}')
            return
        if not os.environ.get('UV_PUBLISH_TOKEN'):
            raise RuntimeError('Missing PYPI_API_TOKEN')
        for name in missing:
            self.check_tag()
            run(
                'uv',
                'publish',
                '--no-config',
                '--trusted-publishing',
                'never',
                '--check-url',
                'https://pypi.org/simple',
                str(self.dist / name),
            )

    def finalize(self, hashes: dict[str, str]) -> None:
        # PyPI 的索引可能稍晚才更新。仅等待缺失文件，查询错误和冲突立即失败。
        for delay in (0, 2, 4, 8, 16):
            if delay:
                time.sleep(delay)
            if not (missing := self.missing_files(hashes)):
                break
        else:
            raise RuntimeError(f'PyPI still missing {missing}')

        released = self.check_release()
        if not self.check_tag():
            run(
                'gh',
                'api',
                '--method',
                'POST',
                'repos/{owner}/{repo}/git/refs',
                '-f',
                f'ref=refs/tags/{self.tag}',
                '-f',
                f'sha={self.sha}',
            )
        if not self.check_tag():
            raise RuntimeError(f'Cannot verify remote tag {self.tag}')
        if not released:
            notes = (
                ('--notes-file', str(self.notes)) if self.notes.is_file() else ('--generate-notes',)
            )
            url = run(
                'gh',
                'release',
                'create',
                self.tag,
                '--verify-tag',
                '--target',
                self.sha,
                '--title',
                f'AutoWSGR {self.version}',
                *notes,
            )
            print(url)
            if not self.check_release():
                raise RuntimeError(f'Cannot verify GitHub Release for {self.tag}')
        print(f'Verified PyPI files and completed GitHub release for {self.tag} ({self.sha})')


def build(source: Path, dist: Path, sha: str) -> None:
    release = Release(source_version(source), sha, dist)
    # 仅手动补发尚未引入更新日志的历史提交时沿用 GitHub 自动生成的说明。
    if sha == os.environ['GITHUB_SHA'] or (source / 'changelog').exists():
        notes = release_notes(source, release.version)
        release.notes.parent.mkdir(exist_ok=True)
        release.notes.write_text(notes, encoding='utf-8', newline='\n')
    run('uv', 'build', '--no-create-gitignore', '--out-dir', str(dist), cwd=source)
    hashes = release.artifact_hashes()
    run(
        'uv',
        'publish',
        '--dry-run',
        '--trusted-publishing',
        'never',
        *(str(path) for path in sorted(dist.iterdir())),
    )
    # -I 防止工作区源码遮蔽安装后的包。
    run(
        'uv',
        'run',
        '--isolated',
        '--no-project',
        '--with',
        str(dist / release.wheel),
        'python',
        '-I',
        '-c',
        'import autowsgr, sys\n'
        'from importlib.metadata import version\n'
        'if not autowsgr.__version__ == version("autowsgr") == sys.argv[1]:\n'
        '    sys.exit("Installed wheel version differs from the source version")',
        release.version,
    )
    release.check_tag()
    with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
        print(f'version={release.version}', file=output)
        print(f'hashes={json.dumps(hashes)}', file=output)


def main(stage: str) -> None:
    if stage == 'notes':
        source = Path.cwd()
        print(release_notes(source, source_version(source)), end='')
        return
    temp = Path(os.environ['RUNNER_TEMP'])
    dist = temp / 'release' / 'dist'
    sha = os.environ['TARGET_SHA']
    if stage == 'build':
        build(temp / 'source', dist, sha)
        return
    release = Release(os.environ['VERSION'], sha, dist)
    hashes = release.artifact_hashes()
    if hashes != json.loads(os.environ['HASHES']):
        raise RuntimeError('Downloaded artifacts differ from the verified build')
    # 发布说明随包一起校验，但只有 dist 下的两个发行文件能进入 PyPI。
    hashes.pop(release.notes.name, None)
    if stage == 'check':
        release.check_tag()
        release.check_release()
    elif stage == 'publish':
        release.publish(hashes)
    elif stage == 'finalize':
        release.finalize(hashes)
    else:
        raise ValueError(f'Unknown release stage: {stage}')


if __name__ == '__main__':
    main(sys.argv[1])
