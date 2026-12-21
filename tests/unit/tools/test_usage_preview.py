"""使用技能的离线预览必须与正式配置和计划解析结果一致。"""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest

from autowsgr.emulator import ScrcpyController


_SCRIPT = Path(__file__).resolve().parents[3] / '.agents/skills/autowsgr-usage/scripts/preview.py'
_BASE = """\
emulator:
  type: 其他
  serial: emulator-5578
  path: private/emulator.exe
account:
  game_app: 小米
"""


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    def reject_connection(*_args: object) -> None:
        pytest.fail('预览不得连接设备')

    monkeypatch.setattr(ScrcpyController, 'connect', reject_connection)
    monkeypatch.chdir(tmp_path)
    path = tmp_path / 'local.yaml'
    monkeypatch.setattr(sys, 'argv', [str(_SCRIPT), '--config', str(path)])
    return path


def test_preview_resolves_defaults_and_plan(
    config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    content = _BASE + 'daily_automation:\n  normal_fight_tasks: [[1周常, 3]]\n'
    config.write_text(content, encoding='utf-8')
    runpy.run_path(str(_SCRIPT), run_name='__main__')
    output = capsys.readouterr().out
    assert 'emulator-5578' not in output
    assert 'private' not in output
    data = json.loads(output)
    assert data['game_app'] == '小米'
    assert data['emulator_auto_restart'] is False
    assert data['emulator_max_fps'] == 0
    assert data['dock_full_mode'] == 1
    assert data['dock_full_action'] == 'destroy'
    assert data['daily_automation']['auto_battle'] is True
    assert data['daily_automation']['battle_type'] == '困难自动'
    (task,) = data['daily_automation']['normal_fight_tasks']
    assert task['times'] is None
    assert task['unlimited'] is True
    assert task['fleet_id'] == 3
    assert task['fleet_source'] == 'plan_fleet'
    assert task['grades'] == {'B': 'S'}
    assert config.read_text(encoding='utf-8') == content


def test_preview_frame_limit(config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config.write_text(_BASE.replace('type: 其他', 'type: 其他\n  max_fps: 30'), encoding='utf-8')
    runpy.run_path(str(_SCRIPT), run_name='__main__')
    output = capsys.readouterr().out
    assert json.loads(output)['emulator_max_fps'] == 30
    assert 'emulator-5578' not in output


def test_preview_restart_opt_in(config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config.write_text(
        _BASE.replace('type: 其他', 'type: 雷电\n  auto_restart: true'), encoding='utf-8'
    )
    runpy.run_path(str(_SCRIPT), run_name='__main__')
    output = capsys.readouterr().out
    assert json.loads(output)['emulator_auto_restart'] is True
    assert 'emulator-5578' not in output
    assert 'private' not in output


def test_preview_decisive_resume_only(config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config.write_text(
        _BASE
        + 'bathroom_count: 3\nquick_repair_threshold_seconds: 180\ndecisive_battle:\n  allow_reset: false\n',
        encoding='utf-8',
    )
    runpy.run_path(str(_SCRIPT), run_name='__main__')
    data = json.loads(capsys.readouterr().out)
    assert data['bathroom_count'] == 3
    assert data['quick_repair_threshold_seconds'] == 180
    assert data['decisive_battle']['allow_reset'] is False
    assert data['decisive_battle']['decisive_rounds'] == 1
    assert data['daily_automation'] is None


def test_preview_only_selected_plan(
    config: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config.write_text(
        _BASE
        + 'dock_full_mode: 0\nplan_root: custom\ndaily_automation:\n  normal_fight_tasks: [不存在]\n',
        encoding='utf-8',
    )
    folder = Path('custom/event')
    folder.mkdir(parents=True)
    (folder / 'E1炸鱼.yaml').write_text(
        'event: "20260930"\nchapter: H\nmap: 1b\nfleet_id: 1\nselected_nodes: [B]\n'
        'repair_mode: [2, 1, 2, 2, 2, 2]\n',
        encoding='utf-8',
    )
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--plan', 'E1炸鱼', '--fleet-id', '3'])
    runpy.run_path(str(_SCRIPT), run_name='__main__')
    data = json.loads(capsys.readouterr().out)
    assert data['dock_full_mode'] == 0
    assert data['dock_full_action'] == 'disable'
    assert data['plan']['chapter'] == 'H'
    assert data['plan']['map'] == '1b'
    assert data['plan']['fleet_id'] == 3
    assert data['plan']['fleet_source'] == 'none'
    assert data['plan']['selected_nodes'] == ['B']
    assert data['plan']['repair_mode'] == 1
    assert 'daily_automation' not in data


def test_missing_config_or_active_plan_fails(config: Path) -> None:
    with pytest.raises(FileNotFoundError):
        runpy.run_path(str(_SCRIPT), run_name='__main__')
    config.write_text(
        _BASE + 'daily_automation:\n  normal_fight_tasks: [不存在]\n', encoding='utf-8'
    )
    with pytest.raises(FileNotFoundError, match='不存在'):
        runpy.run_path(str(_SCRIPT), run_name='__main__')


def test_fleet_override_requires_single_plan(config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config.write_text(_BASE, encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--fleet-id', '2'])
    with pytest.raises(SystemExit, match='2'):
        runpy.run_path(str(_SCRIPT), run_name='__main__')


def test_preview_rejects_unselectable_fleet(config: Path) -> None:
    config.write_text(
        _BASE + 'daily_automation:\n  normal_fight_tasks: [[1周常, 5]]\n', encoding='utf-8'
    )
    with pytest.raises(ValueError, match='无法选择'):
        runpy.run_path(str(_SCRIPT), run_name='__main__')
