# SPDX-License-Identifier: MIT
"""A form that streams in over about seven seconds, so a browser can type into it mid-stream.

``/oui-results`` reports the server's side: the turn status, the form state and the render timings.

    python -m tests.browser.stream_app 7884
"""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import gradio as gr
import uvicorn
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import openui_gradio as og  # noqa: E402
from openui_gradio.gradio.session import RenderSession  # noqa: E402
from tests.conformance.harness import jsonify  # noqa: E402

LINES = "\n".join(
    f'line{n} = TextContent("Paragraph {n} of the answer, still streaming in while you type.")' for n in range(40)
)
# The charts are defined last but placed above the 40 lines, so they appear above components already on
# screen. That is the pattern that made Gradio 6.34 hand a chart's value to a neighbouring Markdown.
LINE_NAMES = ", ".join(f"line{n}" for n in range(40))
PROGRAM = (
    'root = Stack([CardHeader("Sign up", "Type in the field while the rest streams"), signup, plotly, native, '
    + LINE_NAMES
    + "])\n"
    'signup = Form("signup", Buttons([Button("Send", Action([@ToAssistant("Send")]))]), [nameField])\n'
    'nameField = FormControl("Name", nameInput)\n'
    'nameInput = Input("name", "Your name")\n' + LINES + "\n"
    'plotly = HorizontalBarChart(["a", "b", "c"], [Series("n", [3, 1, 2])])\n'
    'native = BarChart(["x", "y", "z"], [Series("m", [5, 2, 4])])\n'
)
CHUNK, PAUSE = 24, 0.05  # about 150 chunks, one every 50 ms
SESSIONS: list[RenderSession] = []


def stream(message: str, session: RenderSession) -> Iterator[str]:
    SESSIONS.append(session)
    for i in range(0, len(PROGRAM), CHUNK):
        time.sleep(PAUSE)
        yield PROGRAM[i : i + CHUNK]


with gr.Blocks(title="openui-gradio streaming") as demo:
    view = og.Render(show_source=False)
    start = gr.Button("Start", elem_id="start")
    start.click(
        view.respond(stream), [gr.State("Sign me up"), view.state, view.tick], [view.tick], show_progress="hidden"
    )

app = FastAPI()


@app.get("/oui-results")
def results() -> dict[str, Any]:
    if not SESSIONS:
        return {"ready": False}
    session = SESSIONS[-1]
    with session.lock:
        turn = session.turns[-1]
        return {
            "ready": True,
            "status": turn.status,
            "first_ui_ms": turn.first_ui_ms,
            "done_ms": turn.done_ms,
            "state": jsonify(turn.runtime.store.snapshot()),
            "renders": [list(r) for r in session.render_log],
            "updates": len(session.update_log),
        }


app = gr.mount_gradio_app(app, demo, path="/", css=og.CSS)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 7884, log_level="warning")
