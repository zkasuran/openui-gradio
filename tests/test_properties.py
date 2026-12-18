# SPDX-License-Identifier: MIT
"""Property tests: streaming equals a batch parse for any chunking, and no input breaks the runtime."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import gradio as gr
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from openui_gradio import Render
from openui_gradio.gallery import GALLERY
from openui_gradio.gradio.session import RenderSession
from openui_gradio.lang.library import Library
from openui_gradio.lang.runtime import Runtime
from openui_gradio.libraries import chat_library, standard_library
from tests.conformance.harness import cases, evaluate_result, load_library, read_case

FIXTURE_LIB = load_library()
LIBS = {"standard": standard_library(), "chat": chat_library()}
ANSWERS = Path(__file__).parent / "corpus" / "answers.jsonl"


def corpus() -> list[tuple[str, Library]]:
    out: list[tuple[str, Library]] = []
    for case in cases():
        files = read_case(case)
        if "input.oui" in files:
            out.append((files["input.oui"], FIXTURE_LIB))
    out += [(e.program.strip(), LIBS[e.library]) for e in GALLERY]
    if ANSWERS.exists():
        rows = [json.loads(line) for line in ANSWERS.read_text(encoding="utf-8").splitlines()]
        out += [(r["text"], LIBS["chat" if r["library"] == "chat" else "standard"]) for r in rows[::6]]
    return out


PROGRAMS = corpus()


def canonical(rt: Runtime, library: Library) -> str:
    if rt.result is None:
        return json.dumps({"parse_error": rt.parse_error}, sort_keys=True)
    result = {k: v for k, v in evaluate_result(rt.result, library).items() if k != "tree"}
    return json.dumps(result, sort_keys=True, default=repr)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data())
def test_streaming_equals_batch_for_any_chunking(data: Any) -> None:
    """language.md, section 4: the program after the last chunk is the program parsed at once."""
    program, library = data.draw(st.sampled_from(PROGRAMS))
    cuts = sorted(data.draw(st.lists(st.integers(0, len(program)), max_size=24)))
    streamed = Runtime(library)
    for cut in cuts:
        streamed.update(program[:cut], streaming=True)
    streamed.update(program, streaming=False)
    batch = Runtime(library)
    batch.update(program, streaming=False)
    assert canonical(streamed, library) == canonical(batch, library)


TOKENS = st.sampled_from(
    [
        "root = ",
        "x = ",
        "$v = ",
        "Stack(",
        "Card(",
        "Button(",
        "Form(",
        "Input(",
        "Query(",
        "Mutation(",
        "Action(",
        "@Set(",
        "@Reset(",
        "@Run(",
        "@ToAssistant(",
        "@OpenUrl(",
        "@Each(",
        "@Count(",
        "[",
        "]",
        "(",
        ")",
        "{",
        "}",
        '"',
        "'",
        "\\",
        ",",
        ":",
        "?",
        " ",
        "\n",
        "$v",
        "1",
        "-2.5e3",
        "true",
        "null",
        "```openui\n",
        "```",
        "//",
        "/*",
        "*/",
        "+",
        "==",
        "!",
        ".",
        "..",
        "x.rows",
        'TextContent("hi")',
    ]
)
SOURCE = st.lists(st.one_of(TOKENS, st.text(max_size=3)), max_size=60).map("".join)


@settings(max_examples=400, deadline=None)
@given(text=SOURCE, library=st.sampled_from([FIXTURE_LIB, LIBS["standard"], LIBS["chat"]]))
def test_no_input_breaks_the_runtime(text: str, library: Library) -> None:
    rt = Runtime(library)
    rt.update(text, streaming=True)
    rt.tree()
    rt.update(text, streaming=False)
    rt.tree()
    assert isinstance(rt.errors(), list)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(text=SOURCE, streaming=st.booleans())
def test_no_input_breaks_the_renderer(text: str, streaming: bool) -> None:
    lib = LIBS["standard"]
    with gr.Blocks():
        view = Render(lib)
        session = RenderSession(lib)
        turn = session.new_turn(user="?")
        session.update(turn, text, streaming=streaming)
        view.draw(session)
