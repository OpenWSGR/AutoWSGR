"""隔离各用例的舰名别名设置。"""

from __future__ import annotations

import pytest

from autowsgr.vision.ocr_rules import set_user_ship_name_aliases


@pytest.fixture(autouse=True)
def _reset_ship_name_aliases():
    set_user_ship_name_aliases({})
    yield
    set_user_ship_name_aliases({})
