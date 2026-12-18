# SPDX-License-Identifier: MIT
"""Schema-aware lowering of parsed statements into an element tree, in one pass.

References are resolved, positional arguments are mapped to named props and validated, defaults
are applied, literals become plain values and runtime expressions stay AST for the evaluator.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from . import ast as A
from .builtins import RESERVED_CALLS, CallDef, ParamDef, is_reserved_call
from .jsvalues import UNDEFINED, js_object
from .validation import (
    INVALID,
    MaterializeCtx,
    params_signature,
    push_issue,
    resolve_invalid,
    validate_schema_value,
)
from .values import Element

R = TypeVar("R")


def call_defs(ctx: MaterializeCtx) -> dict[str, CallDef]:
    from .builtins import BUILTIN_CALLS

    return ctx.cat.call_defs if ctx.cat is not None else BUILTIN_CALLS


def contains_dynamic(v: Any) -> bool:
    if v is None or isinstance(v, (str, int, float, bool)):
        return False
    if A.is_node(v):
        return True
    if isinstance(v, list):
        return any(contains_dynamic(x) for x in v)
    if isinstance(v, Element):
        if v.has_dynamic_props is not None:
            return v.has_dynamic_props
        return any(contains_dynamic(x) for x in v.props.values())
    if isinstance(v, dict):
        if isinstance(v.get("steps"), list):
            return True  # a {steps: [...]} literal is evaluated, so data cannot pose as steps
        return any(contains_dynamic(x) for x in v.values())
    return False


def with_statement_id(el: Element, statement_id: str) -> Element:
    """Tag an element with its statement; one already tagged elsewhere is copied."""
    if el.statement_id is None or el.statement_id == statement_id:
        el.statement_id = statement_id
        return el
    return el.copy(statement_id=statement_id)


def with_statement(ctx: MaterializeCtx, statement_id: str, fn: Callable[[], R]) -> R:
    prev = ctx.current_statement_id
    ctx.current_statement_id = statement_id
    try:
        return fn()
    finally:
        ctx.current_statement_id = prev


def _resolve_ref(name: str, ctx: MaterializeCtx, mode: str) -> Any:
    if name in ctx.visited or name not in ctx.syms:
        ctx.unres.append(name)
        return A.Ph(name) if mode == "expr" else None
    target = ctx.syms[name]
    if ctx.unreached is not None:
        ctx.unreached.discard(name)
    if isinstance(target, A.Comp) and is_reserved_call(target.name):
        ref_type = "mutation" if target.name == RESERVED_CALLS["Mutation"] else "query"
        return A.RuntimeRef(name, ref_type)  # type: ignore[arg-type]
    key = f"{mode}:{name}"
    if ctx.memo is None:
        ctx.memo = {}
    if key in ctx.memo:
        return ctx.memo[key]
    ctx.visited.add(name)
    try:

        def run() -> Any:
            before = len(ctx.unres)
            value = materialize_value(target, ctx) if mode == "value" else materialize_expr(target, ctx)
            if mode == "value" and isinstance(value, Element):
                value = with_statement_id(value, name)
            if len(ctx.unres) == before:
                ctx.memo[key] = value  # type: ignore[index]
            return value

        return with_statement(ctx, name, run)
    finally:
        ctx.visited.discard(name)


def _is_runtime_call(name: str, ctx: MaterializeCtx) -> bool:
    return name in call_defs(ctx) or is_reserved_call(name)


def name_args(args: list[A.Node], params: list[ParamDef]) -> dict[str, A.Node]:
    return {params[i].name: args[i] for i in range(min(len(params), len(args)))}


def map_call_args(name: str, args: list[A.Node], d: CallDef, ctx: MaterializeCtx) -> dict[str, A.Node] | None:
    """Map and check a library function's or action's literal arguments at parse time."""
    params = d.params
    if len(args) > len(params):
        push_issue(ctx, name, "", {"code": "excess-args", "declared": len(params), "got": len(args)})
    mapped = name_args(args, params)
    invalid = False
    errors_before = len(ctx.errors)
    for p in params:
        arg = mapped.get(p.name)
        lit = A.literal_value(arg) if arg is not None else UNDEFINED
        if lit is A.NO_LITERAL:
            continue
        if lit is None or lit is UNDEFINED:
            if not p.required or p.default is not UNDEFINED:
                continue
            push_issue(
                ctx,
                name,
                f"/{p.name}",
                {
                    "code": "null-required" if arg is not None else "missing-required",
                    "signature": params_signature(name, params),
                },
            )
            invalid = True
            continue
        nxt = validate_schema_value(lit, p.schema, name, f"/{p.name}", ctx)
        if nxt is INVALID:
            nxt = resolve_invalid(p.required, p.default)
        if nxt is INVALID:
            invalid = True
        elif nxt is UNDEFINED:
            mapped.pop(p.name, None)
        elif nxt is not lit:
            mapped[p.name] = A.to_literal(nxt)
    # An action never runs with a value the model did not write.
    if d.kind == "action" and len(ctx.errors) > errors_before:
        invalid = True
    return None if invalid else mapped


def _materialize_call(node: A.Comp, ctx: MaterializeCtx, arg_fn: Callable[[A.Node], A.Node]) -> A.Node:
    args = [arg_fn(a) for a in node.args]
    d = call_defs(ctx).get(node.name)
    if d is None or d.lazy:
        return A.Comp(node.name, args, node.mapped_props, node.fn, node.component_id)
    mapped = name_args(args, d.params) if d.builtin else map_call_args(node.name, args, d, ctx)
    if mapped is not None:
        return A.Comp(node.name, args, mapped, node.fn, node.component_id)
    if d.kind == "action":
        return A.Comp("Action", [A.Arr([])])  # an invalid step is an empty plan
    return A.Null()


def _lazy_builtin(node: A.Comp, ctx: MaterializeCtx, scoped: frozenset[str]) -> A.Node | None:
    d = call_defs(ctx).get(node.name)
    if d is None or d.kind != "function" or not d.lazy or len(node.args) < 3:
        return None
    var_arg = node.args[1]
    var_name = var_arg.n if isinstance(var_arg, A.Ref) else var_arg.v if isinstance(var_arg, A.Str) else None
    if not var_name:
        return None
    inner = scoped | {var_name}
    args = [a if i == 1 else _expr(a, ctx, inner) for i, a in enumerate(node.args)]
    return A.Comp(node.name, args, node.mapped_props, node.fn, node.component_id)


def _expr(node: A.Node, ctx: MaterializeCtx, scoped: frozenset[str]) -> A.Node:
    if isinstance(node, A.Ref):
        return node if node.n in scoped else _resolve_ref(node.n, ctx, "expr")
    if isinstance(node, A.Ph):
        return node
    if isinstance(node, A.Comp):
        if node.fn and not _is_runtime_call(node.name, ctx):
            push_issue(ctx, node.name, "", {"code": "unknown-function"})
            return A.Null()
        lazy = _lazy_builtin(node, ctx, scoped)
        if lazy is not None:
            return lazy
        if _is_runtime_call(node.name, ctx):
            return _materialize_call(node, ctx, lambda a: _expr(a, ctx, scoped))
        args = [_expr(a, ctx, scoped) for a in node.args]
        params = ctx.cat.get(node.name) if ctx.cat is not None else None
        if params is not None:
            mapped = {params[i].name: args[i] for i in range(min(len(params), len(args)))}
            return A.Comp(node.name, args, mapped, node.fn, node.component_id)
        push_issue(
            ctx,
            node.name,
            "",
            {
                "code": "unknown-component",
                "available": list(ctx.cat.keys()) if ctx.cat is not None else None,
            },
        )
        return A.Comp(node.name, args, None, node.fn, node.component_id)
    if isinstance(node, A.Arr):
        return A.Arr([_expr(e, ctx, scoped) for e in node.els])
    if isinstance(node, A.Obj):
        return A.Obj([(k, _expr(v, ctx, scoped)) for k, v in node.entries])
    if isinstance(node, A.BinOp):
        return A.BinOp(node.op, _expr(node.left, ctx, scoped), _expr(node.right, ctx, scoped))
    if isinstance(node, A.UnaryOp):
        return A.UnaryOp(node.op, _expr(node.operand, ctx, scoped))
    if isinstance(node, A.Ternary):
        return A.Ternary(_expr(node.cond, ctx, scoped), _expr(node.then, ctx, scoped), _expr(node.else_, ctx, scoped))
    if isinstance(node, A.Member):
        return A.Member(_expr(node.obj, ctx, scoped), node.field)
    if isinstance(node, A.Index):
        return A.Index(_expr(node.obj, ctx, scoped), _expr(node.index, ctx, scoped))
    if isinstance(node, A.Assign):
        return A.Assign(node.target, _expr(node.value, ctx, scoped))
    return node


def materialize_expr(node: A.Node, ctx: MaterializeCtx) -> A.Node:
    return _expr(node, ctx, frozenset())


def materialize_value(node: A.Node, ctx: MaterializeCtx) -> Any:
    if isinstance(node, A.Ref):
        return _resolve_ref(node.n, ctx, "value")
    if isinstance(node, (A.Str, A.Num, A.Bool)):
        return node.v
    if isinstance(node, (A.Null, A.Ph)):
        return None
    if isinstance(node, A.Arr):
        items: list[Any] = []
        for e in node.els:
            if isinstance(e, A.Ph):
                continue
            value = materialize_value(e, ctx)
            if value is None and isinstance(e, (A.Comp, A.Ref)):
                continue  # dropped components and unresolved references leave no hole
            items.append(value)
        return items
    if isinstance(node, A.Obj):
        return js_object({k: materialize_value(v, ctx) for k, v in node.entries})
    if isinstance(node, A.Comp):
        return _materialize_component(node, ctx)
    if A.is_runtime_expr(node):
        return materialize_expr(node, ctx)
    return node


def _materialize_component(node: A.Comp, ctx: MaterializeCtx) -> Any:
    name, args = node.name, node.args
    if node.fn and not _is_runtime_call(name, ctx):
        push_issue(ctx, name, "", {"code": "unknown-function"})
        return None
    if is_reserved_call(name):
        push_issue(ctx, name, "", {"code": "inline-reserved"})
        return None
    if _is_runtime_call(name, ctx):
        lazy = _lazy_builtin(node, ctx, frozenset())
        if lazy is not None:
            return lazy
        return _materialize_call(node, ctx, lambda a: materialize_expr(a, ctx))
    params = ctx.cat.get(name) if ctx.cat is not None else None
    if params is None:
        push_issue(
            ctx,
            name,
            "",
            {
                "code": "unknown-component",
                "available": list(ctx.cat.keys()) if ctx.cat is not None else None,
            },
        )
        return None
    props: dict[str, Any] = {}
    drop = False
    for i in range(min(len(params), len(args))):
        param = params[i]
        value = materialize_value(args[i], ctx)
        props[param.name] = value
        if param.schema is None:
            continue
        nxt = validate_schema_value(value, param.schema, name, f"/{param.name}", ctx)
        if nxt is INVALID:
            nxt = resolve_invalid(param.required, param.default)
            if nxt is INVALID:
                drop = True
            elif nxt is UNDEFINED:
                props.pop(param.name, None)
        if nxt is not INVALID and nxt is not UNDEFINED:
            props[param.name] = nxt
    if len(args) > len(params):
        push_issue(ctx, name, "", {"code": "excess-args", "declared": len(params), "got": len(args)})
    missing = [p for p in params if p.required and (p.name not in props or props[p.name] is None)]
    if missing:
        still: list[ParamDef] = []
        for p in missing:
            if p.default is not UNDEFINED:
                props[p.name] = p.default
            else:
                still.append(p)
        if still:
            for p in still:
                push_issue(
                    ctx,
                    name,
                    f"/{p.name}",
                    {
                        "code": "null-required" if p.name in props else "missing-required",
                        "signature": params_signature(name, params),
                    },
                )
            return None
    if drop:
        return None
    dynamic = any(contains_dynamic(v) for v in props.values())
    return Element(name, props, ctx.partial, None, node.component_id, dynamic)
