"""决战配置覆盖与跨小关的追踪会话。"""

from unittest.mock import MagicMock, patch

from autowsgr.constants import DECISIVE_SKILL_NAMES
from autowsgr.infra import DecisiveConfig
from autowsgr.ops.decisive.base import DecisiveBase


def test_only_explicit_options_override_user_config(decisive_ctx: MagicMock) -> None:
    decisive_ctx.config.decisive_battle = DecisiveConfig(
        chapter=3, full_destroy=True, level1=['A'], level2=['B']
    )
    with patch('autowsgr.ops.decisive.base.update_shipnames') as register:
        controller = DecisiveBase(decisive_ctx, DecisiveConfig(full_destroy=False, level2=['C']))
    assert controller.state.chapter == 3
    assert controller._config.full_destroy is False
    assert controller._config.level1 == ['A']
    register.assert_called_once_with(['A', 'C', *DECISIVE_SKILL_NAMES])
    assert decisive_ctx.config.decisive_battle.level2 == ['B']


def test_tracking_reuses_stage_and_releases_old_session(decisive_ctx: MagicMock) -> None:
    decisive_ctx.config.decisive_battle = None
    controller = DecisiveBase(decisive_ctx, DecisiveConfig(chapter=6))
    controller.state.stage = controller._known_start_stage = 1
    first, second = MagicMock(stage=1), MagicMock(stage=2)
    with patch(
        'autowsgr.ops.decisive.base.DecisiveTrackingSession', side_effect=[first, second]
    ) as start:
        assert controller._ensure_tracking() is first
        assert controller._ensure_tracking() is first
        controller._battle_encounter_id = 'old'
        controller.state.stage = 2
        assert controller._ensure_tracking() is second
    first.finish.assert_called_once_with()
    assert controller._battle_encounter_id is None
    assert [call.kwargs['known_start'] for call in start.call_args_list] == [True, False]
    controller._close_tracking()
    controller._close_tracking()
    second.finish.assert_called_once_with()
