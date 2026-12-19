# SPDX-License-Identifier: MIT
"""The Space's chat with a backup endpoint: a turn the first endpoint cannot take streams live from the second."""

from __future__ import annotations

import importlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from openui_gradio.client import Config, OpenAIStream, Replay
from openui_gradio.gradio.session import RenderSession

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = 'root = Stack([TextContent("A live answer")])'
RECORDED = 'root = Stack([TextContent("A recorded answer")])'
EXAMPLE = "Show the example"


def sse(*events: dict[str, Any]) -> bytes:
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events) + b"data: [DONE]\n\n"


@pytest.fixture(scope="module")
def space(monkeypatch_module: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> Any:
    """space/app.py, imported the way the Space runs it: beside hub_models.py and its recorded answers."""
    for name in ("THESYS_API_KEY", "MONID_API_KEY", "BACKUP_API_KEY", "OPENAI_API_KEY"):
        monkeypatch_module.delenv(name, raising=False)
    here = tmp_path_factory.mktemp("space")
    shutil.copy(ROOT / "space" / "app.py", here / "app.py")
    shutil.copy(ROOT / "examples" / "hub_models.py", here / "hub_models.py")
    (here / "replays.jsonl").write_text("")
    monkeypatch_module.syspath_prepend(str(here))
    sys.modules.pop("app", None)
    return importlib.import_module("app")


@pytest.fixture(scope="module")
def monkeypatch_module() -> Any:
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def endpoints(monkeypatch: pytest.MonkeyPatch, space: Any, first: Any) -> list[str]:
    """The first endpoint answers with ``first`` (a response), the backup streams PROGRAM. Returns the models asked."""
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        asked.append(body["model"])
        if body["model"] == "gateway-model":
            return first
        return httpx.Response(200, content=sse({"choices": [{"delta": {"content": PROGRAM}}]}))

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(space, "OpenAIStream", lambda config: OpenAIStream(config, client=client))
    return asked


def chat(space: Any, **kwargs: Any) -> Any:
    replay = Replay(RECORDED, [RECORDED], [0], "recorded-model")
    return space.LiveChat(
        config=Config("https://gateway.example/v1", "test", "gateway-model"),
        replays={EXAMPLE: replay},
        backup=Config("https://backup.example/v1", "test", "backup-model"),
        **kwargs,
    )


def test_a_failure_on_the_first_endpoint_streams_from_the_backup(monkeypatch: pytest.MonkeyPatch, space: Any) -> None:
    asked = endpoints(monkeypatch, space, httpx.Response(500, json={"error": {"message": "upstream timeout"}}))
    app = chat(space)
    session = RenderSession(app.library, app.tools)
    turn = session.new_turn(user="a question with no recording")
    assert "".join(app.answer(session, turn)) == PROGRAM
    assert turn.source == "backup-model"
    assert asked == ["gateway-model", "backup-model"]


def test_after_the_first_endpoints_quota_turns_go_straight_to_the_backup(
    monkeypatch: pytest.MonkeyPatch, space: Any
) -> None:
    quota = {"error": {"message": "You've used today's free-model requests. They reset at 00:00 UTC."}}
    asked = endpoints(monkeypatch, space, httpx.Response(200, content=sse(quota)))
    app = chat(space)
    session = RenderSession(app.library, app.tools)
    for _ in range(2):
        turn = session.new_turn(user=EXAMPLE)
        assert "".join(app.answer(session, turn)) == PROGRAM
        assert turn.source == "backup-model"
    assert asked == ["gateway-model", "backup-model", "backup-model"]


def test_when_both_daily_limits_are_used_examples_replay(monkeypatch: pytest.MonkeyPatch, space: Any) -> None:
    asked = endpoints(
        monkeypatch, space, httpx.Response(200, content=sse({"choices": [{"delta": {"content": PROGRAM}}]}))
    )
    app = chat(space, daily_limit=1, backup_limit=1)
    session = RenderSession(app.library, app.tools)
    sources = []
    for _ in range(3):
        turn = session.new_turn(user=EXAMPLE)
        "".join(app.answer(session, turn))
        sources.append(turn.source)
    assert sources == ["gateway-model", "backup-model", "replay of a recorded recorded-model answer"]
    with pytest.raises(RuntimeError, match="come back at 00:00 UTC"):
        list(app.answer(session, session.new_turn(user="a question with no recording")))
    assert asked == ["gateway-model", "backup-model"]


def test_without_a_backup_the_chat_is_the_package_chat(monkeypatch: pytest.MonkeyPatch, space: Any) -> None:
    endpoints(monkeypatch, space, httpx.Response(500, json={}))
    monkeypatch.setattr("openui_gradio.gradio.chat.OpenAIStream", space.OpenAIStream)
    app = space.LiveChat(config=Config("https://gateway.example/v1", "test", "gateway-model"))
    assert app.backup is None
    session = RenderSession(app.library, app.tools)
    with pytest.raises(RuntimeError, match="500"):
        list(app.answer(session, session.new_turn(user="a question with no recording")))
