# SPDX-License-Identifier: MIT
"""Evaluation of expressions and element props (language.md, sections 3, 5 and 6)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from . import ast as A
from .builtins import ACTION_STEPS, BUILTIN_CALLS, BUILTINS, ParamDef, is_step, js_get
from .jsvalues import (
    UNDEFINED,
    is_nullish,
    js_loose_eq,
    js_num,
    js_object,
    js_to_string,
    js_truthy,
    to_number,
)
from .materialize import name_args
from .validation import INVALID, MaterializeCtx, schema_default, validate_schema_value
from .values import ActionPlan, CustomStep, Element, ReactiveAssign, filter_plan, own_steps, plan_steps


@dataclass(slots=True)
class RuntimeFunction:
    """A library function as the evaluator runs it: its JSON Schema params and returns, and fn."""

    params: dict[str, Any]
    fn: Callable[[dict[str, Any]], Any]
    returns: dict[str, Any] | None = None
    description: str = ""


@dataclass
class EvaluationContext:
    get_state: Callable[[str], Any]
    resolve_ref: Callable[[str], Any]
    extra_scope: dict[str, Any] | None = None
    functions: dict[str, RuntimeFunction] | None = None
    actions: dict[str, dict[str, Any]] | None = None
    report_error: Callable[[str], None] | None = None


@dataclass
class SchemaContext:
    """Which props of each component are two-way bindable (``$binding<...>`` in its signature)."""

    bindable: dict[str, set[str]] = field(default_factory=dict)

    def is_bindable(self, component: str, prop: str) -> bool:
        return prop in self.bindable.get(component, ())


def _state(ctx: EvaluationContext, name: str) -> Any:
    """``extraScope[name] ?? getState(name)``: undefined stays undefined, as in the reference."""
    if ctx.extra_scope is not None and not is_nullish(ctx.extra_scope.get(name)):
        return ctx.extra_scope[name]
    return ctx.get_state(name)


def evaluate(node: A.Node, ctx: EvaluationContext, sctx: SchemaContext | None = None) -> Any:
    if isinstance(node, (A.Str, A.Num, A.Bool)):
        return node.v
    if isinstance(node, (A.Null, A.Ph)):
        return None
    if isinstance(node, A.StateRef):
        return _state(ctx, node.n)
    if isinstance(node, (A.Ref, A.RuntimeRef)):
        return ctx.resolve_ref(node.n)
    if isinstance(node, A.Arr):
        return [evaluate(e, ctx) for e in node.els]
    if isinstance(node, A.Obj):
        return js_object({k: evaluate(v, ctx) for k, v in node.entries})
    if isinstance(node, A.Comp):
        return _evaluate_comp(node, ctx, sctx)
    if isinstance(node, A.BinOp):
        return _binop(node, ctx)
    if isinstance(node, A.UnaryOp):
        if node.op == "!":
            return not js_truthy(evaluate(node.operand, ctx))
        if node.op == "-":
            return js_num(-to_number(evaluate(node.operand, ctx)))
        return None
    if isinstance(node, A.Ternary):
        cond = evaluate(node.cond, ctx)
        return evaluate(node.then, ctx) if js_truthy(cond) else evaluate(node.else_, ctx)
    if isinstance(node, A.Member):
        obj = evaluate(node.obj, ctx)
        if is_nullish(obj):
            return None
        if isinstance(obj, list):
            if node.field == "length":
                return len(obj)
            out = []
            for item in obj:
                v = js_get(item, node.field) if not is_nullish(item) else UNDEFINED
                out.append(None if is_nullish(v) else v)
            return out
        if isinstance(obj, Element):
            return None  # a component instance acts like an object without fields (language.md 3.1)
        return js_get(obj, node.field)  # undefined when absent, as obj[field] is
    if isinstance(node, A.Index):
        obj = evaluate(node.obj, ctx)
        idx = evaluate(node.index, ctx)
        if is_nullish(obj) or is_nullish(idx):
            return None
        if isinstance(obj, list):
            n = to_number(idx)
            if isinstance(n, float) and not n.is_integer():
                return UNDEFINED
            i = int(n)
            return obj[i] if 0 <= i < len(obj) else UNDEFINED
        if isinstance(obj, Element):
            return None
        return js_get(obj, js_to_string(idx))
    if isinstance(node, A.Assign):
        return ReactiveAssign(node.target, node.value)
    return None


def _binop(node: A.BinOp, ctx: EvaluationContext) -> Any:
    result = _binop_raw(node, ctx)
    if isinstance(result, (int, float)) and not isinstance(result, bool):
        return js_num(result)
    return result


def _binop_raw(node: A.BinOp, ctx: EvaluationContext) -> Any:
    op = node.op
    if op == "&&":
        left = evaluate(node.left, ctx)
        return evaluate(node.right, ctx) if js_truthy(left) else left
    if op == "||":
        left = evaluate(node.left, ctx)
        return left if js_truthy(left) else evaluate(node.right, ctx)
    left = evaluate(node.left, ctx)
    right = evaluate(node.right, ctx)
    if op == "+":
        if isinstance(left, str) or isinstance(right, str):
            return js_to_string("" if is_nullish(left) else left) + js_to_string("" if is_nullish(right) else right)
        return to_number(left) + to_number(right)
    if op == "-":
        return to_number(left) - to_number(right)
    if op == "*":
        return js_num(to_number(left)) * js_num(to_number(right))
    if op == "/":
        r = to_number(right)
        if r == 0:
            return 0
        try:
            return to_number(left) / r
        except OverflowError:  # int / int beyond the float range
            return js_num(to_number(left)) / js_num(r)
    if op == "%":
        r = to_number(right)
        if r == 0:
            return 0
        lf = to_number(left)
        if isinstance(lf, int) and isinstance(r, int):
            return int(math.fmod(lf, r))
        if math.isinf(lf) or math.isnan(lf) or math.isnan(r):
            return math.nan  # Infinity % x is NaN in JavaScript; Python's fmod raises
        return math.fmod(lf, r)
    if op == "==":
        return js_loose_eq(left, right)
    if op == "!=":
        return not js_loose_eq(left, right)
    if op == ">":
        return to_number(left) > to_number(right)
    if op == "<":
        return to_number(left) < to_number(right)
    if op == ">=":
        return to_number(left) >= to_number(right)
    if op == "<=":
        return to_number(left) <= to_number(right)
    return None


def _evaluate_comp(node: A.Comp, ctx: EvaluationContext, sctx: SchemaContext | None) -> Any:
    builtin = BUILTINS.get(node.name)
    if builtin is not None:
        if builtin.lazy:
            return _evaluate_each(node.args, ctx, sctx)
        assert builtin.fn is not None
        return builtin.fn(_evaluate_args(node, ctx))
    if is_step(node.name):
        return _evaluate_action_call(node, ctx)
    fns = ctx.functions
    if fns and node.name in fns:
        return _call_function(node.name, fns[node.name], node, ctx)
    acts = ctx.actions
    if acts and node.name in acts:
        d = acts[node.name]
        params = d.get("params") or {}
        args = _call_args(node, ctx, params)
        if _misses_required(args, params):
            return ActionPlan([])
        checked = _check_value(args, params, node.name, "", ctx, strict=True)
        if checked is INVALID:
            return ActionPlan([])
        step = CustomStep(type="custom_action", name=node.name, params=checked)
        return ActionPlan([step])
    if node.mapped_props is not None:
        props: dict[str, Any] = {}
        for key, val in node.mapped_props.items():
            if isinstance(val, A.StateRef) and sctx is not None and sctx.is_bindable(node.name, key):
                props[key] = ReactiveAssign(val.n, A.StateRef("$value"))
            elif isinstance(val, A.StateRef):
                if sctx is not None:
                    got = ctx.get_state(val.n)
                    props[key] = None if got is UNDEFINED else got
                else:
                    props[key] = val
            else:
                props[key] = evaluate(val, ctx, sctx)
        el = Element(node.name, props, False, None, node.component_id, True)
        if sctx is not None:
            for key, val in list(props.items()):
                if isinstance(val, Element):
                    props[key] = _evaluate_element_inline(val, ctx, sctx)
                elif isinstance(val, list):
                    props[key] = [_evaluate_element_inline(v, ctx, sctx) if isinstance(v, Element) else v for v in val]
        return el
    return None


def _evaluate_args(node: A.Comp, ctx: EvaluationContext, params: list[ParamDef] | None = None) -> dict[str, Any]:
    if params is None:
        d = BUILTIN_CALLS.get(node.name)
        params = d.params if d is not None else []
    named = node.mapped_props if node.mapped_props is not None else name_args(node.args, params)
    return {k: evaluate(v, ctx) for k, v in named.items()}


def _call_args(node: A.Comp, ctx: EvaluationContext, params: dict[str, Any]) -> dict[str, Any]:
    names = list((params.get("properties") or {}).keys())
    args = _evaluate_args(node, ctx, [ParamDef(n) for n in names])
    required = params.get("required") or []
    return {k: v for k, v in args.items() if not (v is None and k not in required)}


def _check_value(value: Any, schema: Any, name: str, path: str, ctx: EvaluationContext, strict: bool = False) -> Any:
    mctx = MaterializeCtx(syms={}, cat=None, partial=False)
    checked = validate_schema_value(value, schema, name, path, mctx)
    for e in mctx.errors:
        if ctx.report_error is not None:
            ctx.report_error(f"@{name}: {e.message}")
    if strict and mctx.errors:
        return INVALID
    return checked


def _misses_required(args: dict[str, Any], params: dict[str, Any]) -> bool:
    props = params.get("properties") or {}
    return any(
        is_nullish(args.get(k)) and schema_default(props.get(k)) is UNDEFINED for k in params.get("required") or []
    )


def _call_function(name: str, d: RuntimeFunction, node: A.Comp, ctx: EvaluationContext) -> Any:
    raw = _call_args(node, ctx, d.params)
    if _misses_required(raw, d.params):
        return None
    args = _check_value(raw, d.params, name, "", ctx)
    if args is INVALID:
        return None
    try:
        result = d.fn(args)
    except Exception as e:  # a library function must never crash the page
        if ctx.report_error is not None:
            ctx.report_error(f"@{name} threw: {e}")
        return None
    if not d.returns:
        return result
    checked = _check_value(result, d.returns, name, "/returns", ctx)
    return None if checked is INVALID or is_nullish(checked) else checked


def is_action_plan(value: Any) -> bool:
    return plan_steps(value) is not None


def _flatten(values: list[Any]) -> ActionPlan:
    steps: list[dict[str, Any]] = []
    for v in values:
        inner = plan_steps(v)
        if inner is not None:
            steps.extend(inner)
        elif isinstance(v, dict) and "type" in v:
            steps.append(v)
    return own_steps(ActionPlan(steps))


def _evaluate_action_call(node: A.Comp, ctx: EvaluationContext) -> ActionPlan:
    name, args = node.name, node.args
    if name == "Action":
        lst = evaluate(args[0], ctx) if args else []
        return _flatten(lst if isinstance(lst, list) else [])
    if name == "ToAssistant":
        a = _evaluate_args(node, ctx)
        msg = a.get("message")
        context = a.get("context", UNDEFINED)
        step: dict[str, Any] = {
            "type": ACTION_STEPS["ToAssistant"],
            "message": js_to_string("" if is_nullish(msg) else msg),
        }
        if not is_nullish(context):
            step["context"] = context
        return ActionPlan([step])
    if name == "OpenUrl":
        url = _evaluate_args(node, ctx).get("url")
        return ActionPlan([{"type": ACTION_STEPS["OpenUrl"], "url": js_to_string("" if is_nullish(url) else url)}])
    lazy = _lazy_step(name, args)
    return ActionPlan([lazy] if lazy is not None else [])


def _lazy_step(name: str, args: list[A.Node]) -> dict[str, Any] | None:
    if name == "Run":
        ref = args[0] if args else None
        if not isinstance(ref, A.RuntimeRef):
            return None
        return {"type": "run", "statementId": ref.n, "refType": ref.ref_type}
    if name == "Set":
        if len(args) < 2 or not isinstance(args[0], A.StateRef):
            return None
        return {"type": "set", "target": args[0].n, "valueAST": args[1]}
    if name == "Reset":
        targets = [a.n for a in args if isinstance(a, A.StateRef)]
        if not targets:
            return None
        return {"type": "reset", "targets": targets}
    return None


def _substitute(node: A.Node, var: str, value: Any) -> A.Node:
    """Replace the loop variable with its element, so deferred steps capture it (language.md 3.5)."""
    if isinstance(node, A.Ref):
        return A.to_literal(value) if node.n == var else node
    if isinstance(node, A.Member):
        sub = _substitute(node.obj, var, value)
        if isinstance(sub, A.Obj):
            for k, v in sub.entries:
                if k == node.field:
                    return v
        return A.Member(sub, node.field)
    if isinstance(node, A.Index):
        return A.Index(_substitute(node.obj, var, value), _substitute(node.index, var, value))
    if isinstance(node, A.BinOp):
        return A.BinOp(node.op, _substitute(node.left, var, value), _substitute(node.right, var, value))
    if isinstance(node, A.UnaryOp):
        return A.UnaryOp(node.op, _substitute(node.operand, var, value))
    if isinstance(node, A.Ternary):
        return A.Ternary(
            _substitute(node.cond, var, value), _substitute(node.then, var, value), _substitute(node.else_, var, value)
        )
    if isinstance(node, A.Arr):
        return A.Arr([_substitute(e, var, value) for e in node.els])
    if isinstance(node, A.Obj):
        return A.Obj([(k, _substitute(v, var, value)) for k, v in node.entries])
    if isinstance(node, A.Comp):
        mapped = (
            {k: _substitute(v, var, value) for k, v in node.mapped_props.items()}
            if node.mapped_props is not None
            else None
        )
        return A.Comp(node.name, [_substitute(a, var, value) for a in node.args], mapped, node.fn, node.component_id)
    if isinstance(node, A.Assign):
        return A.Assign(node.target, _substitute(node.value, var, value))
    return node


def _evaluate_each(args: list[A.Node], ctx: EvaluationContext, sctx: SchemaContext | None) -> Any:
    if len(args) < 3:
        return []
    arr = evaluate(args[0], ctx)
    if not isinstance(arr, list):
        return []
    var_arg = args[1]
    var = var_arg.n if isinstance(var_arg, A.Ref) else var_arg.v if isinstance(var_arg, A.Str) else None
    if not var:
        return []
    template = args[2]
    out = []
    for item in arr:
        substituted = _substitute(template, var, item)
        parent_resolve = ctx.resolve_ref

        def resolve(name: str, _item: Any = item, _parent: Callable[[str], Any] = parent_resolve) -> Any:
            return _item if name == var else _parent(name)

        child = replace(ctx, resolve_ref=resolve)
        result = evaluate(substituted, child, sctx)
        if sctx is not None and isinstance(result, Element):
            result = _evaluate_element_inline(result, child, sctx)
        out.append(result)
    return out


# ─── Prop evaluation (evaluate-prop.ts, evaluate-tree.ts) ────────────────────


def _eval_prop(
    value: Any,
    ctx: EvaluationContext,
    sctx: SchemaContext,
    bindable: bool,
    recurse_element: Callable[[Element], Element],
) -> Any:
    return filter_plan(_eval_prop_value(value, ctx, sctx, bindable, recurse_element))


def _eval_prop_value(
    value: Any,
    ctx: EvaluationContext,
    sctx: SchemaContext,
    bindable: bool,
    recurse_element: Callable[[Element], Element],
) -> Any:
    if is_nullish(value) or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, ReactiveAssign):
        if bindable:
            return value
        v = ctx.get_state(value.target)
        return None if is_nullish(v) else v
    if A.is_node(value):
        if isinstance(value, A.StateRef) and bindable:
            return ReactiveAssign(value.n, A.StateRef("$value"))
        result = evaluate(value, ctx, sctx)
        if isinstance(result, Element):
            return recurse_element(result)
        if isinstance(result, list):
            return [recurse_element(i) if isinstance(i, Element) else i for i in result]
        if isinstance(result, ReactiveAssign) and not bindable:
            v = ctx.get_state(result.target)
            return None if is_nullish(v) else v
        return result
    if isinstance(value, list):
        return [_eval_prop(v, ctx, sctx, bindable, recurse_element) for v in value]
    if isinstance(value, Element):
        return recurse_element(value)
    if plan_steps(value) is not None:
        return value
    if isinstance(value, dict):
        if any(not (is_nullish(v) or isinstance(v, (str, int, float, bool))) for v in value.values()):
            return {k: _eval_prop(v, ctx, sctx, bindable, recurse_element) for k, v in value.items()}
        return value
    return value


def _evaluate_element_inline(el: Element, ctx: EvaluationContext, sctx: SchemaContext) -> Element:
    if el.has_dynamic_props is False:
        return el
    props = {
        k: _eval_prop(v, ctx, sctx, sctx.is_bindable(el.type_name, k), lambda e: _evaluate_element_inline(e, ctx, sctx))
        for k, v in el.props.items()
    }
    return el.copy(props=props)


@dataclass
class RuntimeErrorInfo:
    code: str
    message: str
    statement_id: str | None = None
    component: str | None = None
    hint: str | None = None
    source: str = "runtime"

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"source": self.source, "code": self.code, "message": self.message}
        if self.statement_id is not None:
            out["statementId"] = self.statement_id
        if self.component is not None:
            out["component"] = self.component
        if self.hint is not None:
            out["hint"] = self.hint
        return out


def evaluate_element_props(
    el: Element, ctx: EvaluationContext, sctx: SchemaContext, errors: list[RuntimeErrorInfo] | None = None
) -> Element:
    """Resolve every prop of an element tree to concrete values (bindings stay deferred)."""
    if el.has_dynamic_props is False:
        return el
    out: dict[str, Any] = {}
    for key, value in el.props.items():

        def report(msg: str, _key: str = key) -> None:
            if errors is not None:
                errors.append(
                    RuntimeErrorInfo(
                        "runtime-error",
                        f'Evaluating prop "{_key}" on {el.type_name} failed: {msg}',
                        el.statement_id,
                        el.type_name,
                        f'Check the expression used for prop "{_key}"',
                    )
                )

        pctx = replace(ctx, report_error=report) if (ctx.functions or ctx.actions) else ctx
        try:
            out[key] = _eval_prop(
                value,
                pctx,
                sctx,
                sctx.is_bindable(el.type_name, key),
                lambda e: evaluate_element_props(e, ctx, sctx, errors),
            )
        except Exception as e:  # a prop that throws becomes its raw value, and is reported
            out[key] = value
            report(str(e))
    return el.copy(props=out)


def evaluate_root(
    root: Element | None,
    root_expression: A.Node | None,
    ctx: EvaluationContext,
    sctx: SchemaContext,
    errors: list[RuntimeErrorInfo] | None = None,
) -> Element | None:
    if root is not None:
        return evaluate_element_props(root, ctx, sctx, errors)
    if root_expression is None:
        return None
    value = evaluate(root_expression, ctx, sctx)
    if isinstance(value, Element):
        return evaluate_element_props(value, ctx, sctx, errors)
    if errors is not None:
        errors.append(RuntimeErrorInfo("no-root", "root does not evaluate to a component", "root"))
    return None
