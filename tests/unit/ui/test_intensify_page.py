from __future__ import annotations

import autowsgr.ui  # noqa: F401
from autowsgr.types import PageName
from autowsgr.ui.intensify_page import IntensifyPage
from autowsgr.ui.page import get_current_page, get_registered_pages

from tests.images import FIXTURES, read_rgb


def test_empty_intensify_home_is_registered_as_intensify_page() -> None:
    screen = read_rgb(FIXTURES / 'intensify-navigation' / 'cetus-intensify-home-empty.png')

    assert PageName.INTENSIFY.value in get_registered_pages()
    assert IntensifyPage.is_current_page(screen)
    assert (
        get_current_page(screen, candidates={PageName.INTENSIFY.value}) == PageName.INTENSIFY.value
    )
    assert get_current_page(screen) == PageName.INTENSIFY.value
