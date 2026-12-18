# SPDX-License-Identifier: MIT
"""One test per row of SECURITY.md: what a hostile answer or tool can and cannot make the app do."""

from __future__ import annotations

import asyncio
import concurrent.futures
import http.server
import threading
from typing import Any

import gradio as gr
import pytest
from gradio import processing_utils
from markdown_it import MarkdownIt

from openui_gradio import Render
from openui_gradio.gradio.draw import inline_md, md_escape, open_urls, safe_url
from openui_gradio.gradio.session import MAX_NESTING, MAX_RESPONSE_CHARS, RenderSession
from openui_gradio.lang.runtime import Runtime
from openui_gradio.lang.values import Element
from openui_gradio.libraries import standard_library

LIB = standard_library()


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        " javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "file:///etc/passwd",
        "//evil.example/x",
        "/relative/path",
        "about:blank",
        "",
        "https://",
        "https://example.com/" + "a" * 2100,
        None,
        42,
    ],
)
def test_unsafe_urls_are_refused(url: Any) -> None:
    assert safe_url(url) is None


def test_safe_urls_pass_and_svg_images_do_not() -> None:
    assert safe_url("https://www.openui.com/docs") == "https://www.openui.com/docs"
    assert safe_url("http://example.com/a.png", image=True) == "http://example.com/a.png"
    assert safe_url("https://example.com/logo.svg", image=True) is None
    assert safe_url("https://example.com/logo.SVG?x=1", image=True) is None


def test_open_url_opens_only_safe_urls() -> None:
    plan = {
        "steps": [{"type": "open_url", "url": "javascript:alert(1)"}, {"type": "open_url", "url": "https://ok.example"}]
    }
    assert open_urls(plan) == ["https://ok.example"]
    assert open_urls({"type": "open_url", "url": "data:text/html,x"}) == []


def test_model_text_cannot_inject_markdown_or_html() -> None:
    hostile = "<img src=x onerror=alert(1)>[click](javascript:alert(1)) **x** <script>alert(2)</script>"
    rendered = MarkdownIt("commonmark").render(md_escape(hostile))
    assert "<img" not in rendered and "<a " not in rendered and "<strong>" not in rendered and "<script" not in rendered
    assert "&lt;img src=x onerror=alert(1)&gt;" in rendered  # shown as text
    tag = inline_md(Element("Tag", {"text": "<script>alert(1)</script>", "variant": "info"}))
    assert "<script>" not in tag and "&lt;script&gt;" in tag


def test_images_are_never_fetched_by_the_server() -> None:
    """Image URLs go to the page for the browser to load: the server makes no request (no SSRF)."""
    hits: list[str] = []

    class Count(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Count)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/meta-data.png"
    program = f'root = Stack([Image("x", "{url}"), ImageGallery([{{src: "{url}", alt: "a"}}]), ImageBlock("{url}")])'
    try:
        with gr.Blocks() as demo:
            view = Render(LIB)
            session = RenderSession(LIB)
            view.show(session, program)
            view.draw(session)
        assert not [b for b in demo.blocks.values() if isinstance(b, gr.Image)]
        galleries = [b for b in demo.blocks.values() if isinstance(b, gr.Gallery)]
        assert galleries
        for b in galleries:  # the step Gradio runs before sending a value to the page
            # In its own thread: the browser tests keep an event loop running in this one.
            move = processing_utils.async_move_files_to_cache(b.value, b, postprocess=True)
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                pool.submit(asyncio.run, move).result()
        demo.get_config_file()
    finally:
        server.shutdown()
    assert hits == []


def test_tool_names_outside_the_registry_are_not_called() -> None:
    calls: list[str] = []
    tools = {"list_items": lambda args: calls.append("list_items") or {"rows": []}}
    rt = Runtime(LIB, tools=tools)
    rt.update(
        'root = Stack([Table([Col("a", q.rows)])])\nq = Query("delete_everything", {}, {rows: []})', streaming=False
    )
    codes = [e.get("code") for e in rt.errors()]
    assert "tool-not-found" in codes
    assert calls == []


def test_oversized_answers_are_cut() -> None:
    session = RenderSession(LIB)
    turn = session.new_turn()
    session.update(turn, 'root = Stack([TextContent("' + "x" * (MAX_RESPONSE_CHARS + 10) + '")])', streaming=False)
    assert len(turn.text) == MAX_RESPONSE_CHARS
    assert turn.error and "cut" in turn.error


@pytest.mark.parametrize("depth", [MAX_NESTING + 1, 3_000, 50_000])
def test_deep_nesting_is_refused_without_a_crash(depth: int) -> None:
    session = RenderSession(LIB)
    turn = session.new_turn()
    session.update(turn, "root = Stack(" + "[" * depth + "]" * depth + ")", streaming=False)
    assert turn.status == "error"
    assert turn.error


def test_the_core_reports_deep_nesting_as_an_error() -> None:
    rt = Runtime(LIB)
    rt.update("root = Stack(" + "[" * 5_000 + ")", streaming=False)
    assert rt.result is None or rt.errors()


def test_actions_run_only_on_a_click() -> None:
    """An answer full of @ToAssistant buttons sends nothing until a person clicks one: no loop."""
    session = RenderSession(LIB)
    turn = session.new_turn()
    program = (
        'root = Stack([Buttons([Button("a", Action([@ToAssistant("a")])), Button("b", Action([@ToAssistant("b")]))])])'
    )
    session.update(turn, program, streaming=False)
    assert session.take_messages() == []
    session.trigger(turn, "a", None, turn.runtime.tree().props["children"][0].props["buttons"][0].props["action"])
    assert [m for m, _ in session.take_messages()] == ["a"]
    assert session.take_messages() == []


def test_actions_wait_for_the_stream_to_end() -> None:
    session = RenderSession(LIB)
    turn = session.new_turn()
    session.update(turn, 'root = Stack([Button("a", Action([@ToAssistant("a")]))])', streaming=True)
    button = turn.runtime.tree().props["children"][0]
    session.trigger(turn, "a", None, button.props["action"])
    assert session.take_messages() == []


def test_component_count_is_capped() -> None:
    from openui_gradio.gradio.draw import MAX_ELEMENTS

    program = "root = Stack([" + ", ".join(f'TextContent("{n}")' for n in range(MAX_ELEMENTS + 500)) + "])"
    with gr.Blocks() as demo:
        view = Render(LIB)
        session = RenderSession(LIB)
        view.show(session, program)
        view.draw(session)
    texts = [b for b in demo.blocks.values() if isinstance(b, gr.Markdown)]
    assert len(texts) < MAX_ELEMENTS + 20
    assert any("longer than" in str(b.value) for b in texts)


def test_table_rows_are_capped() -> None:
    from openui_gradio.gradio.draw import MAX_TABLE_ROWS

    rows = ", ".join(str(n) for n in range(MAX_TABLE_ROWS * 3))
    with gr.Blocks() as demo:
        view = Render(LIB)
        session = RenderSession(LIB)
        view.show(session, f'root = Stack([Table([Col("n", [{rows}], "number")])])')
        view.draw(session)
    (table,) = [b for b in demo.blocks.values() if isinstance(b, gr.Dataframe)]
    assert len(table.value["data"]) == MAX_TABLE_ROWS
