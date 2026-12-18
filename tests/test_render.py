# SPDX-License-Identifier: MIT
"""The Gradio renderer without a browser: every component draws, keys stay unique and stable."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import gradio as gr
import pytest

from openui_gradio import Render
from openui_gradio.gallery import GALLERY
from openui_gradio.gradio.draw import COMPONENTS
from openui_gradio.gradio.session import RenderSession
from openui_gradio.lang.values import Element
from openui_gradio.libraries import chat_library, standard_library

LIBS = {"standard": standard_library(), "chat": chat_library()}
ANSWERS = Path(__file__).parent / "corpus" / "answers.jsonl"


def draw(program: str, library: str = "standard", streaming: bool = False) -> tuple[gr.Blocks, RenderSession]:
    with gr.Blocks() as demo:
        view = Render(LIBS[library])
        session = RenderSession(LIBS[library])
        turn = session.new_turn(user="a question")
        session.update(turn, program, streaming=streaming)
        view.draw(session)
    return demo, session


def keys(demo: gr.Blocks) -> list[Any]:
    return [b.key for b in demo.blocks.values() if getattr(b, "key", None) is not None]


def used_names(value: Any, out: set[str]) -> set[str]:
    if isinstance(value, Element):
        out.add(value.type_name)
        for v in value.props.values():
            used_names(v, out)
    elif isinstance(value, list):
        for v in value:
            used_names(v, out)
    elif isinstance(value, dict):
        for v in value.values():
            used_names(v, out)
    return out


def test_the_registry_draws_all_86_components_of_both_libraries() -> None:
    names = set(LIBS["standard"].spec["components"]) | set(LIBS["chat"].spec["components"])
    assert len(LIBS["standard"].spec["components"]) == 82
    assert len(LIBS["chat"].spec["components"]) == 84
    assert len(names) == 86
    assert names == set(COMPONENTS)


def test_the_gallery_uses_every_component() -> None:
    seen: set[str] = set()
    for example in GALLERY:
        _, session = draw(example.program.strip(), example.library)
        used_names(session.turns[-1].runtime.tree(), seen)
    assert seen >= set(COMPONENTS)


@pytest.mark.parametrize("example", GALLERY, ids=[e.title for e in GALLERY])
def test_each_gallery_program_draws_clean(example: Any) -> None:
    demo, session = draw(example.program.strip(), example.library)
    turn = session.turns[-1]
    assert turn.runtime.errors() == []
    assert turn.status == "done"
    found = keys(demo)
    assert len(found) == len(set(found)), "every Gradio key is unique within a render"
    assert not [b for b in demo.blocks.values() if isinstance(b, gr.Markdown) and "Unknown component" in str(b.value)]


def test_markdown_from_the_model_is_sanitized() -> None:
    demo, _ = draw('root = Stack([TextContent("<img src=x onerror=alert(1)> **bold**")])')
    markdowns = [b for b in demo.blocks.values() if isinstance(b, gr.Markdown)]
    assert markdowns
    assert all(b.sanitize_html for b in markdowns)


def test_keys_survive_streaming() -> None:
    """A component drawn early keeps its key as the answer grows, so Gradio keeps its value and focus."""
    program = (
        'root = Stack([title, form])\ntitle = CardHeader("Book")\n'
        'form = Form("f", Buttons([Button("Go")]), [FormControl("Name", Input("name", "Your name"))])\n'
    )
    cut = program.index("form =")
    early, _ = draw(program[: cut + 20], streaming=True)
    late, _ = draw(program, streaming=False)
    early_keys = {k for k in keys(early) if "Textbox" in str(k) or "CardHeader" in str(k) or "Markdown" in str(k)}
    assert early_keys
    assert early_keys <= set(keys(late))


def _answers(limit: int) -> list[dict[str, Any]]:
    if not ANSWERS.exists():
        return []
    rows = [json.loads(line) for line in ANSWERS.read_text(encoding="utf-8").splitlines()]
    return rows[:: max(1, len(rows) // limit)][:limit]


@pytest.mark.parametrize("answer", _answers(12), ids=lambda a: f"{a['id']}-{a['model'].split('/')[-1]}")
def test_recorded_answers_draw_at_every_tenth_chunk(answer: dict[str, Any]) -> None:
    """Partial programs are the normal case while streaming: none of them may break the render."""
    library = "chat" if answer["library"] == "chat" else "standard"
    text = ""
    for n, piece in enumerate(answer["chunks"]):
        text += piece
        if n % 10 == 0:
            draw(text, library, streaming=True)
    demo, session = draw(answer["text"], library)
    assert session.turns[-1].status == "done"
    counts = Counter(type(b).__name__ for b in demo.blocks.values())
    assert sum(counts.values()) > 3


def test_an_app_adds_its_own_component() -> None:
    """``Library.extend`` teaches the model a component; ``components=`` draws it."""
    from openui_gradio.gradio.draw import Ctx, md_escape

    lib = standard_library().extend(
        "Rating",
        {"label": {"type": "string"}, "stars": {"type": "number"}},
        "A score out of five stars",
        required=["label", "stars"],
    )
    assert "Rating(label: string, stars: number)" in lib.system_prompt()

    def rating(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
        stars = int(el.props.get("stars") or 0)
        gr.Markdown(
            f"{md_escape(el.props.get('label'))} {'★' * stars}{'☆' * (5 - stars)}", key=ctx.key(path, "Markdown")
        )

    with gr.Blocks() as demo:
        view = Render(lib, components={"Rating": rating})
        session = RenderSession(lib)
        turn = view.show(session, 'root = Stack([Rating("Masala chai", 4)])')
        view.draw(session)
    assert turn.runtime.errors() == []
    assert any(isinstance(b, gr.Markdown) and "★★★★☆" in str(b.value) for b in demo.blocks.values())


def test_a_replay_keeps_its_timing_and_cuts_long_pauses() -> None:
    import time

    from openui_gradio.client import Replay

    # 3 s of thinking before the first chunk, then 0.1 s between chunks
    replay = Replay("abc", ["a", "b", "c"], [3000, 3100, 3200], "m", max_pause=0.2)
    start = time.monotonic()
    arrived = []
    for _ in replay.stream():
        arrived.append(time.monotonic() - start)
    assert 0.15 < arrived[0] < 0.45, "the 3 s pause is cut to 0.2 s"
    assert 0.07 < arrived[1] - arrived[0] < 0.25 and 0.07 < arrived[2] - arrived[1] < 0.25, (
        "short gaps keep their length"
    )


def _child_types(block: Any, out: dict[Any, list[str]]) -> dict[Any, list[str]]:
    kids = getattr(block, "children", None)
    if kids is not None and getattr(block, "key", None) is not None:
        out[block.key] = [type(k).__name__ for k in kids]
        for k in kids:
            _child_types(k, out)
    return out


@pytest.mark.parametrize("answer", _answers(18), ids=lambda a: f"{a['id']}-{a['model'].split('/')[-1]}")
def test_child_positions_never_change_type_while_streaming(answer: dict[str, Any]) -> None:
    """Gradio's frontend mounts children by position. Each container's child types may only grow at
    the end from one frame to the next, so no component instance ever receives another type's props."""
    from gradio.context import LocalContext

    lib = LIBS["chat" if answer["library"] == "chat" else "standard"]
    session = RenderSession(lib)
    turn = session.new_turn(user="q")
    key_map: dict[Any, int] = {}
    before: dict[Any, list[str]] = {}
    text = ""
    pieces = [*answer["chunks"], None]
    with gr.Blocks() as demo:
        view = Render(lib)
        for n, piece in enumerate(pieces):
            text += piece or ""
            if piece is not None and n % 3:
                continue  # the app also skips frames: about ten a second
            session.update(turn, text, streaming=piece is not None)
            token = LocalContext.key_to_id_map.set(key_map)
            try:
                root = view.draw(session)
            finally:
                LocalContext.key_to_id_map.reset(token)
            demo.children.remove(root)
            now = _child_types(root, {})
            for key, kinds in now.items():
                old = before.get(key, [])
                assert kinds[: len(old)] == old, f"{key}: {old} became {kinds}"
            before = {**before, **now}


def test_an_error_inside_the_stream_is_reported() -> None:
    """The OpenUI Gateway answers HTTP 200 and sends quota or credit errors as a stream event."""
    import httpx

    from openui_gradio.client import Config, ModelError, OpenAIStream

    body = b'data: {"error":{"message":"google/gemini-3.7-flash needs credits","type":"insufficient_balance"}}\n\n'
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    stream = OpenAIStream(
        Config(api_key="test", model="google/gemini-3.7-flash"), client=httpx.Client(transport=transport)
    )
    with pytest.raises(ModelError, match="needs credits"):
        list(stream.stream([{"role": "user", "content": "hi"}]))


def test_a_query_whose_tool_fails_says_the_page_shows_sample_values() -> None:
    def lookup(args: dict[str, Any]) -> Any:
        raise RuntimeError("today's $0.05 Monid budget for this app is used up")

    program = 'root = Stack([TextContent("" + data.output.n)])\ndata = Query("lookup", {}, {output: {n: 0}})'
    with gr.Blocks() as demo:
        view = Render(LIBS["standard"], {"lookup": lookup})
        session = view.state.value
        session.update(session.new_turn(user="a question"), program, streaming=False)
        view.draw(session)
    warnings = [b.value for b in demo.blocks.values() if "oui-v-warning" in (getattr(b, "elem_classes", None) or [])]
    assert len(warnings) == 1
    assert warnings[0].startswith("⚠ Live data did not load, so this shows the sample values")
    assert "budget for this app is used up" in warnings[0]


def test_the_meta_line_counts_every_list_item() -> None:
    """List items drawn by their block (ListBlock, card blocks) count as components too."""
    program = 'root = Stack([ListBlock([ListItem("a"), ListItem("b"), ListItem("c")])])'
    demo, _ = draw(program)
    meta = [b.value for b in demo.blocks.values() if "oui-turn-meta" in (getattr(b, "elem_classes", None) or [])]
    assert meta[0].endswith("· 5 components")
