"""点击、识别和续战血量判定。"""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock, call, patch

import pytest

from autowsgr.combat.actions import (
    Coords,
    check_blood,
    click_enter_fight,
    click_fight_condition,
    click_formation,
    click_image,
    click_night_battle,
    click_proceed,
    click_result,
    click_retreat,
    click_skip_missile_animation,
    click_speed_up,
    click_start_march,
    dismiss_resource_confirm,
    get_enemy_formation,
    image_exist,
)
from autowsgr.types import RepairMode, ShipDamageState
from autowsgr.vision.image_template import ImageMatchDetail


class TestCheckBlood:
    """check_blood 测试。"""

    def test_all_green_continues(self) -> None:
        assert check_blood([ShipDamageState.NORMAL] * 6, RepairMode.severe_damage)

    def test_severe_damage_stops(self) -> None:
        stats = [ShipDamageState.NORMAL] * 5 + [ShipDamageState.SEVERE]
        assert not check_blood(stats, RepairMode.severe_damage)

    def test_moderate_damage_with_severe_rule(self) -> None:
        assert check_blood([ShipDamageState.MODERATE] * 6, RepairMode.severe_damage)

    def test_no_ship_ignored(self) -> None:
        stats = [ShipDamageState.NORMAL] * 3 + [ShipDamageState.NO_SHIP] * 3
        assert check_blood(stats, RepairMode.moderate_damage)

    def test_per_position_rules(self) -> None:
        stats = [ShipDamageState.NORMAL] * 6
        stats[1] = ShipDamageState.MODERATE
        rules = [RepairMode.severe_damage] * 6
        rules[0] = RepairMode.moderate_damage
        assert check_blood(stats, rules)
        rules[1] = RepairMode.moderate_damage
        assert not check_blood(stats, rules)

    def test_severe_always_stops(self) -> None:
        stats = [ShipDamageState.SEVERE] + [ShipDamageState.NO_SHIP] * 5
        for rule in (RepairMode.moderate_damage, RepairMode.severe_damage):
            assert not check_blood(stats, rule)

    def test_moderate_stops_with_moderate_rule(self) -> None:
        assert not check_blood([ShipDamageState.MODERATE] * 6, RepairMode.moderate_damage)


class TestClickFunctions:
    """Tests for click_* helpers."""

    @pytest.fixture
    def device(self) -> MagicMock:
        return MagicMock()

    def test_click_start_march(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_start_march(device)
        device.click.assert_called_once_with(*Coords.START_MARCH)

    def test_click_retreat(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_retreat(device)
        device.click.assert_called_once_with(*Coords.RETREAT)

    def test_click_enter_fight(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_enter_fight(device)
        device.click.assert_called_once_with(*Coords.ENTER_FIGHT)

    def test_click_result(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_result(device)
        device.click.assert_called_once_with(*Coords.CLICK_RESULT)

    def test_click_skip_missile_animation(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_skip_missile_animation(device)
        assert device.click.call_count == 2
        device.click.assert_has_calls(
            [
                call(*Coords.SPEED_UP_BATTLE, delay=False),
                call(*Coords.SPEED_UP_BATTLE, delay=False),
            ]
        )

    def test_click_night_battle_pursue(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_night_battle(device, pursue=True)
        device.click.assert_called_once_with(*Coords.NIGHT_YES)

    def test_click_night_battle_retreat(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_night_battle(device, pursue=False)
        device.click.assert_called_once_with(*Coords.NIGHT_NO)

    def test_click_proceed_forward(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_proceed(device, go_forward=True)
        device.click.assert_called_once_with(*Coords.PROCEED_YES)

    def test_click_proceed_retreat(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_proceed(device, go_forward=False)
        device.click.assert_called_once_with(*Coords.PROCEED_NO)

    def test_click_formation(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            formation = MagicMock()
            formation.relative_position = (0.123, 0.456)
            click_formation(device, cast('Any', formation))
        device.click.assert_called_once_with(0.123, 0.456)

    def test_click_fight_condition(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            condition = MagicMock()
            condition.relative_click_position = (0.789, 0.321)
            click_fight_condition(device, cast('Any', condition))
        device.click.assert_called_once_with(0.789, 0.321, delay=False)

    def test_click_speed_up_normal(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_speed_up(device, battle_mode=False)
        device.click.assert_called_once_with(*Coords.SPEED_UP_NORMAL, delay=False)

    def test_timed_speed_up_does_not_wait_twice(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep') as sleep:
            click_speed_up(device, wait_before=False)
        sleep.assert_not_called()
        device.click.assert_called_once_with(*Coords.SPEED_UP_NORMAL, delay=False)

    def test_click_speed_up_battle(self, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            click_speed_up(device, battle_mode=True)
        device.click.assert_called_once_with(*Coords.SPEED_UP_BATTLE, delay=False)


class TestImageExist:
    """Tests for image_exist."""

    @pytest.fixture
    def device(self) -> MagicMock:
        return MagicMock()

    @patch('autowsgr.combat.actions.ImageChecker')
    def test_image_exist_true(self, mock_checker: MagicMock, device: MagicMock) -> None:
        mock_checker.find_any.return_value = MagicMock()
        template_key = MagicMock()
        template_key.templates = [MagicMock()]

        result = image_exist(device, cast('Any', template_key), confidence=0.8)
        assert result is True
        device.screenshot.assert_called_once()
        mock_checker.find_any.assert_called_once()

    @patch('autowsgr.combat.actions.ImageChecker')
    def test_image_exist_false(self, mock_checker: MagicMock, device: MagicMock) -> None:
        mock_checker.find_any.return_value = None
        template_key = MagicMock()
        template_key.templates = [MagicMock()]

        result = image_exist(device, cast('Any', template_key), confidence=0.8)
        assert result is False
        device.screenshot.assert_called_once()
        mock_checker.find_any.assert_called_once()


class TestClickImage:
    """Tests for click_image."""

    @pytest.fixture
    def device(self) -> MagicMock:
        return MagicMock()

    @patch('autowsgr.combat.actions.ImageChecker')
    def test_click_image_success(self, mock_checker: MagicMock, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            detail = ImageMatchDetail(
                template_name='test',
                confidence=0.9,
                center=(0.5, 0.6),
                top_left=(0.4, 0.5),
                bottom_right=(0.6, 0.7),
            )
            mock_checker.find_any.return_value = detail
            template_key = MagicMock()
            template_key.templates = [MagicMock()]

            result = click_image(device, cast('Any', template_key), timeout=1.0)
            assert result is True
            device.screenshot.assert_called_once()
            device.click.assert_called_once_with(0.5, 0.6)

    @patch('autowsgr.combat.actions.ImageChecker')
    def test_click_image_timeout(self, mock_checker: MagicMock, device: MagicMock) -> None:
        with patch('autowsgr.combat.actions.time.sleep'):
            mock_checker.find_any.return_value = None
            template_key = MagicMock()
            template_key.templates = [MagicMock()]

            with patch('autowsgr.combat.actions.time.time', side_effect=[0.0, 0.0, 0.0, 10.0]):
                result = click_image(device, cast('Any', template_key), timeout=0.1)
                assert result is False
                assert device.screenshot.call_count == 2
                assert mock_checker.find_any.call_count == 2
                device.click.assert_not_called()


def test_get_enemy_formation_returns_empty_when_no_ocr() -> None:
    device = MagicMock()
    assert get_enemy_formation(device, cast('Any', None)) == ''
    device.screenshot.assert_not_called()


class TestDismissResourceConfirm:
    """Tests for dismiss_resource_confirm."""

    @patch('autowsgr.combat.actions.ImageChecker')
    def test_no_confirm_found(self, mock_checker: MagicMock) -> None:
        with (
            patch('autowsgr.combat.actions.time.sleep'),
            patch('autowsgr.combat.actions.Templates'),
        ):
            mock_checker.find_any.return_value = None
            device = MagicMock()
            screen = MagicMock()
            dismiss_resource_confirm(device, screen)
        device.click.assert_not_called()

    @patch('autowsgr.combat.actions.ImageChecker')
    def test_confirm_found_and_clicked(self, mock_checker: MagicMock) -> None:
        with (
            patch('autowsgr.combat.actions.time.sleep'),
            patch('autowsgr.combat.actions.Templates'),
        ):
            detail = ImageMatchDetail(
                template_name='confirm',
                confidence=0.8,
                center=(0.5, 0.5),
                top_left=(0.4, 0.4),
                bottom_right=(0.6, 0.6),
            )
            mock_checker.find_any.return_value = detail
            device = MagicMock()
            screen = MagicMock()
            dismiss_resource_confirm(device, screen)
        device.click.assert_called_once_with(0.5, 0.5, delay=False)
