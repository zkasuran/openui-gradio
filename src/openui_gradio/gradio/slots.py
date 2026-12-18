# SPDX-License-Identifier: MIT
"""Stable child positions for every container a render draws.

Gradio 6.34 mounts the children of a layout with an unkeyed list: when a re-render inserts, removes or
changes the type of a child, the component instance at that position keeps its old type for one tick
while it receives the new child's props. A Markdown then gets a plotly figure, a BarPlot gets a string,
a CheckboxGroup gets a boolean, and the page logs an error.

``stabilize`` runs after a render has built its block tree and gives each container a fixed slot list:

- a child keeps the slot it was first seen in, so the type at every position never changes;
- a child that is gone this frame leaves a hidden placeholder of the same type in its slot;
- a new child gets a new slot at the end, and a CSS ``order`` class puts it where the program says.

Slots live in the session and only grow during an answer, bounded by the distinct children it shows.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

from gradio.blocks import Block, BlockContext
from gradio.context import get_render_context, set_render_context

MAX_ORDER = 400  # CSS order classes oui-o-0 to oui-o-399; later children share the last one
Key = Any  # a Gradio key: an int, a str or a tuple of them
Slot = tuple[Key, type]


def stabilize(container: BlockContext, layouts: MutableMapping[Key, list[Slot]]) -> None:
    """Reorder ``container``'s subtree into its stable slots, adding placeholders where needed."""
    kids: list[Block] = list(container.children)
    for child in kids:
        if isinstance(child, BlockContext):
            stabilize(child, layouts)
    if container.key is None:
        return
    slots = layouts.setdefault(container.key, [])
    where = {key: n for n, (key, _) in enumerate(slots)}
    placed: dict[int, tuple[int, Block]] = {}
    anonymous = 0
    for position, child in enumerate(kids):
        key: Key = child.key
        if key is None:  # not drawn by us (none today): track it by type and order
            key = ("anonymous", type(child).__name__, anonymous)
            anonymous += 1
        n = where.get(key)
        if n is None or slots[n][1] is not type(child) or n in placed:
            n = len(slots)
            slots.append((key, type(child)))
            where[key] = n
        placed[n] = (position, child)
    children: list[Block] = []
    for n, (_, kind) in enumerate(slots):
        if n in placed:
            position, child = placed[n]
            _order(child, position)
            children.append(child)
        else:
            children.append(_placeholder(kind, (container.key, "slot", n), container))
    container.children = children


def _order(block: Block, position: int) -> None:
    classes = block.elem_classes
    listed = [classes] if isinstance(classes, str) else list(classes or [])
    listed.append(f"oui-o-{min(position, MAX_ORDER - 1)}")
    block.elem_classes = listed


def _placeholder(kind: type, key: Key, parent: BlockContext) -> Block:
    """A hidden block of ``kind`` that holds a slot: the instance there never sees another type."""
    previous = get_render_context()
    set_render_context(parent)
    try:
        try:
            block: Any = kind(key=key, visible=False, render=False)
        except TypeError:  # gr.Form takes no visible argument: a Form with no visible child hides itself
            block = kind(key=key, render=False)
        block.visible = False
        block.render()
    finally:
        set_render_context(previous)
    parent.children.remove(block)  # render() appended it; the caller places it
    return block  # type: ignore[no-any-return]


def order_css() -> str:
    return " ".join(f".oui-o-{n}{{order:{n}}}" for n in range(MAX_ORDER))


__all__ = ["MAX_ORDER", "order_css", "stabilize"]
