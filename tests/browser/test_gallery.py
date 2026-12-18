# SPDX-License-Identifier: MIT
"""All 86 components in Chromium: phone and desktop widths, light and dark, no errors, no overflow."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from openui_gradio.gallery import GALLERY
from tests.browser.conftest import serve

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def gallery_url() -> Iterator[str]:
    with serve("tests.browser.gallery_app") as url:
        yield url


@pytest.mark.parametrize("width", [390, 1360])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_gallery_renders_clean(gallery_url: str, browser: Any, width: int, theme: str) -> None:
    page = browser.new_page(viewport={"width": width, "height": 900}, color_scheme=theme)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
    page.goto(f"{gallery_url}?__theme={theme}")
    page.wait_for_function(f"document.querySelectorAll('.oui-answer').length >= {len(GALLERY)}", timeout=60000)
    page.wait_for_timeout(2500)
    answers = page.locator(".oui-answer")
    assert answers.count() == len(GALLERY)
    empty = [n for n in range(answers.count()) if answers.nth(n).bounding_box()["height"] < 20]
    assert empty == [], "every gallery answer draws something"
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    page.close()
    assert errors == []
    assert overflow <= 1, f"the page scrolls sideways by {overflow}px at {width}px"
