"""通过实际游戏上下文验证状态接口，只替换设备导航与画面识别。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from autowsgr.context import BuildSlot, Expedition, GameContext
from autowsgr.server import main
from autowsgr.types import PageName
from autowsgr.ui.map.page import MapPage


if TYPE_CHECKING:
    from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    'path',
    ['/api/game/acquisition', '/api/game/context', '/api/expedition/status', '/api/build/status'],
)
def test_game_routes_require_a_running_system(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 503
    assert '/api/system/start' in response.json()['detail']


@pytest.fixture
def game(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, GameContext]:
    ctx = GameContext(ctrl=MagicMock(), config=MagicMock(), current_page=PageName.MAIN)
    monkeypatch.setattr(main, '_ctx', ctx)
    return client, ctx


def test_acquisition_navigates_to_map_and_returns_counts(
    game: tuple[TestClient, GameContext],
) -> None:
    client, ctx = game
    counts = MapPage.AcquisitionCounts(ship_count=100, loot_count=10)
    with (
        patch('autowsgr.ops.navigate.goto_page') as navigate,
        patch.object(MapPage, 'get_acquisition_counts', return_value=counts) as read,
    ):
        response = client.get('/api/game/acquisition')
    assert response.status_code == 200
    payload = response.json()
    assert payload['success']
    assert payload['data'] == {'ship_count': 100, 'ship_max': 500, 'loot_count': 10, 'loot_max': 50}
    assert payload['message'] == '获取数量识别完成'
    navigate.assert_called_once_with(ctx, PageName.MAP)
    read.assert_called_once_with()


def test_acquisition_failure_returns_error_without_reading_counts(
    game: tuple[TestClient, GameContext],
) -> None:
    client, _ = game
    with (
        patch('autowsgr.ops.navigate.goto_page', side_effect=RuntimeError('导航失败')),
        patch.object(MapPage, 'get_acquisition_counts') as read,
    ):
        payload = client.get('/api/game/acquisition').json()
    assert not payload['success']
    assert payload['error'] == '导航失败'
    read.assert_not_called()


def test_context_agrees_with_expedition_and_build_routes(
    game: tuple[TestClient, GameContext],
) -> None:
    client, ctx = game
    ctx.resources.fuel = 1000
    ctx.dropped_ship_count, ctx.dropped_loot_count, ctx.quick_repair_used = 5, 2, 1
    ctx.expeditions.expeditions[0] = Expedition(
        chapter=2,
        node=1,
        fleet=ctx.fleet(2),
        remaining_seconds=3600,
    )
    ctx.build_queue.slots[0] = BuildSlot(occupied=True, remaining_seconds=1800)
    ctx.build_queue.slots[1] = BuildSlot(occupied=True, remaining_seconds=0)

    response = client.get('/api/game/context')
    assert response.status_code == 200
    assert response.json()['success']
    data = response.json()['data']
    assert (data['dropped_ship_count'], data['dropped_loot_count'], data['quick_repair_used']) == (
        5,
        2,
        1,
    )
    assert data['current_page'] == '主页面'
    assert data['resources']['fuel'] == 1000
    assert [fleet['fleet_id'] for fleet in data['fleets']] == [1, 2, 3, 4]

    expeditions = client.get('/api/expedition/status').json()['data']
    assert expeditions == data['expeditions']
    assert (expeditions['active_count'], expeditions['idle_count']) == (1, 3)
    assert expeditions['slots'][0] == {
        'chapter': 2,
        'node': 1,
        'fleet_id': 2,
        'is_active': True,
        'remaining_seconds': 3600,
    }

    builds = client.get('/api/build/status').json()['data']
    assert builds == data['build_queue']
    assert (builds['idle_count'], builds['complete_count']) == (2, 1)
    assert builds['slots'][0]['remaining_seconds'] == 1800
    assert builds['slots'][1]['is_complete']


@pytest.mark.parametrize('route', ['expedition', 'build'])
def test_empty_queue_has_four_idle_slots(game: tuple[TestClient, GameContext], route: str) -> None:
    client, _ = game
    response = client.get(f'/api/{route}/status')
    assert response.status_code == 200
    assert response.json()['success']
    data = response.json()['data']
    assert data['idle_count'] == len(data['slots']) == 4
    if route == 'expedition':
        assert data['active_count'] == 0
        assert all(slot['fleet_id'] is None for slot in data['slots'])
    else:
        assert data['complete_count'] == 0
        assert all(slot['is_idle'] for slot in data['slots'])
