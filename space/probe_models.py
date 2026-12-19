# SPDX-License-Identifier: MIT
"""Which model should answer on the Space when the OpenUI Gateway's free share is used up? Streams the Space's own
system prompt and tools to OpenAI-compatible models and measures each answer.

    OPENAI_API_KEY=... OPENAI_BASE_URL=https://api.gmi-serving.com/v1 python space/probe_models.py model1 model2 ...

For each answer: time to the first token and to the end, the parser's errors (the standard library, the same
check the renderer runs), the tool calls the model made and the tokens it reported, priced from the endpoint's
own /models list.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "examples"))
from hub_models import TOOL_SPECS, TOOLS  # noqa: E402

import openui_gradio as og  # noqa: E402
from openui_gradio.client import Config, OpenAIStream, history  # noqa: E402
from openui_gradio.gradio.session import RenderSession  # noqa: E402

PROMPTS = [
    "A packing checklist for a weekend in Goa with a budget slider",
    "Which open Hindi speech recognition model should I try? Let me filter them by minimum likes.",
    "Create a signup form with name, email, password and a newsletter checkbox, with validation.",
    "Compare iPhone 17, Pixel 11 and Galaxy S27 on price, battery, camera and weight.",
]


def prices(base: str, key: str) -> dict[str, tuple[float, float]]:
    headers = {"Authorization": f"Bearer {key}", "User-Agent": "openui-gradio/0.1"}
    data = httpx.get(base.rstrip("/") + "/models", headers=headers, timeout=30).raise_for_status().json()["data"]
    return {
        m["id"]: (float(m["pricing"]["prompt"]), float(m["pricing"]["completion"])) for m in data if m.get("pricing")
    }


def main() -> None:
    base, key = os.environ["OPENAI_BASE_URL"], os.environ["OPENAI_API_KEY"]
    cost = prices(base, key)
    app = og.ChatApp(tools=TOOLS, tool_specs=TOOL_SPECS, config=Config(base, key, "x"))
    print(f"system prompt: {len(app.system):,} characters, {len(TOOL_SPECS)} tools")
    for model in sys.argv[1:]:
        cfg = Config(base, key, model)
        print(f"== {model}  (${cost.get(model, (0, 0))[0] * 1e6:.2f} / ${cost.get(model, (0, 0))[1] * 1e6:.2f} per M)")
        for prompt in PROMPTS:
            session = RenderSession(app.library, tools=app.tools)
            turn = session.new_turn(prompt)
            messages = history(session.turns, app.system)
            stream = OpenAIStream(cfg)
            t0 = time.time()
            first = None
            text = ""
            try:
                for chunk in stream.stream(messages, app.tools, app.tool_specs):
                    if first is None:
                        first = time.time() - t0
                    text += chunk
            except Exception as e:
                print(f"   ERROR {str(e)[:140]}")
                continue
            total = time.time() - t0
            turn.runtime.update(text, False)
            errs = [e for e in turn.runtime.errors() if e.get("severity") != "warning"]
            usage = getattr(stream, "usage", None) or {}
            tin, tout = usage.get("prompt_tokens"), usage.get("completion_tokens")
            price = ""
            if tin is not None and tout is not None and model in cost:
                price = f" ${tin * cost[model][0] + tout * cost[model][1]:.4f}"
            root = turn.runtime.result.root if turn.runtime.result is not None else None
            print(
                f"   first {first or 0:5.2f}s total {total:5.1f}s chars {len(text):5} errors {len(errs)} "
                f"root {'yes' if root is not None else 'NO'} tokens {tin}/{tout}{price}  | {prompt[:44]}"
            )
            for e in errs[:2]:
                print("      ", e.get("code"), e.get("component"), str(e.get("message"))[:90])


if __name__ == "__main__":
    main()
