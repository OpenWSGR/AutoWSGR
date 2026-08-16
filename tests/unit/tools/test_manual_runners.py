"""离线验证手动测试的参数、报告与清理。只运行临时目录内的替身脚本。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from autowsgr.combat import CombatResult
from autowsgr.types import ConditionFlag, GameAPP

from tests.manual import _device as device
from tests.manual.ops import _framework as ops
from tests.manual.ops import event_fight, normal_fight, startup
from tests.manual.ui import _framework as ui
from tests.manual.ui.battle_preparation import e2e as preparation
from tests.manual.ui.run_all_e2e import run_all_tests


if TYPE_CHECKING:
    from collections.abc import Iterator


def test_page_options_do_not_replace_device_serial() -> None:
    with (
        patch('sys.argv', ['e2e.py', 'device', '--auto', '--chapter', '2', '--map-node', '3']),
        patch.object(ui, 'configure_console'),
        patch.object(preparation, 'run_page_test') as run_page,
    ):
        preparation.main()
    args = run_page.call_args.args[0]
    assert (args.serial, args.auto, args.chapter, args.map_node) == ('device', True, 2, 3)


@pytest.mark.parametrize('option', ['--unknown', '--pause=-1', '--pause=nan'])
def test_invalid_page_arguments_exit_before_connecting(option: str) -> None:
    with (
        patch('sys.argv', ['e2e.py', option]),
        patch.object(ui, 'configure_console'),
        patch.object(ui, 'connect_device') as connect,
        pytest.raises(SystemExit) as error,
    ):
        preparation.main()
    assert error.value.code == 2
    connect.assert_not_called()


@pytest.mark.parametrize('platform', ['darwin', 'linux'])
def test_no_settings_uses_running_device_without_platform_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('WSL_DISTRO_NAME', 'test')
    monkeypatch.setattr('sys.platform', platform)
    with patch.object(device, 'setup_logger'):
        assert device.configure_device('device', tmp_path).emulator.serial == 'device'
        assert not device.configure_device(None, tmp_path).emulator.serial


@pytest.fixture
def controller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    monkeypatch.chdir(tmp_path)
    Path('usersettings.yaml').write_text(
        'emulator: {serial: configured, path: simulator}\naccount: {game_app: 小米}\n',
        encoding='utf-8',
    )
    with patch.object(device, 'ScrcpyController') as factory, patch.object(device, 'setup_logger'):
        yield factory


@pytest.mark.parametrize(
    ('args', 'package'),
    [([], GameAPP.xiaomi.package_name), (['--package', 'custom.app'], 'custom.app')],
)
def test_restart_uses_configured_channel_unless_overridden(
    controller: MagicMock, args: list[str], package: str
) -> None:
    ctrl = controller.return_value
    ctrl.screenshot.return_value.size = 1
    with (
        patch('sys.argv', ['startup.py', *args]),
        patch.object(startup, 'configure_console'),
        patch.object(startup, 'restart_game') as restart,
    ):
        startup.main()
    assert controller.call_args.kwargs['serial'] == 'configured'
    restart.assert_called_once_with(ctrl, package=package)
    ctrl.disconnect.assert_called_once_with()


def test_page_exception_is_recorded_and_fails_the_run(
    tmp_path: Path, controller: MagicMock
) -> None:
    args = argparse.Namespace(
        serial='override', auto=True, debug=False, log_dir=tmp_path / 'page', pause=0
    )
    navigate = MagicMock()
    run_test = MagicMock(side_effect=ValueError('boom'))
    with patch.object(ui, 'logger'), pytest.raises(SystemExit) as error:
        ui.run_page_test(
            args,
            controller_name='页面',
            checker=MagicMock(side_effect=[False, True]),
            navigate=navigate,
            run_test=run_test,
        )
    assert error.value.code == 1
    ctx = navigate.call_args.args[0]
    assert run_test.call_args.args[0].ctx is ctx
    assert ctx.config.emulator.path == 'simulator'
    assert controller.call_args.kwargs['serial'] == ctx.config.emulator.serial == 'override'
    controller.return_value.disconnect.assert_called_once_with()
    report = json.loads((args.log_dir / 'e2e_report_page.json').read_text(encoding='utf-8'))
    assert report['controller'] == '页面'
    assert report['errors'] == 1
    assert report['steps'][0]['error_msg'] == 'boom'


def test_first_frame_timeout_releases_device(tmp_path: Path, controller: MagicMock) -> None:
    ctrl = controller.return_value
    ctrl.connect.side_effect = TimeoutError('first frame')
    with pytest.raises(TimeoutError, match='first frame'), ops.launch_for_test(None, tmp_path):
        pytest.fail('连接失败时不能执行操作')
    ctrl.disconnect.assert_called_once_with()


@pytest.mark.parametrize('with_ocr', [True, False])
def test_ops_disconnects_even_if_game_startup_fails(
    tmp_path: Path, controller: MagicMock, with_ocr: bool
) -> None:
    with patch.object(ops, 'Launcher') as launcher:
        session = launcher.return_value
        session.ensure_ready.side_effect = RuntimeError('startup failed')
        with (
            pytest.raises(RuntimeError, match='startup failed'),
            ops.launch_for_test(None, tmp_path, with_ocr=with_ocr),
        ):
            pytest.fail('游戏启动失败时不能执行操作')
        ctx = session.ensure_ready.call_args.args[0]
        assert ctx.ctrl is controller.return_value
        assert ctx.ocr is (session.create_ocr.return_value if with_ocr else None)
        assert ctx.ship_ocr is (session.create_ship_ocr.return_value if with_ocr else None)
        controller.return_value.disconnect.assert_called_once_with()


def test_normal_fight_stops_at_full_dock() -> None:
    with (
        patch('sys.argv', ['normal_fight.py', 'device', '3']),
        patch.object(normal_fight, 'configure_console'),
        patch.object(normal_fight, 'launch_for_test'),
        patch.object(
            normal_fight.NormalFightRunner,
            'run',
            return_value=CombatResult(flag=ConditionFlag.DOCK_FULL),
        ) as run,
    ):
        normal_fight.main()
    run.assert_called_once_with()


@pytest.mark.parametrize('args', [['device', 'H5', '0'], ['--entrance', 'alpha']])
def test_invalid_event_options_fail_before_connecting(args: list[str]) -> None:
    with (
        patch('sys.argv', ['event_fight.py', *args]),
        patch.object(event_fight, 'configure_console'),
        patch.object(event_fight, 'launch_for_test') as launch,
        pytest.raises(SystemExit) as error,
    ):
        event_fight.main()
    assert error.value.code != 0
    launch.assert_not_called()


def test_batch_records_new_reports_and_ignores_stale_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    root = tmp_path / 'pages'
    for name in ('failed', 'passed'):
        (root / name).mkdir(parents=True)
        (Path('logs/e2e') / name).mkdir(parents=True)
    stale = Path('logs/e2e/failed/e2e_report_failed.json')
    stale.write_text('{}', encoding='utf-8')
    (root / 'failed/e2e.py').write_text('raise SystemExit(3)', encoding='utf-8')
    current = Path('logs/e2e/passed/e2e_report_passed.json')
    (root / 'passed/e2e.py').write_text(
        'from pathlib import Path\nimport sys\nprint(*sys.argv[1:])\n'
        f"Path({current.as_posix()!r}).write_text('{{}}', encoding='utf-8')",
        encoding='utf-8',
    )
    output = tmp_path / 'summary.json'
    assert run_all_tests(root, serial='device', debug=True, pause=0.5, output=output) == 1
    summary = json.loads(output.read_text(encoding='utf-8'))
    assert (summary['passed'], summary['failed']) == (1, 1)
    failed, passed = summary['results']
    assert failed['exit_code'] == 3
    assert failed['report_file'] is None
    assert Path(passed['report_file']) == current
    assert Path(passed['stdout_log']).read_text().split() == [
        '--auto',
        '--pause',
        '0.5',
        'device',
        '--debug',
    ]
