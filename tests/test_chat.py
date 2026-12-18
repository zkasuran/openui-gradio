# SPDX-License-Identifier: MIT
"""ChatApp without a browser: where an answer comes from, the recorded fallback and the paid-call receipt."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import gradio as gr
import httpx
import pytest

from openui_gradio.client import Config, OpenAIStream, Replay
from openui_gradio.gradio.chat import ChatApp
from openui_gradio.gradio.session import RenderSession

PROGRAM = 'root = Stack([TextContent("A recorded answer")])'
EXAMPLE = "Show the example"


def sse(*events: dict[str, Any]) -> bytes:
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events) + b"data: [DONE]\n\n"


def model(monkeypatch: pytest.MonkeyPatch, answer: Callable[[int], httpx.Response]) -> list[dict[str, Any]]:
    """Send the app's model requests to ``answer(n)`` and return the request bodies."""
    bodies: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return answer(len(bodies) - 1)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr("openui_gradio.gradio.chat.OpenAIStream", lambda config: OpenAIStream(config, client=client))
    return bodies


def shown(markdown: str) -> str:
    """The text a Markdown block shows: the renderer escapes model text, the reader sees it unescaped."""
    return re.sub(r"\\(.)", r"\1", markdown)


def chat_app(**kwargs: Any) -> ChatApp:
    replay = Replay(PROGRAM, [PROGRAM[:20], PROGRAM[20:]], [0, 0], "recorded-model")
    return ChatApp(config=Config(api_key="test", model="live-model"), replays={EXAMPLE: replay}, **kwargs)


def test_live_answers_stop_at_the_daily_limit_then_examples_replay() -> None:
    chat = chat_app(daily_limit=1)
    assert chat.source(EXAMPLE) == ("live-model", None)
    label, replay = chat.source(EXAMPLE.upper())
    assert label == "replay of a recorded recorded-model answer"
    assert replay is not None and "".join(replay) == PROGRAM
    assert chat.source("a question with no recording") == ("", None)


def test_an_example_replays_its_recording_when_the_live_model_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    model(monkeypatch, lambda n: httpx.Response(500, json={"error": {"message": "upstream timeout"}}))
    chat = chat_app()
    session = RenderSession(chat.library, chat.tools)
    turn = session.new_turn(user=EXAMPLE)
    assert "".join(chat.answer(session, turn)) == PROGRAM
    assert turn.source.startswith("replay of a recorded recorded-model answer, because the live model failed")
    assert "500" in turn.source


def test_a_failure_on_a_question_with_no_recording_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    model(monkeypatch, lambda n: httpx.Response(500, json={}))
    chat = chat_app()
    session = RenderSession(chat.library, chat.tools)
    with pytest.raises(RuntimeError, match="500"):
        list(chat.answer(session, session.new_turn(user="a question with no recording")))


def test_after_the_daily_quota_no_turn_asks_the_model_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Gateway reports its daily free-model limit inside a 200 stream: the app stops asking until 00:00 UTC."""
    quota = {"error": {"message": "You've used today's free-model requests. They reset at 00:00 UTC."}}
    bodies = model(monkeypatch, lambda n: httpx.Response(200, content=sse(quota)))
    chat = chat_app()
    session = RenderSession(chat.library, chat.tools)
    first = session.new_turn(user=EXAMPLE)
    assert "".join(chat.answer(session, first)) == PROGRAM
    assert first.source == ("replay of a recorded recorded-model answer, because today's live answers are used up")
    second = session.new_turn(user=EXAMPLE)
    assert "".join(chat.answer(session, second)) == PROGRAM
    assert second.source == "replay of a recorded recorded-model answer"
    with pytest.raises(RuntimeError, match="come back at 00:00 UTC"):
        list(chat.answer(session, session.new_turn(user="a question with no recording")))
    assert len(bodies) == 1  # only the first turn reached the model


def test_paid_tool_calls_are_on_the_turn_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model calls the tool while it writes, then the program's Query calls it again from a cache."""
    calls: list[dict[str, Any]] = []

    def lookup(args: dict[str, Any]) -> dict[str, Any]:
        calls.append(args)
        return {"output": {"n": 7}, "price_usd": 0.0002, "cached": len(calls) > 1}

    tool_call = {
        "choices": [
            {"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "lookup", "arguments": "{}"}}]}}
        ]
    }
    program = 'root = Stack([TextContent("" + data.output.n)])\ndata = Query("lookup", {}, {output: {n: 0}})'
    text = {"choices": [{"delta": {"content": program}}]}
    bodies = model(monkeypatch, lambda n: httpx.Response(200, content=sse(tool_call if n == 0 else text)))
    spec = {"name": "lookup", "description": "Look a number up", "inputSchema": {"type": "object", "properties": {}}}
    with gr.Blocks() as demo:
        chat = ChatApp(tools={"lookup": lookup}, tool_specs=[spec], config=Config(api_key="test", model="live-model"))
        render = chat.ui()
        session = render.state.value
        list(chat.respond("Look it up", session, 0))
        render.draw(session)
    assert bodies[0]["tools"][0]["function"]["name"] == "lookup"
    assert len(calls) == 2
    meta = [b.value for b in demo.blocks.values() if "oui-turn-meta" in (getattr(b, "elem_classes", None) or [])]
    assert len(meta) == 1
    assert meta[0].startswith("live-model · ")
    assert meta[0].endswith(" · 1 paid tool call, $0.00020 · 1 tool call from cache, free")


def test_a_tool_result_sent_back_to_the_model_is_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    tool_call = {
        "choices": [
            {"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "big", "arguments": "{}"}}]}}
        ]
    }
    text = {"choices": [{"delta": {"content": PROGRAM}}]}
    bodies = model(monkeypatch, lambda n: httpx.Response(200, content=sse(tool_call if n == 0 else text)))
    spec = {"name": "big", "description": "A large result", "inputSchema": {"type": "object", "properties": {}}}
    chat = ChatApp(
        tools={"big": lambda args: {"page": "x" * 50_000}},
        tool_specs=[spec],
        config=Config(api_key="test", model="live-model"),
    )
    session = RenderSession(chat.library, chat.tools)
    assert "".join(chat.answer(session, session.new_turn(user="Read the page"))) == PROGRAM
    assert len(bodies[1]["messages"][-1]["content"]) == 12_000


def test_tool_calls_show_while_the_model_writes_and_stay_in_the_source_panel(monkeypatch: pytest.MonkeyPatch) -> None:
    """A long lookup is visible: each finished tool call is drawn before any text arrives."""
    from openui_gradio.gradio.session import step_line

    assert step_line("monid_run", {"provider": "litescrape", "endpoint": "/hackernews/stories", "input": {}}) == (
        "monid_run(litescrape, /hackernews/stories)"
    )
    tool_call = {
        "choices": [
            {
                "delta": {
                    "tool_calls": [
                        {"index": 0, "id": "c1", "function": {"name": "lookup", "arguments": '{"q": "top stories"}'}}
                    ]
                }
            }
        ]
    }
    text = {"choices": [{"delta": {"content": PROGRAM}}]}
    model(monkeypatch, lambda n: httpx.Response(200, content=sse(tool_call if n == 0 else text)))
    spec = {"name": "lookup", "description": "Look up", "inputSchema": {"type": "object", "properties": {}}}
    with gr.Blocks() as demo:
        chat = ChatApp(
            tools={"lookup": lambda args: {"output": [], "price_usd": 0.0001}},
            tool_specs=[spec],
            config=Config(api_key="test", model="live-model"),
        )
        render = chat.ui()
        session = render.state.value
        turn = session.new_turn(user="Look it up")
        pieces = chat.answer(session, turn)
        first = next(pieces)  # the tool call has run; the first text piece has arrived
        assert turn.steps == ["lookup(top stories) · $0.00010"]
        assert session.tick() is True  # the timer redraws a step nobody has seen yet
        render.draw(session)
        assert session.tick() is False
        streaming = [
            b.value for b in demo.blocks.values() if "oui-stream-note" in (getattr(b, "elem_classes", None) or [])
        ]
        assert "✓ lookup(top stories) · $0.00010" in [shown(v) for v in streaming]
        rest = "".join(pieces)
        session.update(turn, first + rest, streaming=False)
        render.draw(session)
    panel = [
        b.value for b in demo.blocks.values() if isinstance(b, gr.Markdown) and "**Tool calls**" in (b.value or "")
    ]
    assert panel and "- lookup(top stories) · $0.00010" in shown(panel[-1])
