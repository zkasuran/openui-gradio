# SPDX-License-Identifier: MIT
"""Element tree back to OpenUI Lang source text (language.md, section 9.2)."""

from __future__ import annotations

import json
import re
from typing import Any

from . import ast as A
from .builtins import CallDef
from .jsvalues import js_number_to_string
from .schema import ParamMap
from .values import Element

_PRECEDENCE = {
    "||": 2,
    "&&": 3,
    "==": 4,
    "!=": 4,
    ">": 5,
    "<": 5,
    ">=": 5,
    "<=": 5,
    "+": 6,
    "-": 6,
    "*": 7,
    "/": 7,
    "%": 7,
}
_NAME = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def _str(v: str) -> str:
    return json.dumps(v, ensure_ascii=False)


def _num(v: Any) -> str:
    return js_number_to_string(v)


def serialize_node(node: A.Node, calls: dict[str, CallDef]) -> str:
    if isinstance(node, A.Str):
        return _str(node.v)
    if isinstance(node, A.Num):
        return _num(node.v)
    if isinstance(node, A.Bool):
        return "true" if node.v else "false"
    if isinstance(node, A.Null):
        return "null"
    if isinstance(node, (A.Ph, A.StateRef, A.RuntimeRef, A.Ref)):
        return node.n
    if isinstance(node, A.Arr):
        return "[" + ", ".join(serialize_node(e, calls) for e in node.els) + "]"
    if isinstance(node, A.Obj):
        return (
            "{"
            + ", ".join(f"{k if _NAME.match(k) else _str(k)}: {serialize_node(v, calls)}" for k, v in node.entries)
            + "}"
        )
    if isinstance(node, A.BinOp):
        prec = _PRECEDENCE.get(node.op, 0)
        return f"{_operand(node.left, prec, calls)} {node.op} {_operand(node.right, prec + 1, calls)}"
    if isinstance(node, A.UnaryOp):
        return f"{node.op}{_operand(node.operand, 8, calls)}"
    if isinstance(node, A.Ternary):
        return f"{_operand(node.cond, 2, calls)} ? {_operand(node.then, 2, calls)} : {_operand(node.else_, 2, calls)}"
    if isinstance(node, A.Member):
        return f"{_operand(node.obj, 9, calls)}.{node.field}"
    if isinstance(node, A.Index):
        return f"{_operand(node.obj, 9, calls)}[{serialize_node(node.index, calls)}]"
    if isinstance(node, A.Assign):
        return f"{node.target} = {serialize_node(node.value, calls)}"
    if isinstance(node, A.Comp):
        args = ", ".join(serialize_node(a, calls) for a in node.args)
        if node.name in calls and node.name != "Action":
            return f"@{node.name}({args})"
        return f"{node.name}({args})"
    return "null"


def _operand(node: A.Node, minimum: int, calls: dict[str, CallDef]) -> str:
    inner = serialize_node(node, calls)
    if isinstance(node, A.Ternary):
        prec = 1
    elif isinstance(node, A.BinOp):
        prec = _PRECEDENCE.get(node.op, 0)
    elif isinstance(node, A.UnaryOp):
        prec = 8
    else:
        prec = 10
    return f"({inner})" if prec < minimum else inner


class _Collector:
    def __init__(self) -> None:
        self.statements: list[tuple[str, str]] = []
        self.registered: set[str] = set()

    def register(self, sid: str, text: str) -> None:
        if sid in self.registered:
            return
        self.registered.add(sid)
        self.statements.append((sid, text))


def _value(value: Any, pm: ParamMap, col: _Collector) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _str(value)
    if isinstance(value, (int, float)):
        return _num(value)
    if isinstance(value, Element):
        if value.statement_id:
            if value.statement_id not in col.registered:
                expr = _element(value, pm, col)
                col.register(value.statement_id, f"{value.statement_id} = {expr}")
            return value.statement_id
        return _element(value, pm, col)
    if A.is_node(value):
        return serialize_node(value, pm.call_defs)
    if isinstance(value, list):
        return "[" + ", ".join(_value(v, pm, col) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {_value(v, pm, col)}" for k, v in value.items()) + "}"
    return "null"


def _element(node: Element, pm: ParamMap, col: _Collector) -> str:
    params = pm.get(node.type_name)
    if params is not None:
        args = [_value(node.props.get(p.name), pm, col) for p in params]
        while args and args[-1] == "null":
            p = params[len(args) - 1]
            if p.required:
                break
            args.pop()
        return f"{node.type_name}({', '.join(args)})"
    return f"{node.type_name}({', '.join(_value(v, pm, col) for v in node.props.values())})"


def to_openui(root: Element, pm: ParamMap, state_declarations: dict[str, Any] | None = None) -> str:
    """Serialize a tree: the entry first, then named components children first, then state."""
    col = _Collector()
    expr = _element(root, pm, col)
    root_id = root.statement_id or "root"
    lines = [f"{root_id} = {expr}"]
    lines += [text for sid, text in col.statements if sid != root_id]
    for name, value in (state_declarations or {}).items():
        if value is not None:
            lines.append(f"{name} = {_value(value, pm, col)}")
    return "\n".join(lines)
