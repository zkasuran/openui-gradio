# SPDX-License-Identifier: MIT
"""Gradio drawers for the conformance suite's own library (tests/fixtures/openui-1.0/library.json).

The suite's library is not the standard one: ``Text(text, variant)``, ``Card(title, children)``,
``Form(name, children)`` and ``Metric`` differ. These drawers go through the public ``components=``
hook of ``Render``, the same hook an app uses for its own components. Stack, Button, Select, Table
and Col draw with the standard drawers. Input records ``componentType: "input"`` as the suite's
reference renderer does.
"""

from __future__ import annotations

import html

import gradio as gr

from openui_gradio.gradio.draw import Ctx, Draw, fmt, input_field, md_escape, text
from openui_gradio.lang.values import Element


def fixture_text(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    body = md_escape(fmt(el.props.get("text")))
    gr.Markdown(
        f"### {body}" if el.props.get("variant") == "heading" else body,
        elem_id=ctx.elem_id(el),
        key=ctx.key(path, "Markdown"),
    )


def fixture_card(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    with gr.Column(variant="panel", elem_classes=["oui-card"], key=ctx.key(path, "Column")):
        if el.props.get("title"):
            gr.Markdown(f"### {md_escape(el.props.get('title'))}", key=ctx.key(path, "Markdown:title"))
        ctx.children(el.props.get("children"), path, form)


def fixture_tag(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    color = {"green": "success", "red": "danger"}.get(text(el.props.get("color")), "neutral")
    label = md_escape(html.escape(text(el.props.get("text")), quote=False))
    gr.Markdown(f'<span class="oui-chip oui-chip-{color}">{label}</span>', key=ctx.key(path, "Markdown"))


def fixture_metric(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    gr.Markdown(
        f"{md_escape(el.props.get('label'))}  \n**{md_escape(fmt(el.props.get('value')))}**",
        elem_classes=["oui-metric"],
        elem_id=ctx.elem_id(el),
        key=ctx.key(path, "Markdown"),
    )


def fixture_form(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    name = text(el.props.get("name")) or None
    with gr.Column(elem_classes=["oui-form"], key=ctx.key(path, "Column")):
        ctx.children(el.props.get("children"), path, name)


def fixture_input(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    input_field(ctx, el, path, form, None, "input")


FIXTURE_COMPONENTS: dict[str, Draw] = {
    "Text": fixture_text,
    "Card": fixture_card,
    "Tag": fixture_tag,
    "Metric": fixture_metric,
    "Form": fixture_form,
    "Input": fixture_input,
}
