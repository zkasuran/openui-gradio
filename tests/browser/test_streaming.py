# SPDX-License-Identifier: MIT
"""Typing into a form while the answer is still streaming: every character, the focus and the caret stay."""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest

from tests.browser.conftest import serve

pytestmark = pytest.mark.browser
TYPED = "The quick brown fox jumps over 12345"  # 36 characters


@pytest.fixture(scope="module")
def stream_url() -> Iterator[str]:
    with serve("tests.browser.stream_app") as url:
        yield url


def results(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(f"{url}oui-results", timeout=5) as r:
        return json.loads(r.read())


@pytest.mark.parametrize("latency_ms", [0, 200], ids=["local", "200ms-network"])
def test_keystrokes_during_the_stream_are_kept(stream_url: str, browser: Any, latency_ms: int) -> None:
    """Over a real network several frames arrive between two keystrokes (a hosted Space): 200 ms each way."""
    page = browser.new_page(viewport={"width": 1100, "height": 900})
    if latency_ms:
        cdp = page.context.new_cdp_session(page)
        cdp.send("Network.enable")
        cdp.send(
            "Network.emulateNetworkConditions",
            {"offline": False, "latency": latency_ms, "downloadThroughput": -1, "uploadThroughput": -1},
        )
    # Any non-string value that reaches a Markdown's trim() is recorded instead of throwing.
    page.add_init_script(
        "window.__leaks = []; Object.defineProperty(Object.prototype, 'trim', {configurable: true, writable: true,"
        " value: function () { window.__leaks.push(Object.keys(this).join(',')); return ''; }});"
    )
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(stream_url)
    page.wait_for_selector("#start")
    page.click("#start")
    box = page.locator("#oui-t0-nameInput textarea, #oui-t0-nameInput input").first
    box.wait_for(timeout=20000)
    box.click()
    box.press_sequentially(TYPED, delay=40)
    during = results(stream_url)
    page.wait_for_selector(".oui-turn-meta", timeout=60000)
    page.wait_for_timeout(500)
    value = box.input_value()
    focused = box.evaluate("e => document.activeElement === e")
    caret = box.evaluate("e => [e.selectionStart, e.selectionEnd]")
    final = results(stream_url)
    leaks = page.evaluate("window.__leaks")
    page.close()
    assert leaks == [], "no component received another component's value"
    assert during["status"] == "streaming", "the typing happened while the answer streamed"
    assert value == TYPED, "no character was lost"
    assert focused, "the field kept the focus through every re-render"
    assert caret == [len(TYPED), len(TYPED)], "the caret stayed at the end of the text"
    assert final["state"]["signup"]["name"]["value"] == TYPED, "the server has what was typed"
    renders = [r[0] for r in final["renders"]]
    busiest = max(sum(1 for t in renders if s <= t < s + 1) for s in renders)
    assert busiest <= 12, f"renders are coalesced to about ten a second, saw {busiest}"
    assert errors == []
