"""离线运行周检工作流的两个 Bash 步骤，以本地函数替代 uv 和 GitHub API。"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


WORKFLOW = Path(__file__).resolve().parents[3] / '.github/workflows/ship-metadata.yml'
pytestmark = pytest.mark.skipif(
    sys.platform == 'win32' or not shutil.which('jq'), reason='需要 bash 和 jq'
)


def _step(tmp_path: Path, step: str, **env: str) -> tuple[int, str, str]:
    workflow = yaml.safe_load(WORKFLOW.read_bytes())
    job = workflow['jobs']['check']
    script = next(item['run'] for item in job['steps'] if item.get('id') == step)
    output = tmp_path / 'output'
    summary = tmp_path / 'summary'
    output.write_bytes(b'')
    summary.write_bytes(b'')
    stubs = """
    uv() { echo "$KEY"; return "$RC"; }
    gh() {
      if [[ "$*" == *artifacts* ]]; then echo "$LIST"; else echo "$PRIOR"; fi
    }
    """
    # 只运行本仓固定步骤，测试输入均经环境变量传给替身。
    result = subprocess.run(  # noqa: S603
        ['/bin/bash', '-eo', 'pipefail', '-c', stubs + script],
        check=False,
        cwd=tmp_path,
        env={
            'PATH': os.environ['PATH'],
            'RUNNER_TEMP': str(tmp_path),
            'GITHUB_OUTPUT': str(output),
            'GITHUB_STEP_SUMMARY': str(summary),
            'GITHUB_REPOSITORY': 'OpenWSGR/AutoWSGR',
            'GITHUB_SERVER_URL': 'https://github.com',
            **env,
        },
    )
    return (
        result.returncode,
        output.read_text(encoding='utf-8'),
        summary.read_text(encoding='utf-8'),
    )


def test_only_validated_output_reaches_lookup(tmp_path: Path):
    key = 'candidate-' + 'f' * 64
    assert _step(tmp_path, 'check', RC='0', KEY='') == (0, '', '')
    assert _step(tmp_path, 'check', RC='1', KEY=key) == (0, f'name=ship-{key}\n', '')
    assert _step(tmp_path, 'check', RC='1', KEY=key + '\nother=value') == (1, '', '')
    assert _step(tmp_path, 'check', RC='2', KEY='') == (1, '', '')


def test_reuse_only_successful_main_reports(tmp_path: Path):
    name = 'ship-conflict-' + 'a' * 64
    artifact = {
        'id': 82,
        'workflow_run': {'head_branch': 'main', 'id': 31},
        'name': name,
        'expired': False,
    }
    prior = {
        'path': '.github/workflows/ship-metadata.yml',
        'head_branch': 'main',
        'event': 'schedule',
        'conclusion': 'success',
        'head_repository': {'full_name': 'OpenWSGR/AutoWSGR'},
    }

    def lookup(items: list, **overrides: str) -> tuple[int, str, str]:
        return _step(
            tmp_path,
            'lookup',
            NAME=name,
            LIST=json.dumps({'artifacts': items}),
            PRIOR=json.dumps(prior | overrides),
        )

    for malformed in ['{', '', '{}', '[]']:
        for listing, details in [
            (json.dumps({'artifacts': [artifact]}), malformed),
            (malformed, json.dumps(prior)),
        ]:
            assert _step(tmp_path, 'lookup', NAME=name, LIST=listing, PRIOR=details)[0] != 0
    assert '冲突' in lookup([])[2]
    assert lookup([artifact | {'expired': True}])[1] == ''
    assert lookup([artifact], event='pull_request')[1] == ''
    assert lookup([artifact], path='another.yml')[1] == ''
    assert lookup([artifact], conclusion='failure')[1] == ''
    code, flag, summary = lookup([artifact])
    assert code == 0
    assert flag == 'found=true\n'
    assert '/actions/runs/31/artifacts/82' in summary


def test_check_exact_main_before_checkout(tmp_path: Path):
    steps = yaml.safe_load(WORKFLOW.read_bytes())['jobs']['check']['steps']
    assert steps[0]['id'] == 'guard'
    assert _step(tmp_path, 'guard', GITHUB_REF='refs/heads/main')[0] == 0
    for ref in ['refs/heads/Main', 'refs/tags/main', 'refs/heads/topic']:
        assert _step(tmp_path, 'guard', GITHUB_REF=ref)[0] != 0
    assert (
        _step(
            tmp_path, 'guard', GITHUB_REF='refs/heads/main', GITHUB_REPOSITORY='openwsgr/autowsgr'
        )[0]
        != 0
    )


def test_only_this_runs_candidate_reaches_publisher(tmp_path: Path):
    workflow = yaml.safe_load(WORKFLOW.read_bytes())
    assert workflow['permissions'] == {'actions': 'read', 'contents': 'read'}
    check, publish = (workflow['jobs'][name] for name in ('check', 'publish'))
    assert 'permissions' not in check
    assert publish['permissions'] == {'contents': 'write', 'pull-requests': 'write'}
    assert publish['needs'] == 'check'
    assert "needs.check.outputs.candidate == 'true'" in publish['if']
    assert publish['steps'][0]['run'] == check['steps'][0]['run']
    assert publish['steps'][1]['with'] == {'ref': '${{ github.sha }}', 'persist-credentials': False}
    pair = check['steps'][-1]
    assert pair['if'] == "startsWith(steps.check.outputs.name, 'ship-candidate-')"
    assert _step(tmp_path, 'pair')[0] != 0
    (tmp_path / 'review').mkdir()
    (tmp_path / 'review/pair.env').write_bytes(b'names=YQ==\n')
    assert _step(tmp_path, 'pair') == (0, 'names=YQ==\ncandidate=true\n', '')
