# SPDX-License-Identifier: MIT
"""The suite's interaction cases, drawn by the real Gradio renderer for a browser to click through.

``/?case=actions/001-several-actions`` draws one case. ``/oui-results?case=...`` reports what the
page did: the events the program delivered, the tool calls it made and its state.

    python -m tests.browser.interactions_app 7880
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import gradio as gr
import uvicorn
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import openui_gradio as og  # noqa: E402
from openui_gradio.gradio.session import RenderSession, Turn  # noqa: E402
from tests.browser.fixture_components import FIXTURE_COMPONENTS  # noqa: E402
from tests.conformance.harness import jsonify, load_library, read_case  # noqa: E402

library = load_library()
RECORDS: dict[str, dict[str, Any]] = {}


def deliver(session: RenderSession, turn: Turn, event: dict[str, Any]) -> None:
    record = getattr(session, "record", None)
    if record is not None:
        record["events"].append(jsonify(event))


with gr.Blocks(title="openui-gradio interactions") as demo:
    view = og.Render(library, components=FIXTURE_COMPONENTS, on_action=deliver, show_source=False, show_user=False)

    def load(session: RenderSession, tick: int, request: gr.Request) -> int:
        case = request.query_params.get("case", "")
        files = read_case(case)
        spec = json.loads(files["interactions.json"])
        record: dict[str, Any] = {"events": [], "toolCalls": [], "session": session}
        tools = {}
        for step in spec["interactions"]:
            if "tool" not in step:
                break

            def tool(args: dict[str, Any], _name: str = step["tool"], _result: Any = step["result"]) -> Any:
                record["toolCalls"].append({"tool": _name, "args": jsonify(args)})
                return copy.deepcopy(_result)

            tools[step["tool"]] = tool
        session.record = record  # type: ignore[attr-defined]
        session.tools = tools
        view.show(session, files["input.oui"])
        RECORDS[case] = record
        return tick + 1

    demo.load(load, [view.state, view.tick], [view.tick])

app = FastAPI()


@app.get("/oui-results")
def results(case: str) -> dict[str, Any]:
    record = RECORDS.get(case)
    if record is None:
        return {"ready": False}
    session: RenderSession = record["session"]
    with session.lock:
        state = jsonify(session.turns[-1].runtime.store.snapshot()) if session.turns else {}
        return {"ready": True, "events": list(record["events"]), "toolCalls": list(record["toolCalls"]), "state": state}


app = gr.mount_gradio_app(app, demo, path="/", css=og.CSS)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 7880, log_level="warning")
