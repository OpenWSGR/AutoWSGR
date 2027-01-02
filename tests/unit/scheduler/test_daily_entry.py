from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autowsgr import daily
from autowsgr.infra.config import DailyAutomationConfig


@pytest.mark.parametrize('server', ['', '一区'])
def test_entry(tmp_path: Path, server: str) -> None:
    path = tmp_path / 'settings.yaml'
    path.touch()
    with (
        patch.object(daily, 'Launcher') as launcher,
        patch.object(daily.signal, 'signal') as signals,
        patch.object(daily, 'TaskScheduler') as scheduler,
        patch.object(daily, 'build_daily_plan'),
        patch.object(daily, 'DailySession') as session,
        patch.object(daily, 'disconnect_controller') as disconnect,
    ):
        app = launcher.return_value
        ctx = app.build_context.return_value
        ctx.ctrl = MagicMock(spec=daily.ScrcpyController)
        ctx.stop_event.is_set.return_value = False
        ctx.config = app.config = app.load_config.return_value
        ctx.config.daily_automation = DailyAutomationConfig(remote_login_server=server)
        ctx.config.emulator.auto_restart = False
        session.return_value.read.return_value = ('idle', 0)
        assert daily.main(['--config', str(path)]) == 0
        scheduler.return_value.run_daily.assert_called_once()
        disconnect.assert_called_once_with(app.ctrl)
        assert session.return_value.checkpoint.called == bool(server)
        assert session.return_value.db.close.called == bool(server)
        stop = signals.call_args.args[1]
        stop(2, None)
        ctx.stop_event.set.assert_called_once()
        ctx.stop_event.is_set.return_value = True
        with pytest.raises(KeyboardInterrupt):
            stop(2, None)


def test_no_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    with patch.object(daily, 'Launcher') as launcher:
        launcher.return_value.load_config.return_value.daily_automation = None
        assert daily.main([]) == 1
        with pytest.raises(FileNotFoundError):
            daily.main(['--config', 'absent.yaml'])
        launcher.return_value.connect.assert_not_called()
