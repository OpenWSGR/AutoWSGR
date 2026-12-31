"""测试 autowsgr.server.routes.ops."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest
from adbutils.errors import AdbConnectionError, AdbError

from autowsgr.emulator.controller.scrcpy import ScrcpyController
from autowsgr.infra.exceptions import EmulatorConnectionError, EmulatorDisconnectedError
from autowsgr.server.device_lease import device_operation_lease
from autowsgr.server.intensify_snapshot_scan_service import IntensifySnapshotScanService
from autowsgr.types import ShipType


if TYPE_CHECKING:
    from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    ('path', 'body'),
    [
        ('expedition/check', None),
        ('expedition/auto_check', {}),
        ('build/collect', None),
        ('build/start', {}),
        ('reward/collect', None),
        ('cook', {}),
        ('repair/bath', None),
        ('repair/ship', {'ship_name': 'TestShip'}),
        ('destroy', {}),
    ],
)
def test_no_context_returns_503_and_releases_device(
    client: TestClient, path: str, body: dict | None
) -> None:
    response = client.post(f'/api/{path}', json=body)
    assert response.status_code == 503
    assert '系统未启动' in response.json()['detail']
    assert device_operation_lease.owner is None


def test_busy_device_is_reported_before_context_lookup(client: TestClient) -> None:
    token = device_operation_lease.acquire('test:busy')
    try:
        assert client.post('/api/expedition/check').status_code == 409
        assert client.get('/api/game/acquisition').status_code == 409
        assert device_operation_lease.owner == 'test:busy'
    finally:
        device_operation_lease.release(token)


class TestExpeditionCheck:
    """POST /api/expedition/check 测试。"""

    @patch('autowsgr.ops.expedition.collect_expedition')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success(
        self,
        mock_get_context: MagicMock,
        mock_collect: MagicMock,
        client: TestClient,
    ) -> None:
        """正常收取远征。"""
        mock_get_context.return_value = MagicMock()
        mock_collect.return_value = 3

        response = client.post('/api/expedition/check')
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        assert data['data']['collected'] == 3
        assert '远征检查完成' in data['message']
        mock_collect.assert_called_once()


class TestExpeditionAutoCheck:
    """POST /api/expedition/auto_check 测试。"""

    @patch('autowsgr.ops.repair.repair_in_bath')
    @patch('autowsgr.ops.reward.collect_rewards')
    @patch('autowsgr.ops.expedition.collect_expedition')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_repair_skipped_when_not_allowed(
        self,
        mock_get_context: MagicMock,
        mock_collect_exp: MagicMock,
        mock_collect_rew: MagicMock,
        mock_repair: MagicMock,
        client: TestClient,
    ) -> None:
        """allow_repair=False 时跳过维修。"""
        mock_get_context.return_value = MagicMock()
        mock_collect_exp.return_value = 2
        mock_collect_rew.return_value = 5

        response = client.post('/api/expedition/auto_check', json={'allow_repair': False})
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        assert data['data']['repair_skipped'] is True
        assert data['data']['repair_reason'] == '队列中有后续战斗任务'
        mock_repair.assert_not_called()

    @patch('autowsgr.ops.repair.repair_in_bath')
    @patch('autowsgr.ops.reward.collect_rewards')
    @patch('autowsgr.ops.expedition.collect_expedition')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_repair_runs_when_allowed(
        self,
        mock_get_context: MagicMock,
        mock_collect_exp: MagicMock,
        mock_collect_rew: MagicMock,
        mock_repair: MagicMock,
        client: TestClient,
    ) -> None:
        """allow_repair=True 且无任务时执行维修。"""
        mock_get_context.return_value = MagicMock()
        mock_collect_exp.return_value = 2
        mock_collect_rew.return_value = 5

        response = client.post('/api/expedition/auto_check', json={'allow_repair': True})
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        assert data['data']['repair'] is True
        assert 'repair_skipped' not in data['data']
        mock_repair.assert_called_once()


class TestBuildCollect:
    """POST /api/build/collect 测试。"""

    @patch('autowsgr.ops.collect_built_ships')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success(
        self,
        mock_get_context: MagicMock,
        mock_collect: MagicMock,
        client: TestClient,
    ) -> None:
        """正常收取建造。"""
        mock_get_context.return_value = MagicMock()
        mock_collect.return_value = 2

        response = client.post('/api/build/collect')
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        assert data['data']['collected'] == 2
        mock_collect.assert_called_once()


class TestBuildStart:
    """POST /api/build/start 测试。"""

    @patch('autowsgr.ops.build_ship')
    @patch('autowsgr.ops.BuildRecipe')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success_and_recipe_fields(
        self,
        mock_get_context: MagicMock,
        mock_recipe_cls: MagicMock,
        mock_build_ship: MagicMock,
        client: TestClient,
    ) -> None:
        """建造成功且 BuildRecipe 使用请求字段构造。"""
        mock_get_context.return_value = MagicMock()
        mock_recipe = MagicMock()
        mock_recipe_cls.return_value = mock_recipe

        response = client.post(
            '/api/build/start',
            json={
                'fuel': 100,
                'ammo': 200,
                'steel': 300,
                'bauxite': 400,
                'build_type': 'equipment',
                'allow_fast_build': True,
            },
        )
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        mock_recipe_cls.assert_called_once_with(
            fuel=100,
            ammo=200,
            steel=300,
            bauxite=400,
        )
        mock_build_ship.assert_called_once()
        call_kwargs = mock_build_ship.call_args.kwargs
        assert call_kwargs['recipe'] is mock_recipe
        assert call_kwargs['build_type'] == 'equipment'
        assert call_kwargs['allow_fast_build'] is True


class TestRewardCollect:
    """POST /api/reward/collect 测试。"""

    @patch('autowsgr.ops.collect_rewards')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success(
        self,
        mock_get_context: MagicMock,
        mock_collect: MagicMock,
        client: TestClient,
    ) -> None:
        """正常收取奖励。"""
        mock_get_context.return_value = MagicMock()
        mock_collect.return_value = 4

        response = client.post('/api/reward/collect')
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        assert data['data']['collected'] == 4
        mock_collect.assert_called_once()

    @pytest.mark.parametrize(
        'error',
        [
            AdbError('closed'),
            AdbError('connection closed'),
            AdbError('Connection is closed'),
            AdbError('device offline'),
            AdbError("device 'test' not found"),
            AdbError("Unknown data: b''"),
            AdbConnectionError('connect to adb server failed: test'),
            EmulatorDisconnectedError('断流'),
        ],
    )
    def test_connection_interrupted_after_collection(
        self, client: TestClient, error: Exception
    ) -> None:
        """奖励可能已到账，回主页面时断链不能重新收取。"""
        with (
            patch('autowsgr.server.routes.ops.get_context'),
            patch('autowsgr.ops.reward.goto_page', side_effect=[None, None, error]) as navigate,
            patch('autowsgr.ops.reward.MainPage.has_task_ready', return_value=True),
            patch('autowsgr.ops.reward.MissionPage') as mission,
            patch('autowsgr.server.routes.ops._log') as log,
        ):
            response = client.post('/api/reward/collect')

        assert response.status_code == 503
        data = response.json()
        assert response.headers['X-Error-Code'] == data['code'] == 'device_connection_interrupted'
        assert data['success'] is False
        assert data['error'] == data['detail']
        assert '收取结果未知' in data['error']
        assert 'test' not in data['error']
        assert navigate.call_count == 3
        mission.return_value.collect_rewards.assert_called_once_with()
        log.warning.assert_called_once()
        log.opt.assert_not_called()
        assert device_operation_lease.owner is None

    @pytest.mark.parametrize(
        'error',
        [
            RuntimeError('closed'),
            ConnectionResetError('unrelated'),
            AdbError('permission denied'),
            AdbError("Unknown data: b'NOPE'"),
            EmulatorConnectionError('找不到 scrcpy-server.jar'),
            EmulatorConnectionError('显示屏已切换，取消原屏输入'),
        ],
    )
    def test_other_errors_keep_api_response(self, client: TestClient, error: Exception) -> None:
        with (
            patch('autowsgr.server.routes.ops.get_context'),
            patch('autowsgr.ops.collect_rewards', side_effect=error) as collect,
            patch('autowsgr.server.routes.ops._log') as log,
        ):
            response = client.post('/api/reward/collect')

        assert response.status_code == 200
        assert response.json()['success'] is False
        assert response.json()['error'] == str(error)
        collect.assert_called_once()
        log.opt.assert_called_once_with(exception=True)

    @pytest.mark.parametrize(
        ('error', 'status'),
        [
            (AdbError('closed'), 503),
            (AdbConnectionError('refused'), 503),
            (AdbError('permission denied'), 200),
        ],
    )
    def test_adb_failure_reopening_stream_after_restart(
        self, client: TestClient, error: AdbError, status: int
    ) -> None:
        ctrl = ScrcpyController()
        ctrl._device = MagicMock()
        restart = MagicMock()
        restart.unresponsive.return_value = True
        ctrl._restart = restart
        with (
            patch('autowsgr.server.routes.ops.get_context') as context,
            patch('adbutils.adb.device') as device,
            patch('autowsgr.server.routes.ops._log') as log,
        ):
            context.return_value.ctrl = ctrl
            device.return_value.push.side_effect = error
            response = client.post('/api/reward/collect')

        assert response.status_code == status
        restart.restart.assert_called_once()
        device.return_value.push.assert_called_once()
        assert device_operation_lease.owner is None
        if status == 503:
            assert response.json()['code'] == 'device_connection_interrupted'
            log.opt.assert_not_called()
        else:
            assert str(error) in response.json()['error']
            log.opt.assert_called_once_with(exception=True)

    def test_control_disconnect_after_reconnect(self, client: TestClient) -> None:
        ctrl = ScrcpyController()
        broken, replacement = MagicMock(), MagicMock()
        broken.sendall.side_effect = BrokenPipeError
        replacement.sendall.side_effect = ConnectionResetError
        with (
            patch('autowsgr.server.routes.ops.get_context'),
            patch.object(ctrl, '_require_control_socket', side_effect=[broken, replacement]),
            patch(
                'autowsgr.ops.collect_rewards', side_effect=lambda _: ctrl.click(0.5, 0.5)
            ) as collect,
        ):
            response = client.post('/api/reward/collect')

        assert response.status_code == 503
        assert response.json()['code'] == 'device_connection_interrupted'
        collect.assert_called_once()
        broken.sendall.assert_called_once()
        replacement.sendall.assert_called_once()


@pytest.mark.parametrize('error', [ConnectionResetError('reset'), BrokenPipeError('pipe')])
def test_intensify_scan_keeps_structured_failure_after_control_disconnect(
    client: TestClient, error: ConnectionError
) -> None:
    ctrl = ScrcpyController()
    broken, replacement = MagicMock(), MagicMock()
    broken.sendall.side_effect = BrokenPipeError
    replacement.sendall.side_effect = error
    store = MagicMock()
    scan = MagicMock(side_effect=lambda: ctrl.scroll(0.5, 0.5, vertical=1))
    service = IntensifySnapshotScanService(store, scan)
    with (
        patch('autowsgr.server.routes.ops.get_context'),
        patch(
            'autowsgr.server.routes.ops.get_intensify_snapshot_scan_service', return_value=service
        ),
        patch.object(ctrl, '_require_control_socket', side_effect=[broken, replacement]),
    ):
        response = client.post('/api/intensify/snapshot-sessions')

    assert response.status_code == 503
    assert response.json() == {'detail': f'强化双库存扫描失败 ({error})，未创建快照会话'}
    scan.assert_called_once()
    broken.sendall.assert_called_once()
    replacement.sendall.assert_called_once()
    store.create.assert_not_called()
    assert device_operation_lease.owner is None


class TestCook:
    """POST /api/cook 测试。"""

    @patch('autowsgr.ops.cook')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success(
        self,
        mock_get_context: MagicMock,
        mock_cook: MagicMock,
        client: TestClient,
    ) -> None:
        """正常烹饪。"""
        mock_get_context.return_value = MagicMock()
        mock_cook.return_value = True

        response = client.post('/api/cook', json={'position': 2, 'force_cook': True})
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        assert data['data']['cooked'] is True
        mock_cook.assert_called_once()
        call_kwargs = mock_cook.call_args.kwargs
        assert call_kwargs['position'] == 2
        assert call_kwargs['force_cook'] is True


class TestRepairBath:
    """POST /api/repair/bath 测试。"""

    @patch('autowsgr.ops.repair_in_bath')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success(
        self,
        mock_get_context: MagicMock,
        mock_repair: MagicMock,
        client: TestClient,
    ) -> None:
        """正常浴室修理。"""
        mock_get_context.return_value = MagicMock()

        response = client.post('/api/repair/bath')
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        mock_repair.assert_called_once()


class TestRepairShip:
    """POST /api/repair/ship 测试。"""

    @patch('autowsgr.ops.repair.repair_ship_by_name')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_bath_full(
        self,
        mock_get_context: MagicMock,
        mock_repair_ship: MagicMock,
        client: TestClient,
    ) -> None:
        """repair_secs < 0 时返回浴场已满错误。"""
        mock_get_context.return_value = MagicMock()
        mock_repair_ship.return_value = -1

        response = client.post('/api/repair/ship', json={'ship_name': 'TestShip'})
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is False
        assert '浴场已满' in data['error']
        mock_repair_ship.assert_called_once()

    @patch('autowsgr.ops.repair.repair_ship_by_name')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success(
        self,
        mock_get_context: MagicMock,
        mock_repair_ship: MagicMock,
        client: TestClient,
    ) -> None:
        """repair_secs >= 0 时返回成功。"""
        mock_get_context.return_value = MagicMock()
        mock_repair_ship.return_value = 3600

        response = client.post('/api/repair/ship', json={'ship_name': 'TestShip'})
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        assert data['data']['ship_name'] == 'TestShip'
        assert data['data']['repair_seconds'] == 3600
        mock_repair_ship.assert_called_once()


class TestDestroy:
    """POST /api/destroy 测试。"""

    @patch('autowsgr.ops.destroy_ships')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_ship_type_conversion(
        self,
        mock_get_context: MagicMock,
        mock_destroy: MagicMock,
        client: TestClient,
    ) -> None:
        """ship_types 被正确转换为 ShipType 枚举。"""
        response = client.post(
            '/api/destroy',
            json={
                'ship_types': ['驱逐', '轻巡'],
                'remove_equipment': False,
            },
        )
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        mock_destroy.assert_called_once_with(
            mock_get_context.return_value,
            ship_types=[ShipType.DD, ShipType.CL],
            remove_equipment=False,
        )
        assert mock_destroy.call_args.kwargs['ship_types'][0] is ShipType.DD

    @pytest.mark.parametrize('body', [{}, {'ship_types': None}, {'ship_types': []}])
    @patch('autowsgr.ops.destroy_ships')
    @patch('autowsgr.server.routes.ops.get_context')
    def test_success_no_ship_types(
        self,
        mock_get_context: MagicMock,
        mock_destroy: MagicMock,
        client: TestClient,
        body: dict,
    ) -> None:
        """省略、GUI 的 null 和显式空列表都保留不筛选的语义。"""
        response = client.post('/api/destroy', json=body)
        data: dict[str, Any] = response.json()

        assert response.status_code == 200
        assert data['success'] is True
        mock_destroy.assert_called_once_with(
            mock_get_context.return_value, ship_types=None, remove_equipment=True
        )

    @pytest.mark.parametrize(
        ('body', 'field'),
        [
            ({'ship_type': ['驱逐']}, 'ship_type'),
            ({'ship_types': ['驱逐', '无效']}, 'ship_types'),
            ({'ship_types': ['DD', 'CL']}, 'ship_types'),
            ({'ship_types': ['其他']}, 'ship_types'),
            ({'ship_types': '驱逐'}, 'ship_types'),
            ({'remove_equipment_mode': False}, 'remove_equipment_mode'),
            ({'remove_equipment': '无效'}, 'remove_equipment'),
        ],
    )
    def test_invalid_request_never_touches_device(
        self, client: TestClient, body: dict, field: str
    ) -> None:
        with (
            patch.object(device_operation_lease, 'acquire') as acquire,
            patch('autowsgr.server.routes.ops.get_context') as get_context,
            patch('autowsgr.ops.destroy_ships') as destroy,
        ):
            response = client.post('/api/destroy', json=body)

        assert response.status_code == 422
        assert response.json()['detail'][0]['loc'][:2] == ['body', field]
        acquire.assert_not_called()
        get_context.assert_not_called()
        destroy.assert_not_called()
