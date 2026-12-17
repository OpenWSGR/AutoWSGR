"""技能中的故障诊断入口应遵守设备和输入边界。"""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from unittest.mock import Mock, call

import pytest

import benchmark_ocr
import debug_screenshot
from autowsgr import emulator
from autowsgr.scheduler import Launcher

from tests.images import FIXTURES


_MEASURE = Path(__file__).resolve().parents[3] / '.agents/skills/emulator-debug/scripts/measure.py'
_IMAGE = FIXTURES / 'intensify-navigation/cetus-intensify-home-empty.png'


@pytest.fixture
def controller(monkeypatch: pytest.MonkeyPatch) -> Mock:
    factory = Mock()
    ctrl = factory.return_value
    ctrl.connect.return_value = Mock(serial='private', resolution=(1280, 720))
    ctrl.screenshot.return_value = Mock(shape=(720, 1280, 3))
    monkeypatch.setattr(emulator, 'ScrcpyController', factory)
    monkeypatch.setattr(sys, 'argv', [str(_MEASURE), '--serial', 'private', '--samples', '2'])
    return factory


def test_measure_only_reads_frames_and_echoes(
    controller: Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    runpy.run_path(str(_MEASURE), run_name='__main__')
    controller.assert_called_once_with(serial='private')
    # 包括预热在内，不能产生点击、滑动或其他控制命令。
    assert controller.return_value.method_calls == [
        call.connect(),
        *[call.screenshot()] * 4,
        *[call.shell('echo ok')] * 5,
        call.disconnect(),
    ]
    output = capsys.readouterr()
    assert 'private' not in output.out + output.err
    result = json.loads(output.out)
    assert result['resolution'] == [1280, 720]
    assert result['shell_rtt']['n'] == result['screenshot']['n'] == 2
    assert 'fps' not in result['screenshot']


def test_measure_disconnects_on_failure(controller: Mock) -> None:
    controller.return_value.screenshot.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        runpy.run_path(str(_MEASURE), run_name='__main__')
    controller.return_value.disconnect.assert_called_once_with()


@pytest.mark.parametrize('args', [[], ['--serial', ' '], ['--serial', 'test', '--samples', '0']])
def test_measure_rejects_bad_args(
    controller: Mock, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    monkeypatch.setattr(sys, 'argv', [str(_MEASURE), *args])
    with pytest.raises(SystemExit, match='2'):
        runpy.run_path(str(_MEASURE), run_name='__main__')
    controller.assert_not_called()


@pytest.mark.parametrize(
    ('page', 'expected'),
    [('intensify', '强化页面 → 匹配'), ('活动页面', '活动页面 → 不匹配')],
)
def test_image_uses_registered_pages_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    page: str,
    expected: str,
) -> None:
    monkeypatch.setattr(Launcher, '__init__', Mock(side_effect=AssertionError))
    image = tmp_path / '样图.png'
    image.write_bytes(_IMAGE.read_bytes())
    output = tmp_path / '结果'
    args = ['debug', '-i', str(image), '-o', str(output), '--check-page', page]
    monkeypatch.setattr(sys, 'argv', args)
    debug_screenshot.main()
    assert expected in capsys.readouterr().out
    assert (output / 'screenshot.png').is_file()


@pytest.mark.parametrize('args', [['--check-page', 'unknown'], ['-c', 'missing.yaml'], ['-i', '']])
def test_bad_target_fails_before_device_access(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, args: list[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Launcher, '__init__', Mock(side_effect=AssertionError))
    monkeypatch.setattr(sys, 'argv', ['debug', *args])
    with pytest.raises(SystemExit, match='2'):
        debug_screenshot.main()


def test_ocr_samples_resolve_outside_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    samples = benchmark_ocr._samples()
    assert len(samples) == 18
    assert all(crop.size and crop.shape[2] == 3 for _, crop in samples)
