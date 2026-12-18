# SPDX-License-Identifier: MIT
"""Per-browser-session state for the Gradio renderer: the turns of a conversation and their runtimes.

Gradio keeps one ``RenderSession`` per browser session in a ``gr.State``. Every handler, the stream and
the render take ``session.lock`` before they read or write, because Gradio runs them on worker threads.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ..lang.jsvalues import UNDEFINED
from ..lang.library import Library
from ..lang.queries import Tool
from ..lang.runtime import Binding, Runtime
from ..lang.values import ReactiveAssign

# Ceilings on what a model or a tool can make the server do (SECURITY.md).
MAX_RESPONSE_CHARS = 400_000
MAX_NESTING = 96
MAX_TURNS = 40


def nesting_depth(text: str) -> int:
    """Bracket depth outside strings, the same scan as implicit closing (cheap, linear)."""
    depth = deepest = 0
    in_str: str | None = None
    esc = False
    for c in text:
        if esc:
            esc = False
        elif c == "\\" and in_str:
            esc = True
        elif in_str:
            if c == in_str:
                in_str = None
        elif c in "\"'":
            in_str = c
        elif c in "([{":
            depth += 1
            deepest = max(deepest, depth)
        elif c in ")]}" and depth:
            depth -= 1
    return deepest


@dataclass
class Turn:
    """One exchange: what the user said or clicked, and the interface the model answered with."""

    id: str
    runtime: Runtime
    user: str | None = None
    user_context: Any = None  # the action context and form state that came with a click
    text: str = ""
    status: str = "streaming"  # streaming | done | error | text
    error: str | None = None
    source: str = ""  # the model id, or "replay: <model>"
    started: float = field(default_factory=time.monotonic)
    first_ui_ms: int | None = None
    done_ms: int | None = None
    renders: int = 0
    field_errors: dict[tuple[str | None, str], str] = field(default_factory=dict)
    # How often each $variable was written, and by which component: a component is re-created (new
    # key) when someone else wrote the variable it shows, so Gradio does not keep a stale value.
    writes: Counter[str] = field(default_factory=Counter)
    writes_by: Counter[tuple[str, str]] = field(default_factory=Counter)
    dismiss_at: dict[str, float] = field(default_factory=dict)  # Callout $visible deadlines
    ui: dict[str, Any] = field(default_factory=dict)  # what the user opened: selected tabs, open accordions
    sent: dict[tuple[str, int], int] = field(default_factory=dict)  # text field slot -> the frame it was last drawn in
    shown: dict[tuple[str, int], Any] = field(default_factory=dict)  # text field slot -> the value its box shows
    # Paid tool calls made for this turn: (tool, price in USD, answered from a cache). A tool reports a
    # price by returning a mapping with ``price_usd`` (openui_gradio.monid does).
    receipts: list[tuple[str, float, bool]] = field(default_factory=list)
    # Every tool call for this turn, one line each: the model's lookups while it writes, then the
    # program's queries. Drawn while the answer streams, so a long lookup shows what it is doing.
    steps: list[str] = field(default_factory=list)
    steps_drawn: int = 0

    @property
    def streaming(self) -> bool:
        return self.status == "streaming"

    def generation(self, variable: str, writer: str) -> int:
        return self.writes[variable] - self.writes_by[(variable, writer)]

    def note_writes(self, before: Mapping[str, Any], writer: str | None = None) -> None:
        """Count the $variables that changed since ``before`` (a store snapshot)."""
        after = self.runtime.store.snapshot()
        for name in set(before) | set(after):
            if name.startswith("$") and before.get(name, UNDEFINED) is not after.get(name, UNDEFINED):
                self.writes[name] += 1
                if writer is not None:
                    self.writes_by[(name, writer)] += 1


def step_line(name: str, args: Any) -> str:
    """A tool call as one line: its name and the words it was called with, ``monid_run(litescrape, /x)``."""
    words = [v.strip()[:60] for v in (args.values() if isinstance(args, Mapping) else []) if isinstance(v, str)]
    return f"{name}({', '.join([w for w in words if w][:3])})"


class RenderSession:
    """The conversation of one browser session. Copied fresh for each session by ``gr.State``."""

    def __init__(
        self,
        library: Library,
        tools: Mapping[str, Tool] | None = None,
        on_action: Callable[[RenderSession, Turn, dict[str, Any]], None] | None = None,
    ) -> None:
        self.library = library
        self.tools = dict(tools or {})
        self.on_action = on_action
        self.turns: list[Turn] = []
        self.lock = threading.RLock()
        self.pending_messages: list[tuple[str, Any]] = []  # @ToAssistant events waiting for the model
        self.opened_urls: list[str] = []
        self.render_log: list[tuple[float, float, float]] = []  # (when, ms waiting for the lock, ms total)
        self.update_log: list[tuple[float, float]] = []  # (when, ms per update)
        self.layouts: dict[Any, list[Any]] = {}  # container key -> stable child slots (slots.stabilize)
        self._next = 0

    def __deepcopy__(self, memo: dict[int, Any]) -> RenderSession:
        # gr.State deep-copies its default once per browser session: start each one empty.
        return RenderSession(self.library, self.tools, self.on_action)

    def new_turn(self, user: str | None = None, user_context: Any = None, library: Library | None = None) -> Turn:
        with self.lock:
            turn_id = f"t{self._next}"
            self._next += 1
            holder: dict[str, Turn] = {}

            def deliver(event: dict[str, Any]) -> None:
                self._deliver(holder["turn"], event)

            def metered(name: str, tool: Tool) -> Tool:
                def call(args: Any) -> Any:
                    turn = holder["turn"]
                    try:
                        out = tool(args)
                    except Exception:
                        turn.steps.append(f"{step_line(name, args)}: failed")
                        raise
                    price = out.get("price_usd") if isinstance(out, Mapping) else None
                    line = step_line(name, args)
                    if isinstance(price, (int, float)) and not isinstance(price, bool):
                        cached = bool(out.get("cached"))
                        turn.receipts.append((name, float(price), cached))
                        line += " · from cache" if cached else f" · ${price:.5f}"
                    turn.steps.append(line)
                    return out

                return call

            tools = {name: metered(name, tool) for name, tool in self.tools.items()}
            runtime = Runtime(library or self.library, tools=tools, on_action=deliver)
            turn = Turn(turn_id, runtime, user=user, user_context=user_context)
            holder["turn"] = turn
            self.turns.append(turn)
            dropped = {t.id for t in self.turns[:-MAX_TURNS]}
            del self.turns[:-MAX_TURNS]
            if dropped:
                self.layouts = {
                    k: v for k, v in self.layouts.items() if not (isinstance(k, tuple) and k and k[0] in dropped)
                }
            return turn

    def turn(self, turn_id: str) -> Turn | None:
        return next((t for t in self.turns if t.id == turn_id), None)

    def _deliver(self, turn: Turn, event: dict[str, Any]) -> None:
        if event.get("type") == "continue_conversation":
            context = [f"User clicked: {event.get('humanFriendlyMessage', '')}", event.get("formState") or {}]
            params = event.get("params") or {}
            if "context" in params:
                context.append(params["context"])
            self.pending_messages.append((str(event.get("humanFriendlyMessage") or ""), context))
        elif event.get("type") == "open_url":
            url = (event.get("params") or {}).get("url")
            if isinstance(url, str):
                self.opened_urls.append(url)
        if self.on_action is not None:
            self.on_action(self, turn, event)

    # ── feeding a response ──
    def update(self, turn: Turn, text: str, streaming: bool) -> None:
        """Feed the answer so far into the turn's runtime, within the ceilings."""
        with self.lock:
            if len(text) > MAX_RESPONSE_CHARS:
                text = text[:MAX_RESPONSE_CHARS]
                turn.error = f"The answer was cut at {MAX_RESPONSE_CHARS:,} characters."
            turn.text = text
            if nesting_depth(text) > MAX_NESTING:
                turn.status = "error"
                turn.error = f"The answer nests deeper than {MAX_NESTING} levels and was not rendered."
                return
            t0 = time.perf_counter()
            try:
                turn.runtime.update(text, streaming)
                self.update_log.append((time.monotonic(), round((time.perf_counter() - t0) * 1000, 2)))
                del self.update_log[:-5000]
            except RecursionError:
                turn.status = "error"
                turn.error = "The answer is nested too deeply to render."
                return
            if turn.first_ui_ms is None and turn.runtime.result is not None and turn.runtime.result.root is not None:
                turn.first_ui_ms = round((time.monotonic() - turn.started) * 1000)
            if not streaming:
                turn.status = "done" if turn.status != "error" else "error"
                turn.done_ms = round((time.monotonic() - turn.started) * 1000)

    # ── writes from components ──
    def write_value(
        self, turn: Turn, form: str | None, name: str, component_type: str | None, bound: Any, value: Any, writer: str
    ) -> None:
        """A user changed an input: write its $variable or its form field."""
        with self.lock:
            before = dict(turn.runtime.store.snapshot())
            binding = turn.runtime.binding(form, name, bound)
            assign = bound if isinstance(bound, ReactiveAssign) else None
            turn.runtime.write_binding(form, component_type, binding, value, assign)
            turn.field_errors.pop((form, name), None)
            turn.note_writes(before, writer)

    def binding(self, turn: Turn, form: str | None, name: str, bound: Any) -> Binding:
        return turn.runtime.binding(form, name, bound)

    def trigger(self, turn: Turn, label: str, form: str | None, action: Any) -> None:
        with self.lock:
            before = dict(turn.runtime.store.snapshot())
            turn.runtime.trigger_action(label, form, action)
            turn.note_writes(before)

    def set_variable(self, turn: Turn, variable: str, value: Any, writer: str | None = None) -> None:
        with self.lock:
            before = dict(turn.runtime.store.snapshot())
            turn.runtime.store.set(variable, value)
            turn.runtime.sync()
            turn.note_writes(before, writer)

    def take_messages(self) -> list[tuple[str, Any]]:
        with self.lock:
            out, self.pending_messages = self.pending_messages, []
            return out

    def tick(self) -> bool:
        """Timers: query refresh intervals, Callout auto-dismiss and tool calls made while an answer
        streams. True when anything changed."""
        changed = False
        now = time.monotonic()
        with self.lock:
            for turn in self.turns:
                if turn.streaming:
                    # a tool call finished while the model writes: draw it without waiting for text
                    changed = changed or len(turn.steps) != turn.steps_drawn
                    continue
                if turn.runtime.queries.refresh_due():
                    changed = True
                for variable, deadline in list(turn.dismiss_at.items()):
                    if now >= deadline:
                        del turn.dismiss_at[variable]
                        self.set_variable(turn, variable, False)
                        changed = True
        return changed
