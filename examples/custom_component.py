# SPDX-License-Identifier: MIT
"""Add your own component: the model learns it from the system prompt, the app draws it.

THESYS_API_KEY=... python examples/custom_component.py
"""

from __future__ import annotations

import gradio as gr

import openui_gradio as og
from openui_gradio.gradio.draw import Ctx, md_escape
from openui_gradio.lang.values import Element

library = og.standard_library().extend(
    "Rating",
    {"label": {"type": "string"}, "stars": {"type": "number", "description": "0 to 5"}},
    "A score out of five stars",
    required=["label", "stars"],
)


def rating(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    stars = max(0, min(5, int(el.props.get("stars") or 0)))
    gr.Markdown(
        f"**{md_escape(el.props.get('label'))}** {'★' * stars}{'☆' * (5 - stars)}", key=ctx.key(path, "Markdown")
    )


if __name__ == "__main__":
    og.Chat(library, components={"Rating": rating}, examples=["Rate five classic movies"]).launch(css=og.CSS)
