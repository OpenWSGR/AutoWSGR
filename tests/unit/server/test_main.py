"""应用启动、健康检查与 WebSocket 保活。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from autowsgr.server import main


if TYPE_CHECKING:
    from fastapi.testclient import TestClient


def test_context_requires_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, '_ctx', None)
    with pytest.raises(RuntimeError, match='系统未启动'):
        main.get_context()


def test_lifespan_sets_live_loop_and_registers_health(client: TestClient) -> None:
    loop = main.task_manager._loop
    assert loop is not None
    assert loop.is_running()
    assert client.get('/api/health').json()['data']['status'] == 'ok'


@pytest.mark.parametrize('path', ['/ws/logs', '/ws/task'])
def test_invalid_json_does_not_break_heartbeat(client: TestClient, path: str) -> None:
    with client.websocket_connect(path) as socket:
        socket.send_text('not json')
        socket.send_json({'type': 'ping'})
        assert socket.receive_json() == {'type': 'pong'}
