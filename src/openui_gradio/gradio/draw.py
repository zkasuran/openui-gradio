# SPDX-License-Identifier: MIT
"""Draw an evaluated OpenUI element tree as native Gradio components, inside a ``@gr.render``.

Every OpenUI component of the standard and chat libraries (86 names) maps to Gradio components:
layouts to Row, Column, Tabs and Accordion, forms to Textbox, Dropdown, Radio, CheckboxGroup, Slider
and DateTime, tables to Dataframe, charts to BarPlot, LinePlot, ScatterPlot and Plot, and text to
Markdown. The mapping table is ``COMPONENTS`` at the end of this file.

Keys: every Gradio component gets a key built from the turn, the element's path (statement names,
not positions, so a child that streams in early keeps its key) and its Gradio type. Inputs bound to a
``$variable`` add a write generation, so a value written by an action re-creates the input while a
value the user typed stays where it is, caret included.
"""

from __future__ import annotations

import html
import json
import math
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, TypeGuard
from urllib.parse import urlsplit

import gradio as gr
import plotly.graph_objects as go

from ..lang.jsvalues import UNDEFINED, is_nullish, js_number_to_string, js_to_string, to_number
from ..lang.rules import parse_structured_rules, validate
from ..lang.values import Element, ReactiveAssign, plan_steps
from .session import RenderSession, Turn
from .style import icon_glyph

Draw = Callable[["Ctx", Element, str, "str | None"], None]
MAX_TABLE_ROWS = 500
MAX_ELEMENTS = 1500
_EVENT: dict[str, Any] = {
    "show_progress": "hidden",
    "trigger_mode": "always_last",
    "concurrency_limit": None,
    "queue": True,
}


# ─── Text helpers ────────────────────────────────────────────────────────────

_ID_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")  # inline parts are named like ``likesField.0``
_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~])")


def md_escape(text: Any) -> str:
    """Model text shown as plain text: Markdown syntax in it is shown, not interpreted."""
    return _MD_SPECIAL.sub(r"\\\1", js_to_string("" if is_nullish(text) else text))


def text(value: Any) -> str:
    return "" if is_nullish(value) else js_to_string(value)


def safe_url(url: Any, *, image: bool = False) -> str | None:
    """http and https URLs only, at most 2,048 characters; SVG is refused for images."""
    if not isinstance(url, str) or len(url) > 2048:
        return None
    u = url.strip()
    try:
        parts = urlsplit(u)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    if image and parts.path.lower().endswith(".svg"):
        return None
    return u


def num(value: Any) -> float | int:
    n = to_number(value)
    return n if isinstance(n, int) or math.isfinite(n) else 0


def fmt(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return js_number_to_string(value)
    return text(value)


def is_el(value: Any, *names: str) -> TypeGuard[Element]:
    return isinstance(value, Element) and (not names or value.type_name in names)


def glyph_of(icon: Any, suffix: str = "") -> str:
    """The glyph of an ``Icon`` element, or nothing."""
    return icon_glyph(icon.props.get("name")) + suffix if is_el(icon) else ""


# ─── The drawing context ─────────────────────────────────────────────────────


@dataclass
class Ctx:
    """What a draw function needs: the session, the turn, and the components events talk to."""

    session: RenderSession
    turn: Turn
    state: gr.State
    tick: gr.State
    after_action: Callable[..., Any] | None = None
    dev: bool = True
    components: Mapping[str, Draw] | None = None
    name: str = "oui"
    count: int = 0
    forms: dict[str | None, list[tuple[str, list[Any], Callable[[], Any]]]] = field(default_factory=dict)
    sources: list[dict[str, Any]] = field(default_factory=list)  # a chat Card's sources, for [n] citations
    _ids: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.components = {**COMPONENTS, **(self.components or {})}

    def elem_id(self, el: Element) -> str | None:
        """``<name>-<turn>-<statement>`` on the first component a statement draws, for tests and CSS."""
        name = el.statement_id or el.component_id
        if not name:
            return None
        eid = f"{self.name}-{self.turn.id}-{_ID_UNSAFE.sub('-', name)}"
        if eid in self._ids:
            return None
        self._ids.add(eid)
        return eid

    @property
    def streaming(self) -> bool:
        return self.turn.streaming

    def key(self, path: str, kind: str, generation: int = 0) -> tuple[str, str, str, int]:
        return (self.turn.id, path, kind, generation)

    # ── events ──
    def on_value(
        self,
        component: Any,
        event: str,
        path: str,
        form: str | None,
        name: str,
        component_type: str | None,
        bound: Any,
        convert: Callable[[Any], Any],
        typed: tuple[str, int] | None = None,
        typed_number: bool = False,
    ) -> None:
        """Wire a user edit to the turn's state: a $variable binding or a form field."""
        session, turn = self.session, self.turn
        reactive = isinstance(bound, ReactiveAssign)

        def handler(value: Any, state: RenderSession, tick: int) -> Any:
            had_error = (form, name) in turn.field_errors
            with session.lock:
                session.write_value(turn, form, name, component_type, bound, convert(value), writer=path)
                if typed is not None:  # the box already shows this: the next frame must not send it back
                    turn.shown[typed] = value if typed_number else (value or "")
            # A plain form field changes nothing else on screen: no re-render unless an error clears.
            return tick + 1 if reactive or had_error else gr.skip()

        getattr(component, event)(
            handler, [component, self.state, self.tick], [self.tick], key=f"{path}:{event}", **_EVENT
        )

    def on_click(
        self, button: gr.Button, path: str, label: str, form: str | None, action: Any, validate_form: bool = False
    ) -> None:
        session, turn, forms = self.session, self.turn, self.forms
        urls = open_urls(action)

        def handler(state: RenderSession, tick: int) -> Any:
            if validate_form and not _validate_form(session, turn, form, forms):
                return tick + 1
            session.trigger(turn, label, form, action)
            return tick + 1

        js = None
        if urls and not validate_form:
            opens = "".join(f"window.open({json.dumps(u)}, '_blank', 'noopener');" for u in urls)
            js = f"(...args) => {{ {opens} return args; }}"
        event = button.click(handler, [self.state, self.tick], [self.tick], js=js, key=f"{path}:click", **_EVENT)
        if self.after_action is not None:
            event.then(self.after_action, [self.state, self.tick], [self.tick], key=f"{path}:then", **_EVENT)

    def register_field(self, form: str | None, name: str, rules: Any, read: Callable[[], Any]) -> None:
        parsed = parse_structured_rules(rules)
        if parsed:
            self.forms.setdefault(form, []).append((name, parsed, read))

    # ── nodes ──
    def node(self, value: Any, path: str, form: str | None) -> None:
        if value is None or value is UNDEFINED:
            return
        if isinstance(value, Element):
            self.count += 1
            if self.count > MAX_ELEMENTS:
                if self.count == MAX_ELEMENTS + 1:
                    gr.Markdown(
                        f"*The rest of this answer is longer than {MAX_ELEMENTS} components and is not shown.*",
                        key=self.key(path, "Markdown:limit"),
                    )
                return
            assert self.components is not None
            draw = self.components.get(value.type_name)
            if draw is None:
                if self.dev:
                    gr.Markdown(
                        f"Unknown component `{md_escape(value.type_name)}`",
                        elem_classes=["oui-unknown"],
                        key=self.key(path, "Markdown:unknown"),
                    )
                return
            draw(self, value, path, form)
        elif isinstance(value, list):
            self.children(value, path, form)
        elif isinstance(value, (str, int, float, bool)):
            gr.Markdown(md_escape(fmt(value)), key=self.key(path, "Markdown:text"))

    def children(self, items: Any, path: str, form: str | None) -> None:
        if not isinstance(items, list):
            self.node(items, path, form)
            return
        for child_path, child in self.paths(items, path):
            self.node(child, child_path, form)

    def paths(self, items: Sequence[Any], path: str) -> Iterator[tuple[str, Any]]:
        """Child paths by statement name: stable while siblings stream in out of order."""
        seen: Counter[str] = Counter()
        for i, item in enumerate(items):
            seg = (item.component_id or item.statement_id) if isinstance(item, Element) else None
            seg = seg or f"#{i}"
            seen[seg] += 1
            yield (f"{path}/{seg}" if seen[seg] == 1 else f"{path}/{seg}~{seen[seg]}"), item


def open_urls(action: Any) -> list[str]:
    """The URLs an action opens in a new tab: @OpenUrl steps with a safe http or https URL."""
    steps = plan_steps(action)
    if steps is None and isinstance(action, dict) and action.get("type") == "open_url":
        steps = [action]  # a single step used as the action (``go = Button("Go", docsStep)``)
    found = (safe_url(s.get("url")) for s in steps or [] if isinstance(s, dict) and s.get("type") == "open_url")
    return [u for u in found if u]


def _validate_form(
    session: RenderSession,
    turn: Turn,
    form: str | None,
    forms: dict[str | None, list[tuple[str, list[Any], Callable[[], Any]]]],
) -> bool:
    ok = True
    with session.lock:
        for name, rules, read in forms.get(form, []):
            error = validate(read(), rules)
            if error:
                turn.field_errors[(form, name)] = error
                ok = False
            else:
                turn.field_errors.pop((form, name), None)
    return ok


def _needs_validation(action: Any, variant: Any) -> bool:
    """React's rule: a primary button validates before a ToAssistant, custom or mutation step."""
    if (variant or "primary") != "primary":
        return False
    steps = plan_steps(action)
    if steps is None:
        return True
    return any(
        isinstance(s, dict)
        and (
            s.get("type") in ("continue_conversation", "custom_action")
            or (s.get("type") == "run" and s.get("refType") == "mutation")
        )
        for s in steps
    )


def _classes(props: dict[str, Any], *base: str) -> list[str]:
    out = list(base)
    for prop, prefix in (("gap", "oui-gap-"), ("align", "oui-align-"), ("justify", "oui-justify-")):
        if isinstance(props.get(prop), str):
            out.append(prefix + props[prop])
    if props.get("wrap") is True:
        out.append("oui-wrap")
    return out


@contextmanager
def flex(ctx: Ctx, props: dict[str, Any], path: str, *base: str, variant: str = "default") -> Iterator[None]:
    classes = _classes(props, *base)
    if props.get("direction") == "row":
        with gr.Row(elem_classes=classes, variant=variant, key=ctx.key(path, "Row")):  # type: ignore[arg-type]
            yield
    else:
        with gr.Column(elem_classes=classes, variant=variant, min_width=160, key=ctx.key(path, "Column")):  # type: ignore[arg-type]
            yield


# ─── Layout ──────────────────────────────────────────────────────────────────


def stack(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    with flex(ctx, el.props, path, "oui-stack"):
        ctx.children(el.props.get("children"), path, form)


def card(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    variant = el.props.get("variant") if el.props.get("variant") in ("card", "sunk", "clear") else "card"
    sources = [s for s in el.props.get("sources") or [] if isinstance(s, dict)]  # chat library only
    outer, ctx.sources = ctx.sources, sources or ctx.sources
    with flex(ctx, el.props, path, "oui-card", f"oui-{variant}", variant="panel"):
        ctx.children(el.props.get("children"), path, form)
        if sources:
            lines = []
            for n, src in enumerate(sources, 1):
                title = md_escape(src.get("title")) or md_escape(src.get("sourceName"))
                url = safe_url(src.get("url"))
                name = md_escape(src.get("sourceName")) if src.get("title") else ""
                lines.append(f"{n}. " + (f"[{title}](<{url}>)" if url else title) + (f" · {name}" if name else ""))
            gr.Markdown(
                "**Sources**\n\n" + "\n".join(lines),
                elem_classes=["oui-sources"],
                key=ctx.key(path, "Markdown:sources"),
            )
    ctx.sources = outer


_CITATION = re.compile(r"\[(\d{1,3})\](?![(\[])")


def cite(ctx: Ctx, md: str) -> str:
    """Inline ``[n]`` citations link to the chat Card's sources."""
    if not ctx.sources:
        return md

    def link(m: re.Match[str]) -> str:
        n = int(m.group(1))
        url = safe_url(ctx.sources[n - 1].get("url")) if 0 < n <= len(ctx.sources) else None
        return f"[\\[{n}\\]](<{url}>)" if url else m.group(0)

    return _CITATION.sub(link, md)


def tabs(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    """A tab bar (a keyed Radio) and the selected panel.

    Not gr.Tabs: in Gradio 6.34 a keyed gr.Tabs adds its tab buttons again on every re-render, and an
    unkeyed one is re-created on every frame, which makes charts inside it throw while the answer
    streams. The selected tab lives in the turn, so re-renders and later answers keep it.
    """
    items = [i for i in el.props.get("items") or [] if is_el(i)]
    if not items:
        return
    ids = [f"tab{n}" for n in range(len(items))]
    labels = [text(i.props.get("trigger")) or text(i.props.get("value")) or f"Tab {n + 1}" for n, i in enumerate(items)]
    chosen = ctx.turn.ui.get(path)
    current = chosen if chosen in ids else ids[0]
    with gr.Column(elem_classes=["oui-tabs"], key=ctx.key(path, "Column:tabs")):
        bar = gr.Radio(
            choices=list(zip(labels, ids, strict=True)),
            value=current,
            show_label=False,
            container=False,
            interactive=True,
            elem_classes=["oui-tabbar"],
            key=ctx.key(path, "Radio:tabs"),
        )
        for n, (item_path, item) in enumerate(ctx.paths(items, path)):
            if ids[n] == current:
                with gr.Column(elem_classes=["oui-tab-panel"], key=ctx.key(item_path, "Column:panel")):
                    ctx.children(item.props.get("content"), item_path, form)
    turn = ctx.turn

    def picked(value: Any, state: RenderSession, tick: int) -> Any:
        if value in ids:
            turn.ui[path] = value
        return tick + 1

    bar.input(picked, [bar, ctx.state, ctx.tick], [ctx.tick], key=f"{path}:tab", **_EVENT)


def accordion(ctx: Ctx, el: Element, path: str, form: str | None, open_while_streaming: bool = False) -> None:
    items = [i for i in el.props.get("items") or el.props.get("sections") or [] if is_el(i)]
    fold = el.props.get("isFoldable", True) is not False
    turn = ctx.turn
    for n, (item_path, item) in enumerate(ctx.paths(items, path)):
        p = item.props
        title = text(p.get("trigger")) or text(p.get("value"))
        if fold:
            # SectionBlock opens each section as it streams in, then only the first (React's rule);
            # once the user opens or closes one, their choice holds.
            default = (ctx.streaming or n == 0) if open_while_streaming else (n == 0 and len(items) == 1)
            is_open = bool(turn.ui.get(item_path, default))
            box = gr.Accordion(label=title, open=is_open, key=ctx.key(item_path, "Accordion"))
            with box:
                ctx.children(p.get("content"), item_path, form)

            def remember(state: bool, _p: str = item_path) -> Any:
                turn.ui[_p] = state
                return gr.skip()

            box.expand(lambda _p=item_path: remember(True, _p), None, None, key=f"{item_path}:expand", **_EVENT)
            box.collapse(lambda _p=item_path: remember(False, _p), None, None, key=f"{item_path}:collapse", **_EVENT)
        else:
            with gr.Column(key=ctx.key(item_path, "Column")):
                gr.Markdown(f"#### {md_escape(title)}", key=ctx.key(item_path, "Markdown:title"))
                ctx.children(p.get("content"), item_path, form)


def accordion_item(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    accordion(ctx, Element("Accordion", {"items": [el]}), path, form)


def tab_item(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    tabs(ctx, Element("Tabs", {"items": [el]}), path, form)


def steps(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    lines = []
    for n, item in enumerate((i for i in el.props.get("items") or [] if is_el(i)), 1):
        title, details = md_escape(item.props.get("title")), md_escape(item.props.get("details"))
        lines.append(f"{n}. **{title}**" + (f"  \n   {details}" if details else ""))
    if lines:
        gr.Markdown("\n".join(lines), elem_classes=["oui-steps"], key=ctx.key(path, "Markdown"))


def steps_item(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    steps(ctx, Element("Steps", {"items": [el]}), path, form)


def carousel(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    slides = el.props.get("children") or []
    variant = "sunk" if el.props.get("variant") == "sunk" else "card"
    with gr.Row(elem_classes=["oui-carousel"], key=ctx.key(path, "Row")):
        for n, slide in enumerate(slides if isinstance(slides, list) else [slides]):
            with gr.Column(
                variant="panel", elem_classes=["oui-card", f"oui-{variant}"], key=ctx.key(f"{path}/s{n}", "Column")
            ):
                ctx.children(slide, f"{path}/s{n}", form)


def separator(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    css = "oui-sep-vertical" if el.props.get("orientation") == "vertical" else "oui-sep"
    gr.HTML(f'<hr class="{css}" />', container=False, padding=False, key=ctx.key(path, "HTML"))


def modal(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    bound = el.props.get("open")
    if isinstance(bound, ReactiveAssign):
        open_ = ctx.turn.runtime.store.get(bound.target)
        target: str | None = bound.target
    else:
        open_, target = bound, None
    if not (open_ is True or open_ == "true"):
        return
    size = el.props.get("size") if el.props.get("size") in ("sm", "md", "lg") else "md"
    with gr.Column(variant="panel", elem_classes=["oui-modal", f"oui-size-{size}"], key=ctx.key(path, "Column")):
        with gr.Row(elem_classes=["oui-modal-bar"], key=ctx.key(path, "Row:bar")):
            gr.Markdown(f"### {md_escape(el.props.get('title'))}", key=ctx.key(path, "Markdown:title"))
            close = gr.Button("✕", size="sm", variant="secondary", key=ctx.key(path, "Button:close"))
        ctx.children(el.props.get("children"), path, form)
    if target is not None:
        session, turn = ctx.session, ctx.turn

        def closer(state: RenderSession, tick: int, _t: str = target) -> int:
            session.set_variable(turn, _t, False, writer=path)
            return tick + 1

        close.click(closer, [ctx.state, ctx.tick], [ctx.tick], key=f"{path}:close", **_EVENT)


# ─── Content ─────────────────────────────────────────────────────────────────


def card_header(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    title, sub = el.props.get("title"), el.props.get("subtitle")
    md = (f"### {md_escape(title)}\n" if title else "") + (md_escape(sub) if sub else "")
    if md:
        gr.Markdown(md, elem_classes=["oui-card-header"], key=ctx.key(path, "Markdown"))


def text_content(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    size = el.props.get("size") if isinstance(el.props.get("size"), str) else "default"
    gr.Markdown(
        cite(ctx, text(el.props.get("text"))),
        line_breaks=True,
        elem_classes=[f"oui-text-{size}"],
        key=ctx.key(path, "Markdown"),
    )


def markdown(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    variant = el.props.get("variant")
    body = gr.Markdown
    if variant in ("card", "sunk"):
        with gr.Column(variant="panel", elem_classes=["oui-card", f"oui-{variant}"], key=ctx.key(path, "Column")):
            body(text(el.props.get("textMarkdown")), key=ctx.key(path, "Markdown"))
    else:
        body(text(el.props.get("textMarkdown")), key=ctx.key(path, "Markdown"))


def callout(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    p = el.props
    bound = p.get("visible")
    if isinstance(bound, ReactiveAssign):
        shown = ctx.turn.runtime.store.get(bound.target)
        if not (shown is True or shown == "true"):
            return
        ctx.turn.dismiss_at.setdefault(bound.target, time.monotonic() + 3.0)  # auto-dismiss, as React does
    variant = (
        p.get("variant")
        if p.get("variant") in ("info", "warning", "error", "success", "neutral", "danger")
        else "neutral"
    )
    title, desc = p.get("title"), p.get("description")
    md = (f"**{md_escape(title)}**" if title else "") + (f"\n\n{md_escape(desc)}" if desc else "")
    gr.Markdown(md, elem_classes=["oui-callout", f"oui-v-{variant}"], key=ctx.key(path, "Markdown"))


def image(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    url = safe_url(el.props.get("src"), image=True)
    alt = text(el.props.get("alt")).replace("]", "")
    if url:
        gr.Markdown(f"![{alt}](<{url}>)", elem_classes=["oui-image"], key=ctx.key(path, "Markdown"))
    elif alt:
        gr.Markdown(f"*{md_escape(alt)}*", key=ctx.key(path, "Markdown"))


def image_gallery(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    items = []
    for img in el.props.get("images") or []:
        if isinstance(img, dict):
            url = safe_url(img.get("src"), image=True)
            if url:
                caption = " · ".join(x for x in (text(img.get("alt")), text(img.get("details"))) if x)
                items.append((url, caption or None))
    if items:
        gr.Gallery(
            items,
            columns=min(4, max(1, len(items))),
            height="auto",
            allow_preview=True,
            show_label=False,
            object_fit="cover",
            interactive=False,
            key=ctx.key(path, "Gallery"),
        )


_CODE_LANGS = {
    "py": "python",
    "js": "javascript",
    "ts": "typescript",
    "sh": "shell",
    "bash": "shell",
    "zsh": "shell",
    "yml": "yaml",
    "md": "markdown",
    "htm": "html",
    "c++": "cpp",
    "jsx": "javascript",
    "tsx": "typescript",
    "postgres": "sql",
    "postgresql": "sql",
    "mysql": "sql",
}


def code_block(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    lang = text(el.props.get("language")).lower()
    lang = _CODE_LANGS.get(lang, lang)
    gr.Code(
        text(el.props.get("codeString")),
        language=lang if lang in (gr.Code.languages or []) else None,  # type: ignore[arg-type]
        interactive=False,
        show_label=False,
        key=ctx.key(path, "Code"),
    )


def inline_header(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    head, desc = el.props.get("heading"), el.props.get("description")
    gr.Markdown(f"**{md_escape(head)}**" + (f"  \n{md_escape(desc)}" if desc else ""), key=ctx.key(path, "Markdown"))


def label(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    gr.Markdown(f"**{md_escape(el.props.get('text'))}**", key=ctx.key(path, "Markdown"))


# Inline building blocks as Markdown: one Markdown per card instead of one component per line.
def inline_md(value: Any) -> str:
    if not isinstance(value, Element):
        return md_escape(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
    p, t = value.props, value.type_name
    if t in ("Text", "BoldText"):
        main = md_escape(fmt(p.get("value")))
        main = f"**{main}**" if t == "BoldText" else main
        raw = fmt(p.get("subtext")) if p.get("subtext") is not None else ""
        sub = md_escape(html.escape(raw, quote=False))
        if sub and p.get("subtextVariant") == "metric" and raw.lstrip()[:1] in ("+", "-", "\u2212"):
            # 'metric' colours a leading + green and a leading - red, as the React library does
            sub = f'<span class="{"oui-up" if raw.lstrip()[0] == "+" else "oui-down"}">{sub}</span>'
        return main + (f"  \n{sub}" if sub else "")
    if t == "IconText":
        glyph = glyph_of(p.get("icon"))
        title = md_escape(p.get("title"))
        title = f"**{title}**" if p.get("bold") is not False else title
        sub = md_escape(p.get("subtitle")) if p.get("subtitle") else ""
        return f"{glyph} {title}".strip() + (f"  \n{sub}" if sub else "")
    if t in ("ImageText", "ImageTextLarge"):
        url = safe_url(p.get("src"), image=True)
        img = f"![{text(p.get('alt')).replace(']', '')}](<{url}>)" if url else ""
        title = f"**{md_escape(p.get('title'))}**"
        sub = md_escape(p.get("subtitle")) if p.get("subtitle") else ""
        sep = "\n\n" if t == "ImageTextLarge" else " "
        return (img + sep if img else "") + title + (f"  \n{sub}" if sub else "")
    if t in ("MetricIndicatorInline", "MetricIndicatorWithStrikethrough"):
        out = f"**{md_escape(p.get('value'))}**"
        if t == "MetricIndicatorWithStrikethrough" and p.get("previousValue"):
            out += f" ~~{md_escape(p.get('previousValue'))}~~"
        trend = p.get("trend")
        if isinstance(trend, dict) and trend.get("value") is not None:
            arrow = "▲" if trend.get("direction") == "up" else "▼"
            out += f" {arrow} {md_escape(fmt(trend.get('value')))}%"
        if p.get("subtext"):
            out += f"  \n{md_escape(p.get('subtext'))}"
        return out
    if t == "Tag":
        glyph = glyph_of(p.get("icon"), " ")
        variant = p.get("variant") if p.get("variant") in _TAG_COLORS else "neutral"
        label = md_escape(html.escape(glyph + text(p.get("text")), quote=False))
        return f'<span class="oui-chip oui-chip-{variant}">{label}</span>'
    if t == "Icon":
        return icon_glyph(p.get("name"))
    if t == "Image":
        url = safe_url(p.get("src"), image=True)
        return f"![{text(p.get('alt')).replace(']', '')}](<{url}>)" if url else md_escape(p.get("alt"))
    return ""


def inline(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    md = inline_md(el)
    if md:
        classes = ["oui-metric"] if el.type_name.startswith("Metric") else []
        gr.Markdown(md, elem_classes=classes, key=ctx.key(path, "Markdown"))


# ─── Tables ──────────────────────────────────────────────────────────────────


def table(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    cols = [c for c in el.props.get("columns") or [] if is_el(c, "Col")]
    if not cols:
        return
    data = []
    for c in cols:
        d = c.props.get("data")
        data.append(d if isinstance(d, list) else ([] if d is None else [d]))
    rows = min(max((len(d) for d in data), default=0), MAX_TABLE_ROWS)
    headers = [text(c.props.get("label")) or " " for c in cols]
    if any(isinstance(cell, Element) for d in data for cell in d[:rows]):
        # Components in cells (buttons, tags): a grid of native components instead of a Dataframe.
        with gr.Column(variant="panel", key=ctx.key(path, "Column")):
            with gr.Row(key=ctx.key(path, "Row:head")):
                for n, h in enumerate(headers):
                    gr.Markdown(f"**{md_escape(h)}**", key=ctx.key(f"{path}/h{n}", "Markdown"))
            for r in range(rows):
                with gr.Row(key=ctx.key(f"{path}/r{r}", "Row")):
                    for n, d in enumerate(data):
                        item = d[r] if r < len(d) else None
                        with gr.Column(min_width=80, key=ctx.key(f"{path}/r{r}c{n}", "Column")):
                            ctx.node(item if isinstance(item, Element) else fmt(item), f"{path}/r{r}c{n}", form)
        return

    def is_number(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    numeric = [
        c.props.get("type") == "number"
        or (any(is_number(v) for v in d[:rows]) and all(is_number(v) or v is None for v in d[:rows]))
        for c, d in zip(cols, data, strict=True)
    ]

    def cell(d: list[Any], r: int, number: bool) -> Any:
        v = d[r] if r < len(d) else None
        if number:
            return v if is_number(v) else None
        return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else fmt(v)

    value = [[cell(d, r, n) for d, n in zip(data, numeric, strict=True)] for r in range(rows)]
    gr.Dataframe(
        value=value,
        headers=headers,
        datatype=["number" if n else "str" for n in numeric],
        interactive=False,
        wrap=True,
        max_height=420,
        show_label=False,
        type="array",
        elem_classes=["oui-table"],
        show_search="search" if rows > 12 else "none",
        key=ctx.key(path, "Dataframe"),
    )


def editable_table(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    p = el.props
    name = text(p.get("name")) or "table"
    columns = [c for c in p.get("columns") or [] if isinstance(c, dict)]
    if not columns:
        return
    keys = [text(c.get("key")) or f"c{n}" for n, c in enumerate(columns)]
    headers = [text(c.get("header")) or k for c, k in zip(columns, keys, strict=True)]
    stored = ctx.turn.runtime.get_field_value(name, name)
    data = p.get("data")
    rows: list[Any] = stored if isinstance(stored, list) else (data if isinstance(data, list) else [])
    ids = [text(r.get("id")) if isinstance(r, dict) else str(n) for n, r in enumerate(rows)]
    value = [
        [
            (r.get("values") or [None] * len(keys))[k]
            if isinstance(r, dict) and k < len(r.get("values") or [])
            else None
            for k in range(len(keys))
        ]
        for r in rows[:MAX_TABLE_ROWS]
    ]
    kinds: list[Literal["number", "str"]] = [
        "number" if c.get("type") == "number" else "str" for c in columns
    ]  # dates as text
    with gr.Column(key=ctx.key(path, "Column")):
        df = gr.Dataframe(
            value=value,
            headers=headers,
            datatype=kinds,
            interactive=not ctx.streaming,
            type="array",
            show_label=False,
            max_height=420,
            elem_classes=["oui-table"],
            elem_id=ctx.elem_id(el),
            key=ctx.key(path, "Dataframe"),
        )

        def convert(v: Any) -> Any:
            out = []
            for n, row in enumerate(v or []):
                out.append({"id": ids[n] if n < len(ids) else str(n), "values": list(row)})
            return out

        ctx.on_value(df, "input", path, name, name, "EditableTable", None, convert)
        save = gr.Button(
            "Save changes",
            size="sm",
            variant="primary",
            interactive=not ctx.streaming,
            key=ctx.key(path, "Button:save"),
        )
        ctx.on_click(save, f"{path}/save", "Save Changes", name, None)


def entity_list(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    p = el.props
    rows = [r for r in p.get("rows") or [] if isinstance(r, dict)]
    header = p.get("header") if isinstance(p.get("header"), dict) else None
    footer = p.get("footer") if isinstance(p.get("footer"), dict) else None
    body = [[text(r.get("left")), fmt(r.get("right"))] for r in rows + ([footer] if footer else [])]
    if body:
        heads = [text(header.get("left")) or " ", text(header.get("right")) or " "] if header else [" ", " "]
        gr.Dataframe(
            value=body,
            headers=heads,
            interactive=False,
            type="array",
            show_label=False,
            wrap=True,
            elem_classes=["oui-table"],
            key=ctx.key(path, "Dataframe"),
        )


# ─── Charts ──────────────────────────────────────────────────────────────────


def _series(el: Element) -> tuple[list[str], list[tuple[str, list[float | int]]]]:
    labels = [text(x) for x in el.props.get("labels") or []]
    series = []
    for s in el.props.get("series") or []:
        if is_el(s, "Series"):
            vals = s.props.get("values") or []
            series.append(
                (
                    text(s.props.get("category")) or "value",
                    [num(v) for v in (vals if isinstance(vals, list) else [vals])],
                )
            )
    return labels, series


def _frame(labels: list[str], series: list[tuple[str, list[float | int]]]) -> Any:
    import pandas as pd

    rows = [
        {"label": lab, "series": name, "value": vals[i]}
        for name, vals in series
        for i, lab in enumerate(labels)
        if i < len(vals)
    ]
    return pd.DataFrame(rows, columns=["label", "series", "value"])


def _stacked_range(series: list[tuple[str, list[float | int]]]) -> list[float | None]:
    """Bars start at zero: the axis spans 0 and the tallest stack, with 5 percent headroom."""
    lo = hi = 0.0
    for i in range(max((len(v) for _, v in series), default=0)):
        vals = [v[i] for _, v in series if i < len(v)]
        hi = max(hi, float(sum(x for x in vals if x > 0)))
        lo = min(lo, float(sum(x for x in vals if x < 0)))
    pad = (hi - lo) * 0.05 or 1.0
    return [lo - pad if lo < 0 else 0.0, hi + pad if hi > 0 else 0.0]


# The palette and type of Gradio's native plots (Vega's tableau10), so plotly charts sit beside them.
PALETTE = ["#4c78a8", "#f58518", "#e45756", "#72b7b2", "#54a24b", "#eeca3b", "#b279a2", "#ff9da6", "#9d755d", "#bab0ac"]
_GRID = "rgba(128,128,128,0.22)"


def _plotly(fig: Any, height: Any = None) -> Any:
    fig.update_layout(
        margin={"l": 10, "r": 10, "t": 30, "b": 10},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=PALETTE,
        legend={"orientation": "h"},
        font={"color": "#7b8494", "size": 12, "family": "Source Sans Pro, ui-sans-serif, system-ui, sans-serif"},
        height=int(num(height)) if height else 320,
    )
    fig.update_xaxes(gridcolor=_GRID, zerolinecolor=_GRID)
    fig.update_yaxes(gridcolor=_GRID, zerolinecolor=_GRID)
    return fig


def bar_chart(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    labels, series = _series(el)
    if not labels or not series:
        return
    p = el.props
    horizontal = el.type_name == "HorizontalBarChart"
    grouped = p.get("variant") != "stacked" and len(series) > 1
    if horizontal or grouped:
        fig = go.Figure(
            [
                go.Bar(
                    name=name,
                    x=vals if horizontal else labels[: len(vals)],
                    y=labels[: len(vals)] if horizontal else vals,
                    orientation="h" if horizontal else "v",
                )
                for name, vals in series
            ]
        )
        fig.update_layout(
            barmode="group" if grouped else "stack",
            xaxis_title=text(p.get("xLabel")) or None,
            yaxis_title=text(p.get("yLabel")) or None,
        )
        gr.Plot(_plotly(fig, p.get("height")), show_label=False, key=ctx.key(path, "Plot"))
        return
    gr.BarPlot(
        _frame(labels, series),
        x="label",
        y="value",
        color="series" if len(series) > 1 else None,
        x_title=text(p.get("xLabel")) or " ",
        y_title=text(p.get("yLabel")) or " ",
        sort=list(dict.fromkeys(labels)),
        y_lim=_stacked_range(series),
        height=int(num(p.get("height"))) if p.get("height") else None,
        show_label=False,
        key=ctx.key(path, "BarPlot"),
    )


def line_chart(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    labels, series = _series(el)
    if not labels or not series:
        return
    p = el.props
    if el.type_name == "AreaChart" or p.get("variant") in ("natural", "step"):
        shape = {"natural": "spline", "step": "hv"}.get(text(p.get("variant")), "linear")
        fill = "tonexty" if el.type_name == "AreaChart" else None
        fig = go.Figure(
            [
                go.Scatter(
                    name=name,
                    x=labels[: len(vals)],
                    y=vals,
                    mode="lines",
                    line={"shape": shape},
                    fill=("tozeroy" if n == 0 else fill) if fill else None,
                    stackgroup="one" if fill else None,
                )
                for n, (name, vals) in enumerate(series)
            ]
        )
        fig.update_layout(xaxis_title=text(p.get("xLabel")) or None, yaxis_title=text(p.get("yLabel")) or None)
        gr.Plot(_plotly(fig, p.get("height")), show_label=False, key=ctx.key(path, "Plot"))
        return
    gr.LinePlot(
        _frame(labels, series),
        x="label",
        y="value",
        color="series" if len(series) > 1 else None,
        x_title=text(p.get("xLabel")) or " ",
        y_title=text(p.get("yLabel")) or " ",
        sort=list(dict.fromkeys(labels)),
        height=int(num(p.get("height"))) if p.get("height") else None,
        show_label=False,
        key=ctx.key(path, "LinePlot"),
    )


def radar_chart(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    labels, series = _series(el)
    if not labels or not series:
        return
    fig = go.Figure(
        [
            go.Scatterpolar(name=name, r=vals + vals[:1], theta=labels[: len(vals)] + labels[:1], fill="toself")
            for name, vals in series
        ]
    )
    fig.update_layout(
        polar={
            "bgcolor": "rgba(0,0,0,0)",
            "radialaxis": {"gridcolor": _GRID, "tickfont": {"size": 9}, "angle": 90},
            "angularaxis": {"gridcolor": _GRID},
        }
    )
    gr.Plot(_plotly(fig), show_label=False, key=ctx.key(path, "Plot"))


def _slices(el: Element) -> tuple[list[str], list[float | int]]:
    labels = [text(x) for x in el.props.get("labels") or []]
    values = el.props.get("values") or []
    vals = [num(v) for v in (values if isinstance(values, list) else [values])]
    n = min(len(labels), len(vals))
    return labels[:n], vals[:n]


def pie_chart(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    labels, vals = _slices(el)
    if not labels:
        return
    p = el.props
    if el.type_name == "SingleStackedBarChart":
        fig = go.Figure([go.Bar(name=lab, x=[v], y=[""], orientation="h") for lab, v in zip(labels, vals, strict=True)])
        fig.update_layout(barmode="stack", yaxis={"visible": False})
        gr.Plot(_plotly(fig, 140), show_label=False, key=ctx.key(path, "Plot"))
        return
    if el.type_name == "RadialChart":
        # Concentric rings, one per label, each swept in proportion to the largest value (Recharts' RadialBarChart).
        top = max((abs(v) for v in vals), default=0) or 1
        rings = [
            go.Barpolar(
                name=lab,
                r=[1],
                base=[1.2 + n * 1.25],
                theta=[abs(v) / top * 180],
                width=[abs(v) / top * 360],
                marker={"color": PALETTE[n % len(PALETTE)], "line": {"width": 0}},
                hovertext=[f"{lab}: {fmt(v)}"],
                hoverinfo="text",
            )
            for n, (lab, v) in enumerate(zip(labels, vals, strict=True))
        ]
        fig = go.Figure(rings)
        fig.update_layout(
            polar={
                "bgcolor": "rgba(0,0,0,0)",
                "radialaxis": {"visible": False, "range": [0, 1.2 + len(vals) * 1.25]},
                "angularaxis": {"visible": False, "direction": "clockwise", "rotation": 90},
            }
        )
        gr.Plot(_plotly(fig), show_label=False, key=ctx.key(path, "Plot"))
        return
    hole = 0.5 if p.get("variant") == "donut" else 0
    fig = go.Figure([go.Pie(labels=labels, values=vals, hole=hole, sort=False)])
    if p.get("appearance") == "semiCircular":
        fig.update_traces(rotation=270, direction="clockwise")
    gr.Plot(_plotly(fig), show_label=False, key=ctx.key(path, "Plot"))


def scatter_chart(ctx: Ctx, el: Element, path: str, form: str | None) -> None:
    traces = []
    for s in el.props.get("datasets") or []:
        if not is_el(s, "ScatterSeries"):
            continue
        pts = [pt for pt in s.props.get("points") or [] if is_el(pt, "Point")]
        if not pts:
            continue
        zs = [num(pt.props.get("z")) for pt in pts if pt.props.get("z") is not None]
        size: Any = 11
        if zs and len(zs) == len(pts):  # z sizes the bubbles
            top = max(abs(z) for z in zs) or 1
            size = [8 + 28 * abs(z) / top for z in zs]
        traces.append(
            go.Scatter(
                name=text(s.props.get("name")) or "points",
                mode="markers",
                x=[num(pt.props.get("x")) for pt in pts],
                y=[num(pt.props.get("y")) for pt in pts],
                marker={"size": size, "opacity": 0.85},
            )
        )
    if traces:
        p = el.props
        fig = go.Figure(traces)
        fig.update_layout(xaxis_title=text(p.get("xLabel")) or None, yaxis_title=text(p.get("yLabel")) or None)
        gr.Plot(_plotly(fig), show_label=False, key=ctx.key(path, "Plot"))


# ─── Forms ───────────────────────────────────────────────────────────────────


@dataclass
class FieldInfo:
    label: str | None = None
    hint: str | None = None


def form(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    name = text(el.props.get("name")) or None
    with gr.Column(elem_classes=["oui-form"], key=ctx.key(path, "Column")):
        for child_path, child in ctx.paths(el.props.get("fields") or [], f"{path}/fields"):
            ctx.node(child, child_path, name)
        ctx.node(el.props.get("buttons"), f"{path}/buttons", name)


def form_control(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    # Its own column: Gradio wraps inputs in a Form block that takes no CSS class, so a field kept in
    # a column of its own still sits where the program puts it, with its error message under it.
    with gr.Column(key=ctx.key(path, "Column:control"), elem_classes=["oui-control"], min_width=0):
        inp = el.props.get("input")
        info = FieldInfo(text(el.props.get("label")) or None, text(el.props.get("hint")) or None)
        if is_el(inp):
            draw = FIELDS.get(inp.type_name)
            if draw is not None:
                child_path = f"{path}/{inp.component_id or inp.statement_id or 'input'}"
                draw(ctx, inp, child_path, form_name, info)
                error = ctx.turn.field_errors.get((form_name, text(inp.props.get("name"))))
                if error:
                    gr.Markdown(
                        md_escape(error), elem_classes=["oui-field-error"], key=ctx.key(child_path, "Markdown:error")
                    )
                return
        if info.label:
            gr.Markdown(f"**{md_escape(info.label)}**", key=ctx.key(path, "Markdown"))
        ctx.node(inp, f"{path}/input", form_name)


def _bound_value(ctx: Ctx, form_name: str | None, el: Element, prop: str = "value") -> tuple[Any, Any, str]:
    name = text(el.props.get("name")) or el.component_id or "field"
    bound = el.props.get(prop)
    binding = ctx.session.binding(ctx.turn, form_name, name, bound)
    return name, bound, ("" if binding.value is UNDEFINED else binding.value)


def _typed_value(ctx: Ctx, path: str, bound: Any, value: Any) -> tuple[dict[str, Any], tuple[str, int]]:
    """The ``value`` argument of a text field, and the slot its handler reports typed values to.

    A keyed Gradio Textbox or Number takes any value passed on a re-render, even one that only echoes
    an earlier keystroke, and the characters still in flight are lost. Over a real network several
    frames arrive between two keystrokes. So a field already on screen gets no value while the value
    is the one it shows or the one the user last typed: Gradio keeps what is in the box. The value is
    sent when the field appears, when the program changes it (a state declaration that streams in),
    and on a new key after a program write (``_gen``).
    """
    slot = (path, _gen(ctx, bound, path))
    on_screen = ctx.turn.sent.get(slot) == ctx.turn.renders - 1
    ctx.turn.sent[slot] = ctx.turn.renders
    if on_screen and slot in ctx.turn.shown and ctx.turn.shown[slot] == value:
        return {}, slot
    ctx.turn.shown[slot] = value
    return {"value": value}, slot


def _gen(ctx: Ctx, bound: Any, path: str) -> int:
    return ctx.turn.generation(bound.target, path) if isinstance(bound, ReactiveAssign) else 0


def _reader(ctx: Ctx, form_name: str | None, name: str, bound: Any) -> Callable[[], Any]:
    def read() -> Any:
        if isinstance(bound, ReactiveAssign):
            v = ctx.turn.runtime.store.get(bound.target)
        else:
            v = ctx.turn.runtime.get_field_value(form_name, name)
        return None if v is UNDEFINED else v

    return read


def input_field(
    ctx: Ctx,
    el: Element,
    path: str,
    form_name: str | None,
    info: FieldInfo | None = None,
    component_type: str | None = None,
) -> None:
    info = info or FieldInfo()
    name, bound, value = _bound_value(ctx, form_name, el)
    kind = el.props.get("type")
    ctx.register_field(form_name, name, el.props.get("rules"), _reader(ctx, form_name, name, bound))
    key = ctx.key(path, "Number" if kind == "number" else "Textbox", _gen(ctx, bound, path))
    common: dict[str, Any] = {
        "label": info.label or None,
        "show_label": bool(info.label),
        "info": info.hint,
        "key": key,
        "elem_id": ctx.elem_id(el),
    }
    if kind == "number":
        n = to_number(value) if value not in ("", None) else None
        given, slot = _typed_value(ctx, path, bound, n)
        number_box = gr.Number(interactive=True, **given, **common)
        ctx.on_value(
            number_box,
            "input",
            path,
            form_name,
            name,
            component_type,
            bound,
            lambda v: "" if v is None else js_number_to_string(v),
            typed=slot,
            typed_number=True,
        )
        return
    given, slot = _typed_value(ctx, path, bound, text(value))
    text_box = gr.Textbox(
        interactive=True,
        placeholder=text(el.props.get("placeholder")) or None,
        type="password" if kind == "password" else "email" if kind == "email" else "text",
        **given,
        **common,
    )
    ctx.on_value(text_box, "input", path, form_name, name, component_type, bound, lambda v: v or "", typed=slot)


def text_area(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    name, bound, value = _bound_value(ctx, form_name, el)
    ctx.register_field(form_name, name, el.props.get("rules"), _reader(ctx, form_name, name, bound))
    rows = int(num(el.props.get("rows"))) if el.props.get("rows") else 3
    given, slot = _typed_value(ctx, path, bound, text(value))
    comp = gr.Textbox(
        interactive=True,
        placeholder=text(el.props.get("placeholder")) or None,
        lines=max(2, min(rows, 20)),
        **given,
        label=info.label or None,
        show_label=bool(info.label),
        info=info.hint,
        elem_id=ctx.elem_id(el),
        key=ctx.key(path, "Textbox:area", _gen(ctx, bound, path)),
    )
    ctx.on_value(comp, "input", path, form_name, name, None, bound, lambda v: v or "", typed=slot)


def _choices(items: Any, value_key: str = "value", label_key: str = "label") -> list[tuple[str, str]]:
    out = []
    for item in items or []:
        if is_el(item):
            v = text(item.props.get(value_key))
            out.append((text(item.props.get(label_key)) or v, v))
    return out


def select(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    name, bound, value = _bound_value(ctx, form_name, el)
    choices = _choices(el.props.get("items"))
    ctx.register_field(form_name, name, el.props.get("rules"), _reader(ctx, form_name, name, bound))
    current = text(value) if text(value) in {v for _, v in choices} else None
    comp = gr.Dropdown(
        choices=choices,
        value=current,
        label=info.label or text(el.props.get("placeholder")) or None,
        show_label=bool(info.label),
        info=info.hint,
        interactive=True,
        elem_id=ctx.elem_id(el),
        key=ctx.key(path, "Dropdown", _gen(ctx, bound, path)),
    )
    ctx.on_value(comp, "input", path, form_name, name, None, bound, lambda v: v or "")


def date_picker(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    name, bound, value = _bound_value(ctx, form_name, el)
    ctx.register_field(form_name, name, el.props.get("rules"), _reader(ctx, form_name, name, bound))
    gen = _gen(ctx, bound, path)
    if el.props.get("mode") == "range":
        rng: dict[str, Any] = value if isinstance(value, dict) else {}
        with gr.Row(key=ctx.key(path, "Row")):
            start = gr.DateTime(
                interactive=True,
                value=text(rng.get("from")) or None,
                include_time=False,
                type="string",
                label=(info.label or "From") + " (from)" if info.label else "From",
                key=ctx.key(path, "DateTime:from", gen),
            )
            end = gr.DateTime(
                interactive=True,
                value=text(rng.get("to")) or None,
                include_time=False,
                type="string",
                label="To",
                key=ctx.key(path, "DateTime:to", gen),
            )
        session, turn = ctx.session, ctx.turn

        def on_range(a: Any, b: Any, state: RenderSession, tick: int) -> int:
            session.write_value(turn, form_name, name, None, bound, {"from": a or None, "to": b or None}, writer=path)
            return tick + 1

        for side, comp in (("from", start), ("to", end)):
            comp.change(on_range, [start, end, ctx.state, ctx.tick], [ctx.tick], key=f"{path}:{side}", **_EVENT)
        return
    comp = gr.DateTime(
        interactive=True,
        value=text(value) or None,
        include_time=False,
        type="string",
        label=info.label or None,
        show_label=bool(info.label),
        info=info.hint,
        key=ctx.key(path, "DateTime", gen),
    )
    ctx.on_value(comp, "change", path, form_name, name, None, bound, lambda v: v or None)


def slider(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    p = el.props
    name, bound, value = _bound_value(ctx, form_name, el)
    lo, hi = num(p.get("min")), num(p.get("max"))
    if hi <= lo:
        hi = lo + 1
    step = num(p.get("step")) if p.get("step") else (1 if p.get("variant") == "discrete" else (hi - lo) / 100)
    raw_default = p.get("defaultValue")
    default: list[Any] = raw_default if isinstance(raw_default, list) else []
    current: list[Any] = (
        value
        if isinstance(value, list)
        else ([value] if isinstance(value, (int, float)) and not isinstance(value, bool) else default)
    )
    vals = [min(hi, max(lo, num(v))) for v in current] or [lo]
    ctx.register_field(form_name, name, p.get("rules"), _reader(ctx, form_name, name, bound))
    title = info.label or text(p.get("label")) or None
    gen = _gen(ctx, bound, path)
    if len(vals) >= 2:
        with gr.Row(key=ctx.key(path, "Row")):
            a = gr.Slider(
                lo,
                hi,
                interactive=True,
                value=vals[0],
                step=step,
                label=f"{title or ''} from".strip(),
                key=ctx.key(path, "Slider:a", gen),
            )
            b = gr.Slider(
                lo, hi, interactive=True, value=vals[1], step=step, label="to", key=ctx.key(path, "Slider:b", gen)
            )
        session, turn = ctx.session, ctx.turn

        def on_pair(x: Any, y: Any, state: RenderSession, tick: int) -> int:
            session.write_value(turn, form_name, name, None, bound, sorted([num(x), num(y)]), writer=path)
            return tick + 1

        for n, comp in enumerate((a, b)):
            comp.input(on_pair, [a, b, ctx.state, ctx.tick], [ctx.tick], key=f"{path}:pair{n}", **_EVENT)
        return
    comp = gr.Slider(
        lo,
        hi,
        interactive=True,
        value=vals[0],
        step=step,
        label=title,
        show_label=bool(title),
        info=info.hint,
        key=ctx.key(path, "Slider", gen),
    )
    ctx.on_value(comp, "input", path, form_name, name, None, bound, lambda v: [num(v)])


def check_box_group(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    name, bound, value = _bound_value(ctx, form_name, el)
    items = [i for i in el.props.get("items") or [] if is_el(i)]
    names = [text(i.props.get("name")) or text(i.props.get("label")) for i in items]
    stored = (
        value
        if isinstance(value, dict)
        else {n: i.props.get("defaultChecked") is True for n, i in zip(names, items, strict=True)}
    )
    choices = [(text(i.props.get("label")) or n, n) for n, i in zip(names, items, strict=True)]
    descs = [text(i.props.get("description")) for i in items if i.props.get("description")]
    ctx.register_field(form_name, name, el.props.get("rules"), _reader(ctx, form_name, name, bound))
    comp = gr.CheckboxGroup(
        interactive=True,
        choices=choices,
        value=[n for n in names if stored.get(n)],
        label=info.label or None,
        show_label=bool(info.label),
        info=info.hint or (" · ".join(descs) if descs else None),
        key=ctx.key(path, "CheckboxGroup", _gen(ctx, bound, path)),
    )
    ctx.on_value(comp, "input", path, form_name, name, None, bound, lambda v: {n: n in (v or []) for n in names})


def radio_group(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    name, bound, value = _bound_value(ctx, form_name, el)
    items = [i for i in el.props.get("items") or [] if is_el(i)]
    choices = []
    for i in items:
        v = text(i.props.get("value"))
        lab = text(i.props.get("label")) or v
        desc = text(i.props.get("description"))
        choices.append((f"{lab} — {desc}" if desc else lab, v))
    current = text(value) or text(el.props.get("defaultValue"))
    ctx.register_field(form_name, name, el.props.get("rules"), _reader(ctx, form_name, name, bound))
    comp = gr.Radio(
        interactive=True,
        choices=choices,
        value=current if current in {v for _, v in choices} else None,
        label=info.label or None,
        show_label=bool(info.label),
        info=info.hint,
        key=ctx.key(path, "Radio", _gen(ctx, bound, path)),
    )
    ctx.on_value(comp, "input", path, form_name, name, None, bound, lambda v: v or "")


def switch_group(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    name, bound, value = _bound_value(ctx, form_name, el)
    items = [i for i in el.props.get("items") or [] if is_el(i)]
    names = [text(i.props.get("name")) or text(i.props.get("label")) for i in items]
    stored = (
        dict(value)
        if isinstance(value, dict)
        else {n: i.props.get("defaultChecked") is True for n, i in zip(names, items, strict=True)}
    )
    gen = _gen(ctx, bound, path)
    with gr.Column(
        variant="panel" if el.props.get("variant") in ("card", "sunk") else "default", key=ctx.key(path, "Column")
    ):
        if info.label:
            gr.Markdown(f"**{md_escape(info.label)}**", key=ctx.key(path, "Markdown:label"))
        boxes = []
        for n, item in zip(names, items, strict=True):
            boxes.append(
                gr.Checkbox(
                    interactive=True,
                    value=bool(stored.get(n)),
                    label=text(item.props.get("label")) or n,
                    info=text(item.props.get("description")) or None,
                    key=ctx.key(f"{path}/{n}", "Checkbox", gen),
                )
            )
    session, turn = ctx.session, ctx.turn
    for n, box in zip(names, boxes, strict=True):

        def on_switch(v: Any, state: RenderSession, tick: int, _n: str = n) -> int:
            with session.lock:
                current = (
                    turn.runtime.store.get(bound.target)
                    if isinstance(bound, ReactiveAssign)
                    else turn.runtime.get_field_value(form_name, name)
                )
                agg = dict(current) if isinstance(current, dict) else dict(stored)
                agg[_n] = bool(v)
                session.write_value(turn, form_name, name, None, bound, agg, writer=path)
            return tick + 1

        box.input(on_switch, [box, ctx.state, ctx.tick], [ctx.tick], key=f"{path}/{n}:input", **_EVENT)


def chips(ctx: Ctx, el: Element, path: str, form_name: str | None, info: FieldInfo | None = None) -> None:
    info = info or FieldInfo()
    p = el.props
    option_cards = el.type_name == "OptionCards"
    name = text(p.get("name")) or el.component_id or "choice"
    multiple = p.get("type", "multiple") != "single"
    items = [i for i in p.get("items") or [] if is_el(i)]
    choices = []
    for i in items:
        v = text(i.props.get("value"))
        if option_cards:
            lab = text(i.props.get("title")) or v
            sub = text(i.props.get("subtitle"))
            choices.append((f"{lab} — {sub}" if sub else lab, v))
        else:
            glyph = glyph_of(i.props.get("icon"), " ")
            choices.append((glyph + (text(i.props.get("label")) or v), v))
    stored = ctx.turn.runtime.get_field_value(form_name, name)
    default = p.get("defaultValue")
    if stored is UNDEFINED:
        stored = default
    selected = (
        [stored]
        if isinstance(stored, str) and stored
        else [x for x in stored if isinstance(x, str)]
        if isinstance(stored, list)
        else []
    )
    valid = {v for _, v in choices}
    selected = [s for s in selected if s in valid]
    ctx.register_field(form_name, name, p.get("rules"), _reader(ctx, form_name, name, None))
    classes = ["oui-option-cards" if option_cards else "oui-chips"]
    common: dict[str, Any] = {
        "label": info.label or None,
        "show_label": bool(info.label),
        "info": info.hint,
        "elem_classes": classes,
    }
    ctype = "OptionCards" if option_cards else "Chips"
    if multiple:
        boxes = gr.CheckboxGroup(
            interactive=True, choices=choices, value=selected, key=ctx.key(path, "CheckboxGroup"), **common
        )
        ctx.on_value(boxes, "input", path, form_name, name, ctype, None, lambda v: list(v or []))
    else:
        comp = gr.Radio(
            interactive=True,
            choices=choices,
            value=selected[0] if selected else None,
            key=ctx.key(path, "Radio"),
            **common,
        )
        ctx.on_value(comp, "input", path, form_name, name, ctype, None, lambda v: v or None)


FIELDS: dict[str, Callable[..., None]] = {
    "Input": input_field,
    "TextArea": text_area,
    "Select": select,
    "DatePicker": date_picker,
    "Slider": slider,
    "CheckBoxGroup": check_box_group,
    "RadioGroup": radio_group,
    "SwitchGroup": switch_group,
    "Chips": chips,
    "OptionCards": chips,
}


def draw_field(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    """An input outside a FormControl, in a column of its own (see form_control)."""
    with gr.Column(key=ctx.key(path, "Column:field"), elem_classes=["oui-control"], min_width=0):
        FIELDS[el.type_name](ctx, el, path, form_name, None)


# ─── Buttons ─────────────────────────────────────────────────────────────────

_SIZES: dict[str, Literal["sm", "md", "lg"]] = {"extra-small": "sm", "small": "sm", "medium": "md", "large": "lg"}


def button(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    p = el.props
    label_text = text(p.get("label")) or text(p.get("name")) or "Button"
    if el.type_name == "IconButton":
        glyph = glyph_of(p.get("icon"))
        shown = f"{glyph} {label_text}".strip() if glyph and glyph != "•" else label_text
    else:
        shown = label_text
    variant: Literal["primary", "secondary", "stop"] = (
        "stop"
        if p.get("type") == "destructive"
        else "primary"
        if (p.get("variant") or "primary") == "primary"
        else "secondary"
    )
    btn = gr.Button(
        shown,
        variant=variant,
        size=_SIZES.get(text(p.get("size")), "md"),
        interactive=not ctx.streaming,
        elem_id=ctx.elem_id(el),
        elem_classes=["oui-btn"],
        key=ctx.key(path, "Button"),
    )
    action = p.get("action")
    ctx.on_click(
        btn,
        path,
        label_text,
        form_name,
        action,
        validate_form=form_name is not None and _needs_validation(action, p.get("variant")),
    )


def buttons(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    items = el.props.get("buttons") or []
    if el.props.get("direction") == "column":
        with gr.Column(key=ctx.key(path, "Column")):
            ctx.children(items, path, form_name)
    else:
        with gr.Row(key=ctx.key(path, "Row")):
            ctx.children(items, path, form_name)


def follow_ups(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    items = (
        [i for i in el.props.get("items") or [] if is_el(i, "FollowUpItem")]
        if el.type_name == "FollowUpBlock"
        else [el]
    )
    with gr.Row(elem_classes=["oui-followups"], key=ctx.key(path, "Row")):
        for item_path, item in ctx.paths(items, path):
            label_text = text(item.props.get("text"))
            btn = gr.Button(
                label_text,
                size="sm",
                variant="secondary",
                interactive=not ctx.streaming,
                key=ctx.key(item_path, "Button"),
            )
            ctx.on_click(btn, item_path, label_text, form_name, None)


# ─── Data display ────────────────────────────────────────────────────────────

_TAG_COLORS = {"neutral": "#9ca3af", "info": "#60a5fa", "success": "#4ade80", "warning": "#fbbf24", "danger": "#f87171"}


def tag_block(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    tags: list[tuple[str, str]]
    if el.type_name == "TagBlock":
        tags = [(text(t), "neutral") for t in el.props.get("tags") or [] if not is_nullish(t)]
    else:
        glyph = glyph_of(el.props.get("icon"), " ")
        variant = str(el.props.get("variant")) if el.props.get("variant") in _TAG_COLORS else "neutral"
        tags = [(glyph + text(el.props.get("text")), variant)]
    if not tags:
        return
    spans: list[tuple[str, str | float | None]] = []
    for n, (t, v) in enumerate(tags):
        if n:
            spans.append(("  ", None))
        spans.append((t, v))
    gr.HighlightedText(
        spans,
        color_map=_TAG_COLORS,
        show_legend=False,
        show_inline_category=False,
        combine_adjacent=False,
        show_label=False,
        container=False,
        interactive=False,
        elem_classes=["oui-tags"],
        key=ctx.key(path, "HighlightedText"),
    )


def list_block(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    items = [i for i in el.props.get("items") or [] if is_el(i, "ListItem")] if el.type_name == "ListBlock" else [el]
    numbered = el.props.get("variant") == "number"
    with gr.Column(key=ctx.key(path, "Column")):
        for n, (item_path, item) in enumerate(ctx.paths(items, path), 1):
            p = item.props
            img: dict[str, Any] = p.get("image") if isinstance(p.get("image"), dict) else {}
            url = safe_url(img.get("src"), image=True)
            lead = f"{n}. " if numbered else (f"![{text(img.get('alt')).replace(']', '')}](<{url}>) " if url else "")
            md = f"{lead}**{md_escape(p.get('title'))}**" + (
                f"  \n{md_escape(p.get('subtitle'))}" if p.get("subtitle") else ""
            )
            with gr.Row(equal_height=True, key=ctx.key(item_path, "Row")):
                gr.Markdown(md, key=ctx.key(item_path, "Markdown"))
                if p.get("action") is not None or p.get("actionLabel"):
                    label_text = text(p.get("actionLabel")) or text(p.get("title"))
                    btn = gr.Button(
                        label_text,
                        size="sm",
                        variant="secondary",
                        interactive=not ctx.streaming,
                        scale=0,
                        min_width=90,
                        key=ctx.key(item_path, "Button"),
                    )
                    ctx.on_click(btn, item_path, label_text, form_name, p.get("action"))


def _card_items(
    ctx: Ctx,
    el: Element,
    path: str,
    form_name: str | None,
    body: Callable[[Element, str], str],
    extra: Callable[[Element, str], None] | None = None,
) -> None:
    items = [i for i in el.props.get("items") or [] if is_el(i)]
    layout = "oui-carousel" if el.props.get("layout") == "carousel" else "oui-grid"
    action = el.props.get("action")
    with gr.Row(elem_classes=[layout], key=ctx.key(path, "Row")):
        for n, (item_path, item) in enumerate(ctx.paths(items, path)):
            with gr.Column(variant="panel", elem_classes=["oui-card"], min_width=200, key=ctx.key(item_path, "Column")):
                md = body(item, item_path)
                if md:
                    gr.Markdown(md, elem_classes=["oui-metric"], key=ctx.key(item_path, "Markdown"))
                if extra is not None:
                    extra(item, item_path)
                if action is not None:
                    title = _item_title(item) or f"Item {n + 1}"
                    btn = gr.Button(
                        "Open",
                        size="sm",
                        variant="secondary",
                        interactive=not ctx.streaming,
                        key=ctx.key(item_path, "Button:open"),
                    )
                    ctx.on_click(btn, item_path, title, form_name, _with_item_context(action, n, item))


def _item_title(item: Element) -> str:
    p = item.props
    for key in ("title", "top", "lhs", "header", "body"):
        v = p.get(key)
        if isinstance(v, str):
            return v
        if is_el(v):
            for k in ("title", "value", "alt"):
                if isinstance(v.props.get(k), str):
                    return str(v.props[k])
    return text(p.get("id"))


def _with_item_context(action: Any, index: int, item: Element) -> Any:
    """cardActionUtils.withItemContext: ToAssistant steps learn which card was clicked."""
    steps = plan_steps(action)
    if steps is None:
        return action
    ctx = {
        k: v
        for k, v in {"itemIndex": index, "itemId": item.props.get("id"), "itemTitle": _item_title(item)}.items()
        if v is not None
    }
    suffix = f"Selected item: {json.dumps(ctx, separators=(',', ':'))}"
    out = []
    for step in steps:
        if isinstance(step, dict) and step.get("type") == "continue_conversation":
            existing = step.get("context")
            before = existing if isinstance(existing, str) or existing is None else json.dumps(existing)
            out.append({**step, "context": suffix if before is None else f"{before}\n{suffix}"})
        else:
            out.append(step)
    from ..lang.values import ActionPlan

    return ActionPlan(out)


def snippet_cards(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    _card_items(
        ctx,
        el,
        path,
        form_name,
        lambda i, _: "  \n".join(x for x in (inline_md(i.props.get("lhs")), inline_md(i.props.get("rhs"))) if x),
    )


def overview_cards(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    _card_items(
        ctx,
        el,
        path,
        form_name,
        lambda i, _: "\n\n".join(x for x in (inline_md(i.props.get("top")), inline_md(i.props.get("bottom"))) if x),
    )


def context_cards(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    def body(i: Element, _: str) -> str:
        p = i.props
        url = safe_url(p.get("bgImageSrc"), image=True)
        img = f"![{text(p.get('bgImageAlt')).replace(']', '')}](<{url}>)\n\n" if url else ""
        title = inline_md(p.get("title")) if is_el(p.get("title")) else f"**{md_escape(p.get('title'))}**"
        return img + title + (f"\n\n{md_escape(p.get('body'))}" if p.get("body") else "")

    _card_items(ctx, el, path, form_name, body)


def composite_cards(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    def extra(i: Element, item_path: str) -> None:
        ctx.children(i.props.get("body"), f"{item_path}/body", form_name)
        raw_footer = i.props.get("footer")
        footer: dict[str, Any] = raw_footer if isinstance(raw_footer, dict) else {}
        with gr.Row(equal_height=True, key=ctx.key(item_path, "Row:footer")):
            price = inline_md(footer.get("price"))
            if price:
                gr.Markdown(price, elem_classes=["oui-metric"], key=ctx.key(item_path, "Markdown:price"))
            action_button = footer.get("button")
            if is_el(action_button, "Button"):
                button(ctx, action_button, f"{item_path}/button", form_name)

    _card_items(ctx, el, path, form_name, lambda i, _: inline_md(i.props.get("header")), extra)


def visual_cards(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    def body(i: Element, _: str) -> str:
        p = i.props
        url = safe_url(p.get("bgImageSrc"), image=True)
        img = f"![{text(p.get('bgImageAlt')).replace(']', '')}](<{url}>)\n\n" if url else ""
        return img + " ".join(x for x in (inline_md(p.get("tag")), inline_md(p.get("body"))) if x)

    _card_items(ctx, el, path, form_name, body)


def card_item(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    """A card item outside its block draws as a block of one."""
    block = {
        "SnippetCardItem": snippet_cards,
        "OverviewCardItem": overview_cards,
        "ContextCardItem": context_cards,
        "CompositeCardItem": composite_cards,
        "VisualCardItem": visual_cards,
    }[el.type_name]
    block(ctx, Element(el.type_name.replace("Item", "Block"), {"items": [el]}), path, form_name)


def section_block(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    accordion(
        ctx,
        Element(
            "SectionBlock", {"items": el.props.get("sections") or [], "isFoldable": el.props.get("isFoldable", True)}
        ),
        path,
        form_name,
        open_while_streaming=True,
    )


def section_item(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    accordion(ctx, Element("SectionBlock", {"items": [el], "isFoldable": False}), path, form_name)


def series_alone(ctx: Ctx, el: Element, path: str, form_name: str | None) -> None:
    """Chart parts outside a chart: shown as their data, so nothing the model wrote disappears."""
    if el.type_name == "Series":
        bar_chart(
            ctx,
            Element(
                "BarChart", {"labels": [str(i + 1) for i, _ in enumerate(el.props.get("values") or [])], "series": [el]}
            ),
            path,
            form_name,
        )
    elif el.type_name == "Slice":
        pie_chart(
            ctx,
            Element("PieChart", {"labels": [el.props.get("category")], "values": [el.props.get("value")]}),
            path,
            form_name,
        )
    elif el.type_name == "ScatterSeries":
        scatter_chart(ctx, Element("ScatterChart", {"datasets": [el]}), path, form_name)
    elif el.type_name == "Point":
        scatter_chart(
            ctx,
            Element("ScatterChart", {"datasets": [Element("ScatterSeries", {"name": "point", "points": [el]})]}),
            path,
            form_name,
        )
    elif el.type_name in ("SelectItem", "CheckBoxItem", "RadioItem", "SwitchItem", "ChipItem", "OptionCard", "Col"):
        gr.Markdown(
            md_escape(el.props.get("label") or el.props.get("title") or el.props.get("value")),
            key=ctx.key(path, "Markdown"),
        )


# The registry: every component name of the standard and chat libraries.
COMPONENTS: dict[str, Draw] = {
    # Layout
    "Stack": stack,
    "Tabs": tabs,
    "TabItem": tab_item,
    "Accordion": accordion,
    "AccordionItem": accordion_item,
    "Steps": steps,
    "StepsItem": steps_item,
    "Carousel": carousel,
    "Separator": separator,
    "Modal": modal,
    # Content
    "Card": card,
    "CardHeader": card_header,
    "TextContent": text_content,
    "MarkDownRenderer": markdown,
    "Callout": callout,
    "TextCallout": callout,
    "Image": image,
    "ImageBlock": image,
    "ImageGallery": image_gallery,
    "CodeBlock": code_block,
    "InlineHeader": inline_header,
    # Tables
    "Table": table,
    "Col": series_alone,
    "EditableTable": editable_table,
    # Charts
    "BarChart": bar_chart,
    "HorizontalBarChart": bar_chart,
    "LineChart": line_chart,
    "AreaChart": line_chart,
    "RadarChart": radar_chart,
    "Series": series_alone,
    "PieChart": pie_chart,
    "RadialChart": pie_chart,
    "SingleStackedBarChart": pie_chart,
    "Slice": series_alone,
    "ScatterChart": scatter_chart,
    "ScatterSeries": series_alone,
    "Point": series_alone,
    # Forms
    "Form": form,
    "FormControl": form_control,
    "Label": label,
    "Input": draw_field,
    "TextArea": draw_field,
    "Select": draw_field,
    "SelectItem": series_alone,
    "DatePicker": draw_field,
    "Slider": draw_field,
    "CheckBoxGroup": draw_field,
    "CheckBoxItem": series_alone,
    "RadioGroup": draw_field,
    "RadioItem": series_alone,
    "SwitchGroup": draw_field,
    "SwitchItem": series_alone,
    "Chips": draw_field,
    "ChipItem": series_alone,
    "OptionCards": draw_field,
    "OptionCard": series_alone,
    # Buttons
    "Button": button,
    "Buttons": buttons,
    "IconButton": button,
    # Data display
    "TagBlock": tag_block,
    "Tag": tag_block,
    "Icon": inline,
    "EntityList": entity_list,
    "ListBlock": list_block,
    "ListItem": list_block,
    # Card building blocks and card blocks
    "Text": inline,
    "BoldText": inline,
    "IconText": inline,
    "ImageText": inline,
    "ImageTextLarge": inline,
    "MetricIndicatorInline": inline,
    "MetricIndicatorWithStrikethrough": inline,
    "SnippetCardBlock": snippet_cards,
    "SnippetCardItem": card_item,
    "OverviewCardBlock": overview_cards,
    "OverviewCardItem": card_item,
    "ContextCardBlock": context_cards,
    "ContextCardItem": card_item,
    "CompositeCardBlock": composite_cards,
    "CompositeCardItem": card_item,
    "VisualCardBlock": visual_cards,
    "VisualCardItem": card_item,
    # Chat library
    "FollowUpBlock": follow_ups,
    "FollowUpItem": follow_ups,
    "SectionBlock": section_block,
    "SectionItem": section_item,
}
