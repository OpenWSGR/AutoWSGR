"""示例只按明确指定的个人配置执行决战，不连接真实设备。"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from autowsgr.infra import DecisiveConfig
from autowsgr.ops import DecisiveResult


_SCRIPT = Path(__file__).resolve().parents[3] / 'examples/decisive.py'


@pytest.fixture
def launch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> MagicMock:
    startup = MagicMock()
    monkeypatch.setattr('autowsgr.scheduler.launch', startup)
    monkeypatch.setattr(sys, 'argv', [str(_SCRIPT), '--config', str(tmp_path / 'local.yaml')])
    return startup


def test_missing_file_does_not_launch(launch: MagicMock) -> None:
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(_SCRIPT), run_name='__main__')
    assert exit_info.value.code == 2
    launch.assert_not_called()


@pytest.mark.parametrize(
    ('results', 'status'),
    [
        ([DecisiveResult.CHAPTER_CLEAR] * 2, 0),
        ([DecisiveResult.CHAPTER_CLEAR, DecisiveResult.LEAVE], 1),
        ([DecisiveResult.STOPPED], 1),
        ([DecisiveResult.ERROR], 1),
    ],
)
def test_example_obeys_config_and_reports_incomplete_runs(
    launch: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    results: list[DecisiveResult],
    status: int,
) -> None:
    path = tmp_path / 'local.yaml'
    path.touch()
    ctx = launch.return_value
    config = ctx.config.decisive_battle = DecisiveConfig(
        chapter=1, decisive_rounds=2, allow_reset=False
    )
    factory = MagicMock()
    factory.return_value.run_for_times.return_value = results
    monkeypatch.setattr('autowsgr.ops.DecisiveController', factory)
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(_SCRIPT), run_name='__main__')
    assert exit_info.value.code == status
    launch.assert_called_once_with(path, ensure_game=False)
    ctx.config.model_copy.assert_called_once_with(update={'daily_automation': None})
    factory.assert_called_once_with(ctx, config, user_config=ctx.config.model_copy.return_value)
    factory.return_value.run_for_times.assert_called_once_with(2)
    ctx.ctrl.disconnect.assert_called_once_with()
