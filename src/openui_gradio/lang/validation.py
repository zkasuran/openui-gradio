# SPDX-License-Identifier: MIT
"""Prop validation against the library's JSON Schema (language.md, sections 8.2 to 8.4).

Every violation is reported, then one rule applies at each edge: a schema default replaces the
value; an invalid required prop invalidates its parent; an invalid optional prop or array item is
removed. Values are never mutated: a cleaned copy is returned when something changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from . import ast as A
from .builtins import ParamDef
from .jsvalues import UNDEFINED, is_nullish, js_json_dumps, js_same_value_zero, js_typeof

if TYPE_CHECKING:
    from .schema import ParamMap

INVALID: Any = object()  # a value that failed validation and has no fallback


@dataclass(slots=True)
class ValidationError:
    code: str
    component: str
    path: str
    message: str
    statement_id: str | None = None
    severity: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": self.code,
            "component": self.component,
            "path": self.path,
            "message": self.message,
        }
        if self.statement_id is not None:
            out["statementId"] = self.statement_id
        if self.severity is not None:
            out["severity"] = self.severity
        return out


@dataclass
class MaterializeCtx:
    syms: dict[str, A.Node]
    cat: ParamMap | None
    errors: list[ValidationError] = field(default_factory=list)
    unres: list[str] = field(default_factory=list)
    visited: set[str] = field(default_factory=set)
    partial: bool = False
    current_statement_id: str | None = None
    unreached: set[str] | None = None
    memo: dict[str, Any] | None = None


def js_type(value: Any) -> str:
    return "array" if isinstance(value, list) else js_typeof(value)


def ref_name(s: dict[str, Any]) -> str | None:
    ref = s.get("$ref")
    return ref.split("/")[-1] if isinstance(ref, str) else None


def is_composite(s: dict[str, Any]) -> bool:
    return "$ref" in s or "anyOf" in s or "oneOf" in s or "allOf" in s


def scalar_info(s: dict[str, Any]) -> tuple[str | None, list[Any] | None]:
    """(expected scalar type, allowed literal values) of a schema leaf."""
    if isinstance(s.get("enum"), list):
        return None, s["enum"]
    if "const" in s:
        return None, [s["const"]]
    t = s.get("type")
    if t == "string":
        return "string", None
    if t in ("number", "integer"):
        return "number", None
    if t == "boolean":
        return "boolean", None
    return None, None


def schema_default(prop: Any) -> Any:
    if not isinstance(prop, dict):
        return UNDEFINED
    return prop.get("default", UNDEFINED)


def type_from_schema(prop: Any) -> str | None:
    if not isinstance(prop, dict):
        return None
    ref = ref_name(prop)
    if ref:
        return ref
    expected, enum = scalar_info(prop)
    if enum is not None:
        return "|".join(js_json_dumps(v) for v in enum)
    if expected:
        return expected
    t = prop.get("type")
    return t if isinstance(t, str) else None


def params_signature(component: str, params: list[ParamDef]) -> str:
    """``Header(title*: string, variant: "a"|"b")``: the hint an error carries (* is required)."""
    parts = []
    for p in params:
        t = type_from_schema(p.schema)
        marked = f"{p.name}*" if p.required else p.name
        parts.append(f"{marked}: {t}" if t else marked)
    return f"{component}({', '.join(parts)})"


def _message(component: str, path: str, issue: dict[str, Any]) -> str:
    code = issue["code"]
    if code == "type-mismatch":
        return f'field "{path}" expects {issue["expected"]} but got {issue["actual"]}'
    if code == "missing-required":
        sig = issue.get("signature")
        return f'missing required field "{path}"' + (f" — signature: {sig}" if sig else "")
    if code == "null-required":
        sig = issue.get("signature")
        return f'required field "{path}" cannot be null' + (f" — signature: {sig}" if sig else "")
    if code == "unknown-component":
        avail = issue.get("available") or []
        tail = f". Available components: {', '.join(avail)}" if avail else ""
        return f'Unknown component "{component}" — not found in catalog or builtins{tail}'
    if code == "inline-reserved":
        return f"{component}() must be declared as a top-level statement, not used inline as a value"
    if code == "excess-args":
        d, g = issue["declared"], issue["got"]
        return f"{component} takes {d} arg(s), got {g} ({g - d} excess dropped)"
    if code == "unknown-function":
        return f'Unknown function "@{component}": not a built-in or action step. The call evaluates to null'
    if code == "query-cycle":
        return (
            f"Queries {', '.join(issue['cycle'])} read each other's results, so none of them can "
            "run first. They do not run"
        )
    if code == "no-root":
        reason = issue.get("reason")
        if reason == "not-component":
            return "root does not evaluate to a component"
        if reason == "fallback":
            return f"No root statement. Rendering the first statement that calls the root component {component}"
        if component:
            return f"No root statement, and no statement calls the root component {component}"
        return "No root statement"
    return str(code)


def push_issue(ctx: MaterializeCtx, component: str, path: str, issue: dict[str, Any]) -> None:
    fallback = issue["code"] == "no-root" and issue.get("reason") == "fallback"
    ctx.errors.append(
        ValidationError(
            code=issue["code"],
            component=component,
            path=path,
            message=_message(component, path, issue),
            statement_id=ctx.current_statement_id,
            severity="warning" if fallback else None,
        )
    )


def resolve_invalid(required: bool, default: Any) -> Any:
    """Invalid value: its default, else INVALID when required, else UNDEFINED (removed)."""
    if default is not UNDEFINED:
        return default
    return INVALID if required else UNDEFINED


def _check_mismatch(value: Any, expected: str | None, enum: list[Any] | None) -> tuple[str, str] | None:
    actual = js_typeof(value)
    if enum is not None:
        if actual not in ("string", "number", "boolean"):
            return None
        if any(js_same_value_zero(e, value) for e in enum):
            return None
        return (
            "one of [" + ", ".join(js_json_dumps(e) for e in enum) + "]",
            js_json_dumps(value),
        )
    if expected and expected != actual:
        return expected, js_type(value)
    return None


def _element_position(el: Any, s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx) -> bool:
    if is_composite(s):
        return False
    if isinstance(s.get("type"), str) or isinstance(s.get("enum"), list) or "const" in s:
        push_issue(
            ctx,
            component,
            path,
            {
                "code": "type-mismatch",
                "expected": s["type"] if isinstance(s.get("type"), str) else "a literal value",
                "actual": f'component "{el.type_name}"',
            },
        )
        return True
    return False


def _slot_ref_names(s: dict[str, Any]) -> list[str | None]:
    options = s.get("anyOf") or s.get("oneOf") or [s]
    return [ref_name(o) if isinstance(o, dict) else None for o in options]


def _only_component_slot(s: dict[str, Any], ctx: MaterializeCtx) -> bool:
    names = _slot_ref_names(s)
    return bool(names) and all(n is not None and ctx.cat is not None and n in ctx.cat for n in names)


def _validate_object(value: Any, s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx) -> Any:
    if not isinstance(value, dict):
        push_issue(ctx, component, path, {"code": "type-mismatch", "expected": "object", "actual": js_type(value)})
        return INVALID
    obj = value
    out: dict[str, Any] | None = None
    raw_props, raw_required = s.get("properties"), s.get("required")
    props: dict[str, Any] = raw_props if isinstance(raw_props, dict) else {}
    required: list[Any] = raw_required if isinstance(raw_required, list) else []
    invalid = False
    if not ctx.partial:
        for key in required:
            present = key in obj
            if not present or is_nullish(obj[key]):
                fb = schema_default(props.get(key))
                if fb is not UNDEFINED:
                    if out is None:
                        out = dict(obj)
                    out[key] = fb
                    continue
                push_issue(
                    ctx,
                    component,
                    f"{path}/{key}",
                    {
                        "code": "null-required" if present else "missing-required",
                    },
                )
                invalid = True
    for key, sub in props.items():
        if key not in obj:
            continue
        nxt = validate_schema_value(obj[key], sub, component, f"{path}/{key}", ctx)
        if nxt is INVALID:
            nxt = resolve_invalid(key in required, schema_default(sub))
            if nxt is INVALID:
                invalid = True
                continue
        if nxt is obj[key]:
            continue
        if out is None:
            out = dict(obj)
        if nxt is UNDEFINED:
            out.pop(key, None)
        else:
            out[key] = nxt
    if invalid:
        return INVALID
    return out if out is not None else obj


def _validate_array(value: Any, s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx) -> Any:
    if not isinstance(value, list):
        push_issue(ctx, component, path, {"code": "type-mismatch", "expected": "array", "actual": js_type(value)})
        return INVALID
    items = s.get("items")
    if not isinstance(items, dict):
        return value
    out: list[Any] | None = None
    for i, item in enumerate(value):
        nxt = validate_schema_value(item, items, component, f"{path}/{i}", ctx)
        if nxt is not item and out is None:
            out = value[:i]
        if out is not None and nxt is not INVALID:
            out.append(nxt)
    return out if out is not None else value


def _validate_leaf(value: Any, s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx) -> bool:
    expected, enum = scalar_info(s)
    if expected is None and enum is None:
        return False
    if enum is not None and ctx.partial:
        return False  # a partial literal may still complete toward a member
    mismatch = _check_mismatch(value, expected, enum)
    if mismatch:
        push_issue(ctx, component, path, {"code": "type-mismatch", "expected": mismatch[0], "actual": mismatch[1]})
        return True
    return False


def validate_schema_value(value: Any, schema: Any, component: str, path: str, ctx: MaterializeCtx) -> Any:
    """Check a materialized value against a schema fragment; the value, a cleaned copy or INVALID."""
    from .values import Element  # local import: values imports this module's types

    if not isinstance(schema, dict):
        return value
    s = schema
    if is_nullish(value):
        return value
    if A.is_node(value):
        return value
    if isinstance(value, Element):
        return INVALID if _element_position(value, s, component, path, ctx) else value
    if is_composite(s):
        if not _only_component_slot(s, ctx):
            return value
        actual = "array" if isinstance(value, list) else "plain object" if isinstance(value, dict) else js_typeof(value)
        push_issue(
            ctx,
            component,
            path,
            {
                "code": "type-mismatch",
                "expected": " | ".join(str(n) for n in _slot_ref_names(s)),
                "actual": actual,
            },
        )
        return INVALID
    t = s.get("type")
    if t == "object":
        return _validate_object(value, s, component, path, ctx)
    if t == "array":
        return _validate_array(value, s, component, path, ctx)
    return INVALID if _validate_leaf(value, s, component, path, ctx) else value
