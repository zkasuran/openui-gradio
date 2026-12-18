# SPDX-License-Identifier: MIT
"""Incremental editing: merge a model's patch into the current program (language.md, 7)."""

from __future__ import annotations

from dataclasses import dataclass

from . import ast as A
from .expressions import parse_expression
from .jsvalues import js_trim_end
from .lexer import tokenize
from .parser import strip_fences
from .statements import split


@dataclass
class _Stmt:
    id: str
    ast: A.Node
    raw: str


def _statements(text: str) -> list[_Stmt]:
    out = []
    for s in split(tokenize(text)):
        raw = text[s.start : s.end] if s.start is not None else ""
        out.append(_Stmt(s.id, parse_expression(s.tokens), js_trim_end(raw)))
    return out


def _refs(node: A.Node, out: set[str]) -> None:
    def visit(n: A.Node) -> None:
        if isinstance(n, (A.Ref, A.RuntimeRef)):
            out.add(n.n)

    A.walk(node, visit)


def _gc(order: list[str], merged: dict[str, str], asts: dict[str, A.Node], root_id: str) -> None:
    if root_id not in asts:
        return
    reachable = {root_id}
    queue = [root_id]
    while queue:
        sid = queue.pop()
        node = asts.get(sid)
        if node is None:
            continue
        refs: set[str] = set()
        _refs(node, refs)
        for r in refs:
            if r not in reachable and r in asts:
                reachable.add(r)
                queue.append(r)
    reachable.update(sid for sid in order if sid.startswith("$"))
    for i in range(len(order) - 1, -1, -1):
        if order[i] not in reachable:
            merged.pop(order[i], None)
            del order[i]


def merge_statements(existing: str, patch: str, root_id: str = "root") -> str:
    """Patch statements replace or add by name; ``name = null`` deletes; unreachable ones go."""
    current = _statements(existing)
    patched = _statements(strip_fences(patch))
    if not current:
        return "\n".join(s.raw for s in patched)
    if not patched:
        return existing
    merged: dict[str, str] = {}
    asts: dict[str, A.Node] = {}
    order: list[str] = []
    for s in current:
        if s.id not in merged:
            order.append(s.id)
        merged[s.id] = s.raw
        asts[s.id] = s.ast
    for s in patched:
        if isinstance(s.ast, A.Null):
            merged.pop(s.id, None)
            asts.pop(s.id, None)
            if s.id in order:
                order.remove(s.id)
            continue
        if s.id not in merged:
            order.append(s.id)
        merged[s.id] = s.raw
        asts[s.id] = s.ast
    _gc(order, merged, asts, root_id)
    return "\n".join(merged[sid] for sid in order if sid in merged)
