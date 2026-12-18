# SPDX-License-Identifier: MIT
"""openui-gradio on Hugging Face Spaces: ask for anything, the answer streams in as native Gradio.

With ``THESYS_API_KEY`` set as a Space secret, answers come live from the OpenUI Gateway. The example
prompts also carry real recorded answers, replayed at the model's own pace and labelled as replays,
for when the day's live budget (``OPENUI_DAILY_LIMIT``) is used up. The Hindi speech example reads the
Hugging Face Hub live through a Python tool either way.
"""

from __future__ import annotations

import os
from pathlib import Path

import gradio as gr
from hub_models import TOOL_SPECS, TOOLS

import openui_gradio as og
from openui_gradio.client import Config, load_replays
from openui_gradio.gallery import GALLERY
from openui_gradio.gradio.session import RenderSession

HERE = Path(__file__).resolve().parent
EXAMPLES = [
    "Which open Hindi speech recognition model should I try? Let me filter them by minimum likes.",
    "Show a sales dashboard for Q3: revenue, orders, average order value, a monthly revenue chart "
    "and the top five products.",
    "Create a signup form with name, email, password and a newsletter checkbox, with validation.",
    "Compare iPhone 17, Pixel 11 and Galaxy S27 on price, battery, camera and weight.",
]
LIBS = {"standard": og.standard_library(), "chat": og.chat_library()}

HEADER = """
# OpenUI × Gradio
Ask for anything. The model answers in [OpenUI Lang](https://www.openui.com) and the answer streams in
as native Gradio components: forms you can type into before it finishes, charts, tables and buttons
that run the program's actions. [Source](https://github.com/zkasuran/openui-gradio) ·
`pip install openui-gradio`
"""

USAGE = """
### Ten lines in your own app

```python
import openui_gradio as og

og.Chat(examples=["Plan a three day trip to Kyoto"]).launch(css=og.CSS)
```

Set `THESYS_API_KEY` for the OpenUI Gateway, or `OPENAI_API_KEY`, `OPENAI_BASE_URL` and
`OPENUI_MODEL` for any OpenAI-compatible endpoint. Python functions become the program's tools:
`og.Chat(tools={"search_models": search_models}, tool_specs=[...])`.

### What is proven, on every commit

- 59 of 59 program cases and 12 of 12 interaction cases of the official `spec/fixtures/1.0`, and the
  12 interaction cases again through the real app in Chromium.
- Every streamed state of 764 programs (fixtures, the official examples, 177 recorded model answers
  and 5,000 generated programs) equal to `@openuidev/lang-core` 1.3.1.
- The same system prompt as the React renderer, byte for byte, for 24 option sets.
- All 86 components of `openuiLibrary` and `openuiChatLibrary` drawn in light and dark themes at
  390 and 1,360 pixels wide with no console error.
- Typing into a form while the answer streams keeps every character, the focus and the caret.
"""


with gr.Blocks(title="OpenUI × Gradio", fill_width=False) as demo:
    gr.Markdown(HEADER)
    config = Config.from_env()
    with gr.Tabs():
        with gr.Tab("Chat"):
            chat = og.ChatApp(
                tools=TOOLS,
                tool_specs=TOOL_SPECS,
                config=config,
                replays=load_replays(HERE / "replays.jsonl"),
                daily_limit=int(os.environ.get("OPENUI_DAILY_LIMIT", "40")),
            )
            chat.ui(EXAMPLES)
            if config.ready:
                gr.Markdown(
                    f"Live answers come from `{config.model}` on the OpenUI Gateway. Requests to free Gateway "
                    "models may be used for training. When the day's live answers are used up, the example "
                    "prompts replay recorded answers.",
                    elem_classes=["oui-turn-meta"],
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
