"""验证 WebSocket 消息序列化及断线清理。"""

import asyncio
import json
from datetime import datetime
from unittest.mock import AsyncMock

from autowsgr.server.ws_manager import WebSocketManager


def test_broadcast_keeps_healthy_connections_and_removes_failed_ones() -> None:
    manager = WebSocketManager()
    first, second, dead = AsyncMock(), AsyncMock(), AsyncMock()
    dead.send_text.side_effect = ConnectionError
    message = {'message': '已完成'}

    async def scenario() -> None:
        for socket in (first, second, dead):
            await manager.connect(socket)
            socket.accept.assert_awaited_once_with()
        await manager.broadcast(message)
        await manager.disconnect(second)
        await manager.broadcast(message)

    asyncio.run(scenario())
    assert first.send_text.await_count == 2
    for socket in (first, second, dead):
        assert json.loads(socket.send_text.await_args.args[0]) == message
    second.send_text.assert_awaited_once()
    dead.send_text.assert_awaited_once()


def test_log_and_task_payloads_on_the_wire() -> None:
    manager = WebSocketManager()
    socket = AsyncMock()

    async def scenario() -> None:
        await manager.connect(socket)
        await manager.send_log('INFO', '运行中', channel='main')
        await manager.send_task_update('task', 'running')
        await manager.send_task_update('task', 'running', progress={'current': 1})
        await manager.send_task_completed('task', True, result={'ok': True})
        await manager.send_task_completed('task', False, error='stopped')

    asyncio.run(scenario())
    log, update, progress, success, failure = [
        json.loads(call.args[0]) for call in socket.send_text.await_args_list
    ]
    assert datetime.fromisoformat(log.pop('timestamp')).tzinfo is not None
    assert log == {'type': 'log', 'level': 'INFO', 'message': '运行中', 'channel': 'main'}
    assert update == {'type': 'task_update', 'task_id': 'task', 'status': 'running'}
    assert progress == {**update, 'progress': {'current': 1}}
    assert success == {
        'type': 'task_completed',
        'task_id': 'task',
        'success': True,
        'result': {'ok': True},
        'error': None,
    }
    assert failure == {**success, 'success': False, 'result': None, 'error': 'stopped'}
