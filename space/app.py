# SPDX-License-Identifier: MIT
"""openui-gradio on Hugging Face Spaces: ask for anything, the answer streams in as native Gradio.

With ``THESYS_API_KEY`` set as a Space secret, answers come live from the OpenUI Gateway. With ``BACKUP_API_KEY``,
``BACKUP_BASE_URL`` and ``BACKUP_MODEL`` set too, a turn the Gateway cannot take (the day's share of its free quota,
``OPENUI_DAILY_LIMIT``, is used up, or it fails before the first token) streams live from that second
OpenAI-compatible endpoint instead, up to ``BACKUP_DAILY_LIMIT`` turns a UTC day. The example prompts also carry real
recorded answers, replayed at the model's own pace and labelled as replays, for when both are out. The Hindi
speech example reads the Hugging Face Hub live through a Python tool either way. With ``MONID_API_KEY``
set, the model can also pick any of Monid's live data endpoints (the Hacker News example uses one), within
a per-call cap and a daily budget (``MONID_MAX_PRICE_USD``, ``MONID_DAILY_BUDGET_USD``).
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

import gradio as gr
from hub_models import TOOL_SPECS, TOOLS

import openui_gradio as og
from openui_gradio.client import GATEWAY_URL, Config, OpenAIStream, history, is_quota_error, load_replays
from openui_gradio.gallery import GALLERY
from openui_gradio.gradio.session import RenderSession, Turn
from openui_gradio.monid import Monid

HERE = Path(__file__).resolve().parent
HACKER_NEWS = (
    "What is Hacker News talking about right now? Let me switch between the top, new and best feeds and "
    "filter by minimum points, starting from 0."
)
EXAMPLES = [
    "Which open Hindi speech recognition model should I try? Let me filter them by minimum likes.",
    "Show a sales dashboard for Q3: revenue, orders, average order value, a monthly revenue chart "
    "and the top five products.",
    "Create a signup form with name, email, password and a newsletter checkbox, with validation.",
    "Compare iPhone 17, Pixel 11 and Galaxy S27 on price, battery, camera and weight.",
]
LIBS = {"standard": og.standard_library(), "chat": og.chat_library()}
MONID = (
    Monid.from_env(
        max_price_usd=float(os.environ.get("MONID_MAX_PRICE_USD", "0.005")),
        budget_usd=float(os.environ.get("MONID_DAILY_BUDGET_USD", "0.05")),
    )
    if os.environ.get("MONID_API_KEY")
    else None
)
if MONID is not None:
    TOOLS = {**TOOLS, **MONID.tools()}
    TOOL_SPECS = [*TOOL_SPECS, *MONID.specs()]
    EXAMPLES.insert(0, HACKER_NEWS)


class LiveChat(og.ChatApp):
    """The chat with a second live endpoint. A turn goes to the first endpoint while it has a live turn for the day;
    when it has none, or it fails before the first token, the same turn streams from the backup. Recorded answers
    replay only when neither can answer."""

    def __init__(self, *args, backup: Config | None = None, backup_limit: int | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.backup = backup if backup is not None and backup.ready else None
        self.backup_limit = backup_limit
        self._backup_used: tuple[str, int] = ("", 0)

    def _take_backup_turn(self) -> bool:
        if self.backup is None:
            return False
        today = time.strftime("%Y-%m-%d", time.gmtime())
        with self._lock:
            day, used = self._backup_used if self._backup_used[0] == today else (today, 0)
            if self.backup_limit is not None and used >= self.backup_limit:
                return False
            self._backup_used = (day, used + 1)
            return True

    def answer(self, session: RenderSession, turn: Turn) -> Iterator[str]:
        if self.backup is None:
            yield from super().answer(session, turn)
            return
        messages = history(session.turns, self.system)
        tools = turn.runtime.tools if turn.runtime.tools is not None else self.tools
        why = ""
        first_ready = self.config.ready and self._take_live_turn()
        for tier in ([self.config] if first_ready else []) + [None]:
            if tier is None and not self._take_backup_turn():  # the backup's turn is taken only when reached
                break
            config = tier if tier is not None else self.backup
            live = OpenAIStream(config).stream(messages, tools, self.tool_specs)
            try:
                first = next(live, None)
            except Exception as e:  # nothing arrived: try the next endpoint
                quota = is_quota_error(e)
                if quota and config is self.config:  # no more first-endpoint attempts today
                    self._out_of_quota = time.strftime("%Y-%m-%d", time.gmtime())
                why = "today's live answers are used up" if quota else f"the live model failed: {e}"
                continue
            turn.source = config.model
            if first is not None:
                yield first
                yield from live
            return
        replay = self.replays.get((turn.user or "").strip().lower())
        if replay is None:
            raise RuntimeError(
                "today's live answers here are used up; they come back at 00:00 UTC. "
                "The example prompts replay recorded answers."
            )
        turn.source = (f"replay of a recorded {replay.model} answer" + (f", because {why}" if why else ""))[:200]
        yield from replay.stream()


def backup_config() -> Config | None:
    key = os.environ.get("BACKUP_API_KEY")
    if not key or not os.environ.get("BACKUP_BASE_URL") or not os.environ.get("BACKUP_MODEL"):
        return None
    return Config(os.environ["BACKUP_BASE_URL"], key, os.environ["BACKUP_MODEL"])


HEADER = """
# OpenUI × Gradio
Ask for anything. The model answers in [OpenUI Lang](https://www.openui.com) and the answer streams in
as native Gradio components: forms you can type into before it finishes, charts, tables and buttons
that run the program's actions. Live data comes from Python tools: the Hugging Face Hub and
[Monid](https://monid.ai)'s catalog of data endpoints. [Source](https://github.com/zkasuran/openui-gradio) ·
`pip install openui-gradio`
"""

USAGE = """
### Ten lines in your own app

```python
import openui_gradio as og

og.Chat(examples=["Plan a three day trip to Kyoto"]).launch(css=og.CSS)
```

Set `THESYS_API_KEY` for the OpenUI Gateway. For any OpenAI-compatible endpoint set `OPENAI_API_KEY`,
`OPENAI_BASE_URL` and `OPENUI_MODEL`. Python functions become the program's tools:
`og.Chat(tools={"search_models": search_models}, tool_specs=[...])`.

### Live data from Monid

```python
from openui_gradio.monid import Monid

monid = Monid.from_env()  # MONID_API_KEY; at most $0.01 a call and $0.25 a UTC day
og.Chat(tools=monid.tools(), tool_specs=monid.specs()).launch(css=og.CSS)
```

The model searches Monid's catalog and reads an endpoint's input and price while it writes (both
free), then writes `Query("monid_run", ...)`. Filters rerun the live call without another model call.
Endpoints that send, post or buy are refused. Every answer lists its paid calls and their cost.

### What is proven, on every commit

- 59 of 59 program cases and 12 of 12 interaction cases of the official `spec/fixtures/1.0`. The
  12 interaction cases pass again through the real app in Chromium.
- Every streamed state of 5,367 programs (the fixtures, 67 official examples, 180 recorded model
  answers and 5,000 generated programs) equal to `@openuidev/lang-core` 1.3.1: 233,487 states.
- The same system prompt as the React renderer, byte for byte, for 24 option sets.
- All 86 components of `openuiLibrary` and `openuiChatLibrary` drawn in light and dark themes at
  390 and 1,360 pixels wide with no console error.
- Typing into a form while the answer streams keeps every character, the focus and the caret.
- Monid's paid calls run behind tested guards: endpoints that send, post or buy are refused, prices
  are bounded before the call and a per-call cap, a daily budget and a 10-minute cache hold.
"""


with gr.Blocks(title="OpenUI × Gradio", fill_width=False) as demo:
    gr.Markdown(HEADER)
    config = Config.from_env()
    with gr.Tabs():
        with gr.Tab("Chat"):
            chat = LiveChat(
                tools=TOOLS,
                tool_specs=TOOL_SPECS,
                config=config,
                replays=load_replays(HERE / "replays.jsonl"),
                daily_limit=int(os.environ.get("OPENUI_DAILY_LIMIT", "40")),
                backup=backup_config(),
                backup_limit=int(os.environ.get("BACKUP_DAILY_LIMIT", "300")),
            )
            chat.ui(EXAMPLES)
            if config.ready or chat.backup is not None:
                monid_note = (
                    f" Live web data comes from Monid at a fraction of a cent a call, capped at "
                    f"${MONID.budget_usd:.2f} a day for this Space; each answer lists its paid calls and their cost."
                    if MONID is not None
                    else ""
                )

                def where(c: Config) -> str:
                    if c.base_url.rstrip("/") == GATEWAY_URL.rstrip("/"):
                        return "on the OpenUI Gateway"
                    host = urlparse(c.base_url).hostname or ""
                    return "on GMI Cloud" if host.endswith("gmi-serving.com") else f"through {host}"

                lead = config if config.ready else chat.backup
                gateway = lead.base_url.rstrip("/") == GATEWAY_URL.rstrip("/")
                training = " Requests to free Gateway models may be used for training." if gateway else ""
                backup_note = (
                    f" When the Gateway's free share for the day is used up, answers stream live from "
                    f"`{chat.backup.model}` {where(chat.backup)}."
                    if config.ready and chat.backup is not None
                    else ""
                )
                gr.Markdown(
                    f"Live answers come from `{lead.model}` {where(lead)}.{training}{backup_note} When the day's "
                    f"live answers are used up, the example prompts replay recorded answers.{monid_note}",
                    elem_classes=["oui-notice"],
                )
        with gr.Tab("All 86 components"):
            gallery = og.Render(show_source=True, name="gallery")

            def fill(session: RenderSession, tick: int) -> int:
                if not session.turns:
                    for example in GALLERY:
                        gallery.show(
                            session, example.program.strip(), user=example.title, library=LIBS[example.library]
                        )
                return tick + 1

            demo.load(fill, [gallery.state, gallery.tick], [gallery.tick])
        with gr.Tab("Use it"):
            gr.Markdown(USAGE)

demo.queue(default_concurrency_limit=32)

if __name__ == "__main__":
    demo.launch(css=og.CSS)
