# SPDX-License-Identifier: MIT
"""Every gallery program as a finished answer, for the browser checks and the screenshots.

python -m tests.browser.gallery_app 7883
"""

from __future__ import annotations

import sys
from pathlib import Path

import gradio as gr

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import openui_gradio as og  # noqa: E402
from openui_gradio.gallery import GALLERY  # noqa: E402
from openui_gradio.gradio.session import RenderSession  # noqa: E402

LIBS = {"standard": og.standard_library(), "chat": og.chat_library()}

with gr.Blocks(title="openui-gradio gallery") as demo:
    view = og.Render(show_source=False)

    def fill(session: RenderSession, tick: int) -> int:
        if not session.turns:
            for n, example in enumerate(GALLERY):
                view.show(session, example.program.strip(), user=f"{n}. {example.title}", library=LIBS[example.library])
        return tick + 1

    demo.load(fill, [view.state, view.tick], [view.tick])

if __name__ == "__main__":
    demo.launch(server_name="127.0.0.1", server_port=int(sys.argv[1]) if len(sys.argv) > 1 else 7883, css=og.CSS)
