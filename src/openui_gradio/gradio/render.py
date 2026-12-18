# SPDX-License-Identifier: MIT
"""``Render``: a Gradio component that shows OpenUI answers as native, live Gradio interfaces.

    import gradio as gr
    import openui_gradio as og

    with gr.Blocks() as demo:
        view = og.Render(tools={"search_models": search_models})
        prompt = gr.Textbox()
        prompt.submit(view.respond(my_stream), [prompt, view.state, view.tick], [view.tick])
    demo.launch(css=og.CSS)

``my_stream(message, session)`` yields text pieces of OpenUI Lang (from any model). The answer draws
as it streams, at most ten times a second; inputs work before it finishes and keep their value,
focus and caret; queries run when the stream ends; clicks run the program's actions.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import gradio as gr

from ..lang.library import Library
from ..lang.queries import Tool
from ..lang.values import Element
from .draw import Ctx, Draw, md_escape
from .session import RenderSession, Turn
from .slots import stabilize
from .style import CSS, STYLE_TAG

FRAME_SECONDS = 0.1  # at most ten renders a second while an answer streams
TRACE = os.environ.get("OPENUI_GRADIO_TRACE")  # a file path: one JSON line per render, for measurements


def components_in(value: Any) -> int:
    """How many components an answer holds: every element of its tree, in every tab and list item."""
    count, stack, seen = 0, [value], 0
    while stack and seen < 200_000:
        seen += 1
        item = stack.pop()
        if isinstance(item, Element):
            count += 1
            stack.extend(item.props.values())
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
        elif isinstance(item, dict):
            stack.extend(item.values())
    return count


def _trace(event: dict[str, Any]) -> None:
    if TRACE:
        with open(TRACE, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")


RenderState = RenderSession

Stream = Callable[[str, RenderSession], Iterator[str]]


class Render:
    """Draws every turn of the session. Put it inside ``gr.Blocks``; feed it with ``respond``."""

    def __init__(
        self,
        library: Library | None = None,
        tools: Mapping[str, Tool] | None = None,
        *,
        on_action: Callable[[RenderSession, Turn, dict[str, Any]], None] | None = None,
        after_action: Callable[[RenderSession, int], Iterator[int]] | None = None,
        show_user: bool = True,
        show_source: bool = True,
        show_errors: bool = True,
        dev: bool = True,
        components: Mapping[str, Draw] | None = None,
        name: str = "oui",
    ) -> None:
        if library is None:
            from ..libraries import standard_library

            library = standard_library()
        self.library = library
        self.show_user, self.show_source, self.show_errors, self.dev = show_user, show_source, show_errors, dev
        self.after_action = after_action
        self.components = dict(components or {})
        self.name = name  # prefix of the HTML ids: oui-answer-t0, oui-t0-<statement>
        gr.HTML(STYLE_TAG, elem_classes=["oui-style"], container=False, padding=False)
        self.state = gr.State(RenderSession(library, tools, on_action))
        self.tick = gr.State(0)
        timer = gr.Timer(1.0)
        timer.tick(self._on_timer, [self.state, self.tick], [self.tick], show_progress="hidden", concurrency_limit=None)

        @gr.render(  # type: ignore[untyped-decorator]
            inputs=[self.state, self.tick], show_progress="hidden", trigger_mode="always_last", concurrency_limit=None
        )
        def _draw(session: RenderSession, tick: int) -> None:
            self.draw(session)

    @staticmethod
    def _on_timer(session: RenderSession, tick: int) -> Any:
        return tick + 1 if session.tick() else gr.skip()

    # ── drawing ──
    def draw(self, session: RenderSession) -> gr.Column:
        """Draw every turn into the current Gradio context and return the root column."""
        t0 = time.perf_counter()
        with session.lock:
            waited = time.perf_counter() - t0
            turns = list(session.turns)
            root = gr.Column(elem_classes=["oui-root"], key="oui-root")
            with root:
                for turn in turns:
                    with gr.Column(elem_classes=["oui-turn"], key=(turn.id, "turn")):
                        self.draw_turn(session, turn)
            stabilize(root, session.layouts)
        total = round((time.perf_counter() - t0) * 1000, 1)
        session.render_log.append((time.monotonic(), round(waited * 1000, 1), total))
        del session.render_log[:-2000]
        if TRACE and turns:
            last = turns[-1]
            _trace(
                {
                    "t": time.time(),
                    "render_ms": total,
                    "lock_ms": round(waited * 1000, 1),
                    "turn": last.id,
                    "status": last.status,
                    "chars": len(last.text),
                    "renders": last.renders,
                }
            )
        return root

    def draw_turn(self, session: RenderSession, turn: Turn) -> None:
        turn.renders += 1
        if self.show_user and turn.user:
            gr.Markdown(md_escape(turn.user), elem_classes=["oui-turn-user"], key=(turn.id, "user"))
        root = turn.runtime.tree() if turn.status != "error" or turn.runtime.result is not None else None
        ctx = Ctx(session, turn, self.state, self.tick, self.after_action, self.dev, self.components, self.name)
        with gr.Column(key=(turn.id, "answer"), elem_id=f"{self.name}-answer-{turn.id}", elem_classes=["oui-answer"]):
            if root is not None:
                ctx.node(root, "root", None)
            elif turn.status == "text":
                gr.Markdown(turn.text, key=(turn.id, "text"))
            elif turn.streaming:
                gr.Markdown("*Writing the interface…*", elem_classes=["oui-stream-note"], key=(turn.id, "wait"))
        if turn.error:
            gr.Markdown(
                f"⚠️ {md_escape(turn.error)}", elem_classes=["oui-callout", "oui-v-warning"], key=(turn.id, "error")
            )
        turn.steps_drawn = len(turn.steps)
        if turn.streaming:
            if turn.steps:  # the tool calls made so far, while the model is still writing
                gr.Markdown(
                    "\n".join(f"✓ {md_escape(line)}" for line in turn.steps[-8:]),
                    line_breaks=True,
                    elem_classes=["oui-stream-note", "oui-steps"],
                    key=(turn.id, "steps"),
                )
            return
        errors = turn.runtime.errors() if self.show_errors else []
        failed = [e for e in errors if e.get("source") == "query" and e.get("code") == "tool-error"]
        if failed:  # the page shows the sample values the model wrote, not live data: say so
            gr.Markdown(
                "⚠ Live data did not load, so this shows the sample values the answer was written with. "
                f"{md_escape(str(failed[0]['message']))}",
                elem_classes=["oui-callout", "oui-v-warning"],
                key=(turn.id, "no-data"),
            )
        meta = [turn.source] if turn.source else []
        if turn.first_ui_ms is not None:
            meta.append(f"first component {turn.first_ui_ms:,} ms")
        if turn.done_ms is not None:
            meta.append(f"done {turn.done_ms / 1000:.1f} s")
        meta.append(f"{components_in(root) if root is not None else ctx.count} components")
        if turn.receipts:
            paid = [p for _, p, cached in turn.receipts if not cached]
            from_cache = len(turn.receipts) - len(paid)
            if paid:
                meta.append(f"{len(paid)} paid tool call{'s' if len(paid) != 1 else ''}, ${sum(paid):.5f}")
            if from_cache:
                meta.append(f"{from_cache} tool call{'s' if from_cache != 1 else ''} from cache, free")
        if errors:
            meta.append(f"{len(errors)} error{'s' if len(errors) != 1 else ''}")
        gr.Markdown(" · ".join(meta), elem_classes=["oui-turn-meta"], key=(turn.id, "meta"))
        if self.show_source and turn.text:
            with gr.Accordion("OpenUI Lang", open=False, key=(turn.id, "source")):
                gr.Code(turn.text, language=None, interactive=False, show_label=False, key=(turn.id, "code"))
                if turn.steps:
                    gr.Markdown(
                        "**Tool calls**\n\n" + "\n".join(f"- {md_escape(line)}" for line in turn.steps[:50]),
                        key=(turn.id, "steps-done"),
                    )
                if errors:
                    gr.JSON(errors, label="Errors (language.md, section 8.3)", key=(turn.id, "errors"))

    # ── feeding answers ──
    def respond(
        self, stream: Stream, source: str | Callable[[RenderSession], str] = ""
    ) -> Callable[..., Iterator[int]]:
        """An event handler: ``(message, state, tick) -> ticks`` that streams one answer for a message."""

        def handler(message: str, session: RenderSession, tick: int) -> Iterator[int]:
            if not (message or "").strip():
                yield tick
                return
            turn = session.new_turn(user=message.strip())
            turn.source = source(session) if callable(source) else source
            tick += 1
            yield tick
            yield from self.feed(session, turn, stream(message.strip(), session), tick)

        return handler

    def feed(self, session: RenderSession, turn: Turn, pieces: Iterator[str], tick: int) -> Iterator[int]:
        """Stream text pieces into a turn; yields a new tick at most every FRAME_SECONDS."""
        text = ""
        last = 0.0
        try:
            for piece in pieces:
                text += piece
                session.update(turn, text, streaming=True)
                now = time.monotonic()
                if now - last >= FRAME_SECONDS:
                    tick += 1
                    last = now
                    yield tick
        except Exception as e:  # the model failed: keep what arrived, say why
            turn.error = f"The answer stopped early: {e}" if text.strip() else f"No answer: {e}"
        session.update(turn, text, streaming=False)
        if not text.strip():
            turn.status = "error"
            turn.error = turn.error or "The model sent an empty answer."
        yield tick + 1

    def show(
        self,
        session: RenderSession,
        program: str,
        user: str | None = None,
        source: str = "",
        library: Library | None = None,
    ) -> Turn:
        """Add a finished answer to a session (no streaming), for galleries and tests."""
        turn = session.new_turn(user=user, library=library)
        turn.source = source
        session.update(turn, program, streaming=False)
        return turn


def form_state_json(session: RenderSession, turn: Turn) -> str:
    return json.dumps(turn.runtime.store.snapshot(), default=str, indent=1)


__all__ = ["CSS", "Render", "RenderState"]
