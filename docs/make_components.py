# SPDX-License-Identifier: MIT
"""Write docs/components.md: each OpenUI component and the Gradio components that draw it.

The table is measured, not written by hand: every gallery program is drawn, and each OpenUI
component's drawer is watched for the Gradio blocks it creates itself.

    python docs/make_components.py
"""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import gradio as gr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openui_gradio import Render  # noqa: E402
from openui_gradio.gallery import GALLERY  # noqa: E402
from openui_gradio.gradio import draw  # noqa: E402
from openui_gradio.gradio.session import RenderSession  # noqa: E402
from openui_gradio.libraries import chat_library, standard_library  # noqa: E402

LIBS = {"standard": standard_library(), "chat": chat_library()}
used: dict[str, set[str]] = defaultdict(set)
stack: list[tuple[str, set[int]]] = []


def watch(name: str, fn: Callable[..., None]) -> Callable[..., None]:
    def wrapped(*args: Any) -> None:
        blocks = gr.context.Context.root_block.blocks if gr.context.Context.root_block else {}
        before = set(blocks)
        stack.append((name, set()))
        try:
            fn(*args)
        finally:
            _, children = stack.pop()
            made = set(blocks) - before - children
            used[name].update(type(blocks[i]).__name__ for i in made)
            if stack:
                stack[-1][1].update(set(blocks) - before)

    return wrapped


# The gallery's Modal starts closed: draw it open once more to see what it is made of.
OPEN_MODAL = '$open = true\nroot = Stack([Modal("Invite", $open, [TextContent("Name")])])'
draw.COMPONENTS.update({k: watch(k, v) for k, v in draw.COMPONENTS.items()})
draw.FIELDS.update({k: watch(k, v) for k, v in draw.FIELDS.items()})  # inputs inside a FormControl
for program, library in [(e.program.strip(), e.library) for e in GALLERY] + [(OPEN_MODAL, "standard")]:
    lib = LIBS[library]
    with gr.Blocks():
        view = Render(lib)
        session = RenderSession(lib)
        view.show(session, program)
        view.draw(session)

groups = [(g["name"], g["components"]) for g in LIBS["standard"].spec["componentGroups"]]
chat_only = sorted(set(LIBS["chat"].spec["components"]) - set(LIBS["standard"].spec["components"]))
groups.append(("Chat library", ["Card", *chat_only]))
lines = [
    "# Components",
    "",
    "Every component of `openuiLibrary` (82) and `openuiChatLibrary` (84, 86 names in all) and the",
    "Gradio components that draw it, measured by `docs/make_components.py` over the gallery programs.",
    "Parts drawn inside their parent (a `Series` in its chart) list the parent's components.",
    "",
]
seen: set[str] = set()
for group, names in groups:
    lines += [f"## {group}", "", "| OpenUI | Gradio |", "|---|---|"]
    for name in names:
        label = f"`{name}` (chat)" if group == "Chat library" and name == "Card" else f"`{name}`"
        kinds = ", ".join(f"`gr.{k}`" for k in sorted(used.get(name, ()))) or "drawn by its parent"
        lines.append(f"| {label} | {kinds} |")
        seen.add(name)
    lines.append("")
missing = set(draw.COMPONENTS) - seen
assert not missing, missing
(ROOT / "docs" / "components.md").write_text("\n".join(lines), encoding="utf-8")
print(f"docs/components.md: {len(seen)} components")
