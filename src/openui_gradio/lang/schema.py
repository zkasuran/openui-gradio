# SPDX-License-Identifier: MIT
"""Compile a library's JSON Schema into positional parameter lists (prompt.md, section 2.3)."""

from __future__ import annotations

import re
from typing import Any

from .builtins import ACTION_DEF_NAMES, BUILTIN_CALLS, CallDef, ParamDef
from .validation import schema_default

_ZOD_RECURSIVE = re.compile(r"^__schema\d+$")


class ParamMap(dict[str, list[ParamDef]]):
    """Component name to its params in positional order, plus the call registry."""

    def __init__(self) -> None:
        super().__init__()
        self.call_defs: dict[str, CallDef] = dict(BUILTIN_CALLS)


def _inline_refs(node: Any, defs: dict[str, Any], inlining: frozenset[str] = frozenset()) -> Any:
    """Inline data ``$ref``s (action shapes, named prop types) so they validate as inline schemas."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            if ref not in defs or ref in inlining:
                return node
            body = _inline_refs(defs[ref], defs, inlining | {ref})
            beside = {k: v for k, v in node.items() if k != "$ref"}
            return {**body, **beside} if isinstance(body, dict) else body
        changed = False
        out: dict[str, Any] = {}
        for k, v in node.items():
            nv = _inline_refs(v, defs, inlining)
            changed = changed or nv is not v
            out[k] = nv
        return out if changed else node
    if isinstance(node, list):
        items = [_inline_refs(v, defs, inlining) for v in node]
        return items if any(a is not b for a, b in zip(items, node, strict=True)) else node
    return node


def _params(definition: dict[str, Any], defs: dict[str, Any]) -> list[ParamDef]:
    props = definition.get("properties") or {}
    required = definition.get("required") or []
    out = []
    for key, prop in props.items():
        schema = _inline_refs(prop, defs) if defs else prop
        out.append(ParamDef(key, key in required, schema_default(schema), schema))
    return out


def compile_schema(schema: dict[str, Any]) -> ParamMap:
    pm = ParamMap()
    props = schema.get("properties")
    components = set(props) if isinstance(props, dict) else None
    actions = schema.get("actions") or {}
    action_names = set(ACTION_DEF_NAMES) | set(actions)
    defs: dict[str, Any] = {}
    all_defs = schema.get("$defs") or {}
    for name, body in all_defs.items():
        if _ZOD_RECURSIVE.match(name):
            continue
        is_data = (name not in components) if components is not None else name in action_names
        if is_data:
            defs[f"#/$defs/{name}"] = body
    for name, definition in all_defs.items():
        if components is not None:
            if name not in components:
                continue
        elif f"#/$defs/{name}" in defs:
            continue
        pm[name] = _params(definition, defs)
    for name, fn in (schema.get("functions") or {}).items():
        pm.call_defs[name] = CallDef("function", _params(fn.get("params") or {}, defs))
    for name, act in actions.items():
        pm.call_defs[name] = CallDef("action", _params(act.get("params") or {}, defs))
    return pm
