"""Tests for autowsgr.emulator.controller.protocol."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from inspect import isabstract

import pytest

from autowsgr.emulator.controller.protocol import AndroidController, DeviceInfo
from autowsgr.emulator.controller.scrcpy import ScrcpyController


def test_device_info_is_an_immutable_snapshot() -> None:
    info = DeviceInfo(serial='test', resolution=(1920, 1080))
    rotated = replace(info, resolution=(1080, 1920))
    assert rotated.serial == info.serial
    assert rotated.resolution != info.resolution
    with pytest.raises(FrozenInstanceError):
        info.serial = 'other'  # ty: ignore[invalid-assignment]  # 验证运行时只读约束


def test_scrcpy_implements_controller_including_scroll() -> None:
    assert isabstract(AndroidController)
    assert 'scroll' in AndroidController.__abstractmethods__
    assert issubclass(ScrcpyController, AndroidController)
    assert not isabstract(ScrcpyController)
