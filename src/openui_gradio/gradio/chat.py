# SPDX-License-Identifier: MIT
"""``Chat``: a complete Gradio app where every answer is a live OpenUI interface.

    import openui_gradio as og

    og.Chat(tools={"search_models": search_models}, tool_specs=[...]).launch(css=og.CSS)

Each turn streams from the model (the OpenUI Gateway by default, or any OpenAI-compatible endpoint)
and draws as native Gradio components. Buttons that send a message to the assistant start the next
turn with their context and the form state, as the spec's reference client does. Without a model key
the app replays recorded answers for its example prompts and says so on every replayed turn.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

import gradio as gr

from ..client import Config, OpenAIStream, Replay, history, is_quota_error
from ..lang.library import Library
from ..lang.queries import Tool
from .draw import Draw
from .render import Render
from .session import RenderSession, Turn
from .style import CSS


class ChatApp:
    def __init__(
        self,
        library: Library | None = None,
        tools: Mapping[str, Tool] | None = None,
        tool_specs: Sequence[Mapping[str, Any]] | None = None,
        config: Config | None = None,
        replays: Mapping[str, Replay] | None = None,
        system_prompt: str | None = None,
        components: Mapping[str, Draw] | None = None,
        *,
        daily_limit: int | None = None,
    ) -> None:
        if library is None:
            from ..libraries import standard_library

            library = standard_library()
        self.library = library
        self.tools = dict(tools or {})
        self.tool_specs = list(tool_specs or [])
        self.config = config or Config.from_env()
        self.replays = {k.strip().lower(): v for k, v in (replays or {}).items()}
        self.system = system_prompt or library.system_prompt(**({"tools": self.tool_specs} if self.tool_specs else {}))
        self.components = dict(components or {})
        self.render: Render | None = None
        self.daily_limit = daily_limit  # live model turns per UTC day for the whole app, to protect a quota
        self._used: tuple[str, int] = ("", 0)
        self._out_of_quota = ""  # the UTC day the model endpoint said its quota was used up
        self._lock = threading.Lock()

    def _take_live_turn(self) -> bool:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if self._out_of_quota == today:
            return False
        if self.daily_limit is None:
            return True
        with self._lock:
            day, used = self._used if self._used[0] == today else (today, 0)
            if used >= self.daily_limit:
                return False
            self._used = (day, used + 1)
            return True

    def source(self, message: str) -> tuple[str, Iterator[str] | None]:
        """Where this answer comes from: the live model, or a recorded answer replayed at its own pace."""
        replay = self.replays.get(message.strip().lower())
        if self.config.ready and self._take_live_turn():
            return self.config.model, None
        if replay is not None:
            return f"replay of a recorded {replay.model} answer", replay.stream()
        return "", None

    def answer(self, session: RenderSession, turn: Turn) -> Iterator[str]:
        label, replay = self.source(turn.user or "")
        turn.source = label
        if replay is not None:
            yield from replay
            return
        if not self.config.ready:
            raise RuntimeError(
                "no model is configured here (set THESYS_API_KEY). The example prompts replay recorded answers."
            )
        if not label:
            raise RuntimeError(
                "today's live answers here are used up; they come back at 00:00 UTC. "
                "The example prompts replay recorded answers."
            )
        messages = history(session.turns, self.system)
        # the turn's own tools, so calls the model makes while writing are on the turn's receipt too
        tools = turn.runtime.tools if turn.runtime.tools is not None else self.tools
        live = OpenAIStream(self.config).stream(messages, tools, self.tool_specs)
        try:
            first = next(live, None)
        except Exception as e:  # nothing arrived (a quota, a timeout): an example prompt replays instead
            quota = is_quota_error(e)
            if quota:  # no more live attempts today: every later turn goes straight to its recording
                self._out_of_quota = time.strftime("%Y-%m-%d", time.gmtime())
            fallback = self.replays.get((turn.user or "").strip().lower())
            if fallback is None:
                if quota:
                    raise RuntimeError(
                        "today's live answers here are used up; they come back at 00:00 UTC. "
                        "The example prompts replay recorded answers."
                    ) from None
                raise
            why = "today's live answers are used up" if quota else f"the live model failed: {e}"
            turn.source = f"replay of a recorded {fallback.model} answer, because {why}"[:200]
            yield from fallback.stream()
            return
        if first is not None:
            yield first
            yield from live

    def respond(self, message: str, session: RenderSession, tick: int) -> Iterator[int]:
        message = (message or "").strip()
        if not message:
            yield tick
            return
        assert self.render is not None
        turn = session.new_turn(user=message)
        tick += 1
        yield tick
        yield from self.render.feed(session, turn, self.answer(session, turn), tick)

    def continue_after_action(self, session: RenderSession, tick: int) -> Iterator[int]:
        """Runs after every click: a @ToAssistant message becomes the next turn."""
        assert self.render is not None
        for message, context in session.take_messages():
            turn = session.new_turn(user=message, user_context=context)
            tick += 1
            yield tick
            for tick in self.render.feed(session, turn, self.answer(session, turn), tick):  # noqa: B020
                yield tick
        yield tick

    def ui(
        self, examples: Sequence[str] = (), placeholder: str = "Ask for anything. The answer is an interface."
    ) -> Render:
        """Build the chat into the current ``gr.Blocks`` (a tab, a column): the answers, a box and examples."""
        self.render = Render(
            self.library, self.tools, after_action=self.continue_after_action, components=self.components
        )
        state, tick = self.render.state, self.render.tick
        with gr.Row(equal_height=True):
            box = gr.Textbox(
                placeholder=placeholder, show_label=False, scale=8, submit_btn=True, autofocus=True, elem_id="oui-ask"
            )
        if examples:
            with gr.Row(elem_classes=["oui-followups"]):
                for n, example in enumerate(examples):
                    btn = gr.Button(example, size="sm", variant="secondary", elem_id=f"oui-example-{n}")
                    btn.click(
                        self.respond,
                        [gr.State(example), state, tick],
                        [tick],
                        show_progress="hidden",
                        concurrency_limit=None,
                    )
        message = gr.State("")
        box.submit(lambda m: ("", m), [box], [box, message], queue=False).then(
            self.respond, [message, state, tick], [tick], show_progress="hidden", concurrency_limit=None
        )
        return self.render

    def blocks(self, title: str = "OpenUI × Gradio", description: str = "", examples: Sequence[str] = ()) -> gr.Blocks:
        demo = gr.Blocks(title=title, fill_width=False)
        with demo:
            if title or description:
                gr.Markdown(f"# {title}\n{description}".strip())
            self.ui(examples)
        return demo


def Chat(
    library: Library | None = None,
    tools: Mapping[str, Tool] | None = None,
    tool_specs: Sequence[Mapping[str, Any]] | None = None,
    *,
    config: Config | None = None,
    replays: Mapping[str, Replay] | None = None,
    title: str = "OpenUI × Gradio",
    description: str = "",
    examples: Sequence[str] = (),
    system_prompt: str | None = None,
    components: Mapping[str, Draw] | None = None,
    daily_limit: int | None = None,
) -> gr.Blocks:
    """A ready Gradio app. Launch it with ``.launch(css=openui_gradio.CSS)``."""
    app = ChatApp(library, tools, tool_specs, config, replays, system_prompt, components, daily_limit=daily_limit)
    return app.blocks(title, description, examples)


__all__ = ["CSS", "Chat", "ChatApp"]
