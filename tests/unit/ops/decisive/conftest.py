"""决战用例共用真实配置、状态机和决策逻辑。"""

from __future__ import annotations

from threading import Event
from unittest.mock import MagicMock

import pytest

from autowsgr.infra import DecisiveConfig
from autowsgr.ops.decisive import base
from autowsgr.ops.decisive.controller import DecisiveController


@pytest.fixture
def decisive_ctx(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    ctx = MagicMock()
    ctx.stop_event = Event()
    ctx.config.decisive_battle = DecisiveConfig(chapter=2)
    ctx.config.log.node_fusion_replay = False
    ctx.config.daily_automation = None
    ctx.config.quick_repair_threshold_seconds = None
    # 避免测试舰名进入其他测试共用的 OCR 词表。
    monkeypatch.setattr(base, 'update_shipnames', MagicMock())
    return ctx


@pytest.fixture
def decisive(decisive_ctx: MagicMock) -> DecisiveController:
    return DecisiveController(decisive_ctx, DecisiveConfig())
