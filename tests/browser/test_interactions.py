# SPDX-License-Identifier: MIT
"""The suite's 12 interaction cases, clicked and typed through the real Gradio app in Chromium.

The conformance harness checks the runtime alone. Here the same cases go through everything a user
touches: Gradio's components, its event queue, the renderer's handlers and window.open for links.
"""

from __future__ import annotations

import json
import time
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest

from tests.browser.conftest import serve
from tests.conformance.harness import cases, compare_interactions, read_case

CASES = [c for c in cases() if "interactions.json" in read_case(c)]
pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def app_url() -> Iterator[str]:
    with serve("tests.browser.interactions_app") as url:
        yield url


def results(url: str, case: str) -> dict[str, Any]:
    with urllib.request.urlopen(f"{url}oui-results?case={case}", timeout=5) as r:
        return json.loads(r.read())


def settle(url: str, case: str, before: dict[str, Any], timeout: float = 3.0) -> dict[str, Any]:
    """Wait until the server shows the step's effect (or a short timeout for steps with none)."""
    deadline = time.monotonic() + timeout
    now = results(url, case)
    while now == before and time.monotonic() < deadline:
        time.sleep(0.1)
        now = results(url, case)
    return now


def test_twelve_interaction_cases_exist() -> None:
    assert len(CASES) == 12


@pytest.mark.parametrize("case", CASES)
def test_interaction_case_in_chromium(case: str, app_url: str, browser: Any) -> None:
    spec = json.loads(read_case(case)["interactions.json"])
    context = browser.new_context()
    context.route("https://openui.com/**", lambda route: route.fulfill(status=200, body="opened"))
    page = context.new_page()
    popups: list[Any] = []
    context.on("page", lambda p: popups.append(p))
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(f"{app_url}?case={case}")
    page.wait_for_selector(".oui-answer [id^=oui-t0-]", timeout=30000)
    while not results(app_url, case).get("ready"):
        time.sleep(0.1)
    for step in spec["interactions"]:
        if "tool" in step:
            continue
        before = results(app_url, case)
        if "type" in step:
            sid, value = step["type"]
            box = page.locator(f"#oui-t0-{sid} input, #oui-t0-{sid} textarea").first
            # The suite sets the whole value at once: place all but the last character, then press the
            # last key, so Gradio sends one input event that carries the full value.
            box.fill(value[:-1])
            box.press(value[-1])
        else:
            page.locator(f"#oui-t0-{step['click']}").click()
        settle(app_url, case, before)
        time.sleep(0.5)  # let the re-render land before the next click, as a person would
    time.sleep(0.4)
    final = results(app_url, case)
    diffs = compare_interactions(spec["expected"], final["events"], lambda k: final["state"].get(k), final["toolCalls"])
    wanted = sorted(
        e["params"]["url"].rstrip("/") for e in spec["expected"].get("events") or [] if e.get("type") == "open_url"
    )
    deadline = time.monotonic() + 5
    while len(popups) < len(wanted) and time.monotonic() < deadline:
        page.wait_for_timeout(100)
    for popup in popups:
        popup.wait_for_load_state()
    opened = sorted(p.url.rstrip("/") for p in popups)
    context.close()
    assert diffs == []
    assert opened == wanted, "every @OpenUrl click opens its URL in a new tab"
    assert errors == []
