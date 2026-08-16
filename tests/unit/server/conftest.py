"""HTTP 与 WebSocket 用例共用实际应用，每个用例独立管理客户端生命周期。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from autowsgr.server import main
from autowsgr.server.ws_manager import WebSocketManager


if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(main, '_ctx', None)
    monkeypatch.setattr(main, 'ws_manager', WebSocketManager())
    # lifespan 设置当前客户端的事件循环，退出时恢复原值，避免后续任务向已关闭的循环发消息。
    monkeypatch.setattr(main.task_manager, '_loop', None)
    with TestClient(main.app) as test_client:
        yield test_client
