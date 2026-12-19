"""章节入口与船坞满时的退出条件。"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from autowsgr.infra import DecisiveConfig, DockFullError
from autowsgr.ops.decisive.chapter import DecisiveChapterOps
from autowsgr.types import PageName


if TYPE_CHECKING:
    from unittest.mock import MagicMock


def test_entry_selects_configured_chapter(decisive: DecisiveChapterOps) -> None:
    with (
        patch('autowsgr.ops.navigate.goto_page') as navigate,
        patch.object(decisive._battle_page, 'navigate_to_chapter') as select,
    ):
        decisive._prepare_entry_state()
    navigate.assert_called_once_with(decisive._ctx, PageName.DECISIVE_BATTLE)
    select.assert_called_once_with(2)


def test_disabled_destroy_leaves_dock_untouched(decisive: DecisiveChapterOps) -> None:
    with (
        patch('autowsgr.ops.destroy.destroy_ships_auto') as destroy,
        pytest.raises(DockFullError, match='未开启'),
    ):
        decisive._do_dock_full_destroy()
    destroy.assert_not_called()


@pytest.mark.parametrize('eligible', [True, False])
def test_destroy_requires_eligible_ships(decisive_ctx: MagicMock, eligible: bool) -> None:
    chapter = DecisiveChapterOps(decisive_ctx, DecisiveConfig(full_destroy=True))
    with patch('autowsgr.ops.destroy.destroy_ships_auto', return_value=eligible) as destroy:
        if eligible:
            chapter._do_dock_full_destroy()
        else:
            with pytest.raises(DockFullError, match='无可解装舰种'):
                chapter._do_dock_full_destroy()
    destroy.assert_called_once_with(decisive_ctx, from_dialog=True)
    decisive_ctx.ctrl.click.assert_not_called()
