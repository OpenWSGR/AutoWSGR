"""UI 等待与重试的时间替身。"""

from unittest.mock import MagicMock

import pytest


@pytest.fixture
def fake_clock() -> MagicMock:
    """只替换被测模块的 time，按 sleep 请求的秒数推进时钟。"""
    clock = MagicMock()
    clock.monotonic.return_value = 0.0

    def advance(seconds: float) -> None:
        clock.monotonic.return_value += seconds

    clock.sleep.side_effect = advance
    return clock
