# SPDX-License-Identifier: MIT
"""AST nodes of OpenUI Lang expressions and statements.

Node classes compare by identity (``eq=False``): the materializer and the validator rely on
"same object means unchanged", as the reference implementation does with JavaScript objects.
Plain data from a model or a tool (dicts, lists) is never an AST node, so data cannot pose as code.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Literal, TypeGuard, Union

from .jsvalues import UNDEFINED


@dataclass(eq=False, slots=True)
class Comp:
    """A call: a component, a built-in, a library function, an action step, Query or Mutation."""

    name: str
    args: list[Node]
    mapped_props: dict[str, Node] | None = None
    fn: bool = False  # an @Name(...) call that is not a built-in or a built-in step
    component_id: str | None = None


@dataclass(eq=False, slots=True)
class Str:
    v: str


@dataclass(eq=False, slots=True)
class Num:
    v: float | int


@dataclass(eq=False, slots=True)
class Bool:
    v: bool


@dataclass(eq=False, slots=True)
class Null:
    pass


@dataclass(eq=False, slots=True)
class Arr:
    els: list[Node]


@dataclass(eq=False, slots=True)
class Obj:
    entries: list[tuple[str, Node]]


@dataclass(eq=False, slots=True)
class Ref:
    n: str


@dataclass(eq=False, slots=True)
class Ph:
    """A placeholder left where a reference could not be resolved."""

    n: str


@dataclass(eq=False, slots=True)
class StateRef:
    n: str  # includes the leading "$"


@dataclass(eq=False, slots=True)
class RuntimeRef:
    """A reference to a Query or Mutation statement, resolved to its result at runtime."""

    n: str
    ref_type: Literal["query", "mutation"]


@dataclass(eq=False, slots=True)
class BinOp:
    op: str
    left: Node
    right: Node


@dataclass(eq=False, slots=True)
class UnaryOp:
    op: str
    operand: Node


@dataclass(eq=False, slots=True)
class Ternary:
    cond: Node
    then: Node
    else_: Node


@dataclass(eq=False, slots=True)
class Member:
    obj: Node
    field: str


@dataclass(eq=False, slots=True)
class Index:
    obj: Node
    index: Node


@dataclass(eq=False, slots=True)
class Assign:
    """``$name = expression`` inside an expression: a two-way binding assignment."""

    target: str
    value: Node


Node = Union[
    Comp,
    Str,
    Num,
    Bool,
    Null,
    Arr,
    Obj,
    Ref,
    Ph,
    StateRef,
    RuntimeRef,
    BinOp,
    UnaryOp,
    Ternary,
    Member,
    Index,
    Assign,
]
NODE_TYPES = (
    Comp,
    Str,
    Num,
    Bool,
    Null,
    Arr,
    Obj,
    Ref,
    Ph,
    StateRef,
    RuntimeRef,
    BinOp,
    UnaryOp,
    Ternary,
    Member,
    Index,
    Assign,
)
RUNTIME_EXPR_TYPES = (StateRef, RuntimeRef, BinOp, UnaryOp, Ternary, Member, Index, Assign)


def is_node(value: Any) -> TypeGuard[Node]:
    return isinstance(value, NODE_TYPES)


def is_runtime_expr(value: Any) -> bool:
    return isinstance(value, RUNTIME_EXPR_TYPES)


def children(node: Node) -> Iterator[Node]:
    if isinstance(node, Comp):
        yield from node.args
        if node.mapped_props:
            yield from node.mapped_props.values()
    elif isinstance(node, Arr):
        yield from node.els
    elif isinstance(node, Obj):
        for _, v in node.entries:
            yield v
    elif isinstance(node, BinOp):
        yield node.left
        yield node.right
    elif isinstance(node, UnaryOp):
        yield node.operand
    elif isinstance(node, Ternary):
        yield node.cond
        yield node.then
        yield node.else_
    elif isinstance(node, Member):
        yield node.obj
    elif isinstance(node, Index):
        yield node.obj
        yield node.index
    elif isinstance(node, Assign):
        yield node.value


def walk(node: Node, visit: Callable[[Node], None]) -> None:
    """Visit every node, parents before children (iterative: deep programs do not overflow)."""
    stack: list[Node] = [node]
    while stack:
        current = stack.pop()
        visit(current)
        stack.extend(reversed(list(children(current))))


def to_literal(value: Any) -> Node:
    """A plain value as a literal AST node."""
    if value is None or value is UNDEFINED:
        return Null()
    if isinstance(value, bool):
        return Bool(value)
    if isinstance(value, (int, float)):
        return Num(value)
    if isinstance(value, str):
        return Str(value)
    if isinstance(value, list):
        return Arr([to_literal(v) for v in value])
    if isinstance(value, dict):
        return Obj([(str(k), to_literal(v)) for k, v in value.items()])
    return Null()


_NO_LITERAL = object()


def literal_value(node: Node) -> Any:
    """The plain value of a literal subtree, or ``_NO_LITERAL`` when it holds anything else."""
    if isinstance(node, (Str, Num, Bool)):
        return node.v
    if isinstance(node, Null):
        return None
    if isinstance(node, Arr):
        out: list[Any] = []
        for e in node.els:
            v = literal_value(e)
            if v is _NO_LITERAL:
                return _NO_LITERAL
            out.append(v)
        return out
    if isinstance(node, Obj):
        obj: dict[str, Any] = {}
        for k, e in node.entries:
            v = literal_value(e)
            if v is _NO_LITERAL:
                return _NO_LITERAL
            obj[k] = v
        return obj
    return _NO_LITERAL


NO_LITERAL = _NO_LITERAL


@dataclass(eq=False, slots=True)
class CallNode:
    callee: str
    args: list[Node]


@dataclass(eq=False, slots=True)
class Statement:
    """A typed statement: ``value``, ``state``, ``query`` or ``mutation`` (language.md, 2.1)."""

    kind: Literal["value", "state", "query", "mutation"]
    id: str
    expr: Node
    call: CallNode | None = None
    stamped: bool = False  # component calls in ``expr`` carry their ids

    @property
    def init(self) -> Node:
        return self.expr


__all__ = [
    "NO_LITERAL",
    "Arr",
    "Assign",
    "BinOp",
    "Bool",
    "CallNode",
    "Comp",
    "Index",
    "Member",
    "Node",
    "Null",
    "Num",
    "Obj",
    "Ph",
    "Ref",
    "RuntimeRef",
    "StateRef",
    "Statement",
    "Str",
    "Ternary",
    "UnaryOp",
    "children",
    "is_node",
    "is_runtime_expr",
    "literal_value",
    "to_literal",
    "walk",
]
