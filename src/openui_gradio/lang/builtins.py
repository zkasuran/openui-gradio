# SPDX-License-Identifier: MIT
"""Built-in functions, action steps and reserved calls (language.md, sections 1.3, 3.4 and 6.3)."""

from __future__ import annotations

import functools
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from .jsvalues import (
    UNDEFINED,
    is_nullish,
    is_number,
    js_loose_eq,
    js_num,
    js_pow10,
    js_round,
    js_string_to_number,
    js_to_string,
    locale_compare,
    to_number,
)


@dataclass(slots=True)
class ParamDef:
    name: str
    required: bool = False
    default: Any = UNDEFINED  # UNDEFINED when the schema has no default
    schema: Any = None


@dataclass(slots=True)
class CallDef:
    kind: Literal["function", "action"]
    params: list[ParamDef] = field(default_factory=list)
    builtin: bool = False
    lazy: bool = False


def resolve_field(obj: Any, path: str) -> Any:
    """A field by dot path (``"customer.name"``), UNDEFINED when absent."""
    if not path or is_nullish(obj):
        return UNDEFINED
    cur = obj
    for part in path.split(".") if "." in path else [path]:
        if is_nullish(cur):
            return UNDEFINED
        cur = js_get(cur, part)
    return cur


def utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def js_get(obj: Any, key: str) -> Any:
    """``obj[key]`` for the data model, UNDEFINED where JavaScript gives undefined."""
    if isinstance(obj, dict):
        return obj.get(key, UNDEFINED)
    if isinstance(obj, list):
        if key == "length":
            return len(obj)
        if key.isdigit() and (key == "0" or not key.startswith("0")):
            i = int(key)
            return obj[i] if i < len(obj) else UNDEFINED
        return UNDEFINED
    if isinstance(obj, str):
        if key == "length":
            return utf16_len(obj)
        if key.isdigit() and (key == "0" or not key.startswith("0")):
            i = int(key)
            return obj[i] if i < len(obj) else UNDEFINED
        return UNDEFINED
    return UNDEFINED


def _sum(arr: list[Any]) -> float | int:
    total: float | int = 0
    for v in arr:
        total = js_num(total + to_number(v))
    return total


def _elementwise(value: Any, fn: Callable[[float | int], float | int]) -> Any:
    if isinstance(value, list):
        return [_elementwise(v, fn) for v in value]
    return js_num(fn(to_number(value)))


def _arg(args: dict[str, Any], name: str) -> Any:
    v = args.get(name, UNDEFINED)
    return None if v is UNDEFINED else v


def _count(a: dict[str, Any]) -> Any:
    arr = _arg(a, "array")
    return len(arr) if isinstance(arr, list) else 0


def _first(a: dict[str, Any]) -> Any:
    arr = _arg(a, "array")
    return arr[0] if isinstance(arr, list) and arr and arr[0] is not UNDEFINED else None


def _last(a: dict[str, Any]) -> Any:
    arr = _arg(a, "array")
    return arr[-1] if isinstance(arr, list) and arr and arr[-1] is not UNDEFINED else None


def _sum_fn(a: dict[str, Any]) -> Any:
    nums = _arg(a, "numbers")
    return js_num(_sum(nums)) if isinstance(nums, list) else 0


def _avg(a: dict[str, Any]) -> Any:
    nums = _arg(a, "numbers")
    return js_num(_sum(nums) / len(nums)) if isinstance(nums, list) and nums else 0


def _min(a: dict[str, Any]) -> Any:
    nums = _arg(a, "numbers")
    if not (isinstance(nums, list) and nums):
        return 0
    acc = to_number(nums[0])
    for b in nums:
        acc = min(acc, to_number(b))
    return acc


def _max(a: dict[str, Any]) -> Any:
    nums = _arg(a, "numbers")
    if not (isinstance(nums, list) and nums):
        return 0
    acc = to_number(nums[0])
    for b in nums:
        acc = max(acc, to_number(b))
    return acc


def _numeric(v: Any) -> bool:
    if is_number(v):
        return True
    return isinstance(v, str) and v != "" and not math.isnan(js_string_to_number(v))


def _sort(a: dict[str, Any]) -> Any:
    arr = a.get("array", UNDEFINED)
    if not isinstance(arr, list):
        return arr  # a non-array is returned unchanged, undefined included
    fld = js_to_string(_arg(a, "field") if _arg(a, "field") is not None else "")
    desc = js_to_string(_arg(a, "direction") if _arg(a, "direction") is not None else "asc") == "desc"

    def cmp(x: Any, y: Any) -> int:
        av = resolve_field(x, fld) if fld else x
        bv = resolve_field(y, fld) if fld else y
        if _numeric(av) and _numeric(bv):
            diff = to_number(av) - to_number(bv)
            res = (diff > 0) - (diff < 0)
        else:
            res = locale_compare(js_to_string("" if is_nullish(av) else av), js_to_string("" if is_nullish(bv) else bv))
        return -res if desc else res

    return sorted(arr, key=functools.cmp_to_key(cmp))  # sorted() is stable, like Array#sort


def _filter(a: dict[str, Any]) -> Any:
    arr = _arg(a, "array")
    if not isinstance(arr, list):
        return []
    fld = js_to_string(_arg(a, "field") if _arg(a, "field") is not None else "")
    op = js_to_string(_arg(a, "operator") if _arg(a, "operator") is not None else "==")
    value = a.get("value", UNDEFINED)

    def keep(item: Any) -> bool:
        v = resolve_field(item, fld) if fld else item
        if op == "==":
            return js_loose_eq(v, value)
        if op == "!=":
            return not js_loose_eq(v, value)
        if op == ">":
            return to_number(v) > to_number(value)
        if op == "<":
            return to_number(v) < to_number(value)
        if op == ">=":
            return to_number(v) >= to_number(value)
        if op == "<=":
            return to_number(v) <= to_number(value)
        if op == "contains":
            left = js_to_string("" if is_nullish(v) else v)
            right = js_to_string("" if is_nullish(value) else value)
            return right in left
        return False

    return [item for item in arr if keep(item)]


def _round(a: dict[str, Any]) -> Any:
    d = _arg(a, "decimals")
    places = to_number(d) if d is not None else 0
    factor = js_pow10(places)

    def rnd(n: float | int) -> float | int:
        if factor == 0 or math.isinf(factor):
            return math.nan  # Math.round(n * Infinity) / Infinity and x / 0 are NaN in JavaScript
        return js_round(n * factor) / factor

    return _elementwise(_arg(a, "number"), rnd)


def _abs(a: dict[str, Any]) -> Any:
    return _elementwise(_arg(a, "number"), abs)


def _floor(a: dict[str, Any]) -> Any:
    return _elementwise(_arg(a, "number"), lambda n: math.floor(n) if math.isfinite(n) else n)


def _ceil(a: dict[str, Any]) -> Any:
    return _elementwise(_arg(a, "number"), lambda n: math.ceil(n) if math.isfinite(n) else n)


@dataclass(slots=True)
class Builtin:
    name: str
    description: str
    params: list[str]
    fn: Callable[[dict[str, Any]], Any] | None
    signature: str
    lazy: bool = False


BUILTINS: dict[str, Builtin] = {
    b.name: b
    for b in [
        Builtin("Count", "Returns array length", ["array"], _count, "@Count(array: any[]) → number"),
        Builtin("First", "Returns first element of array", ["array"], _first, "@First(array: any[]) → any"),
        Builtin("Last", "Returns last element of array", ["array"], _last, "@Last(array: any[]) → any"),
        Builtin("Sum", "Sum of numeric array", ["numbers"], _sum_fn, "@Sum(numbers: number[]) → number"),
        Builtin("Avg", "Average of numeric array", ["numbers"], _avg, "@Avg(numbers: number[]) → number"),
        Builtin("Min", "Minimum value in array", ["numbers"], _min, "@Min(numbers: number[]) → number"),
        Builtin("Max", "Maximum value in array", ["numbers"], _max, "@Max(numbers: number[]) → number"),
        Builtin(
            "Sort",
            'Sort array by field. Direction: "asc" (default) or "desc"',
            ["array", "field", "direction"],
            _sort,
            '@Sort(array: any[], field: string, direction?: "asc" | "desc") → any[]',
        ),
        Builtin(
            "Filter",
            "Filter array by field value",
            ["array", "field", "operator", "value"],
            _filter,
            '@Filter(array: any[], field: string, operator: "==" | "!=" | ">" | "<" | ">=" | "<=" | "contains", value: any) → any[]',  # noqa: E501
        ),
        Builtin(
            "Round",
            "Round to N decimal places (default 0)",
            ["number", "decimals"],
            _round,
            "@Round(number: number | number[], decimals?: number) → number | number[]",
        ),
        Builtin("Abs", "Absolute value", ["number"], _abs, "@Abs(number: number | number[]) → number | number[]"),
        Builtin(
            "Floor",
            "Round down to nearest integer",
            ["number"],
            _floor,
            "@Floor(number: number | number[]) → number | number[]",
        ),
        Builtin(
            "Ceil",
            "Round up to nearest integer",
            ["number"],
            _ceil,
            "@Ceil(number: number | number[]) → number | number[]",
        ),
        Builtin(
            "Each",
            "Evaluate template for each element. varName is the loop variable — use it ONLY inside "
            "the template expression (inline). Do NOT create a separate statement for the template.",
            ["array", "varName", "template"],
            None,
            "@Each(array: any[], varName: string, template: any) → any[]",
            lazy=True,
        ),
    ]
}

# Parser-level step names and the runtime step types they become.
ACTION_STEPS = {
    "Run": "run",
    "ToAssistant": "continue_conversation",
    "OpenUrl": "open_url",
    "Set": "set",
    "Reset": "reset",
}
STEP_PARAMS = {
    "Run": ["ref"],
    "ToAssistant": ["message", "context"],
    "OpenUrl": ["url"],
    "Set": ["variable", "value"],
    "Reset": ["variable"],
}
LAZY_STEPS = {"Run", "Set", "Reset"}
# Action $defs every library has; a prop restricted to some actions names these.
ACTION_DEF_NAMES = ("ActionExpression", "OpenUrl", "ToAssistant")


def _call_defs() -> dict[str, CallDef]:
    defs: dict[str, CallDef] = {}
    for b in BUILTINS.values():
        defs[b.name] = CallDef("function", [ParamDef(p) for p in b.params], builtin=True, lazy=b.lazy)
    for name, params in STEP_PARAMS.items():
        defs[name] = CallDef("action", [ParamDef(p) for p in params], builtin=True, lazy=name in LAZY_STEPS)
    defs["Action"] = CallDef("action", [ParamDef("steps", required=True)], builtin=True, lazy=True)
    return defs


BUILTIN_CALLS: dict[str, CallDef] = _call_defs()
RESERVED_CALLS = {"Query": "Query", "Mutation": "Mutation"}


def is_builtin(name: str) -> bool:
    """A built-in function, a built-in step, or ``Action`` (never a component)."""
    return name in BUILTIN_CALLS


def is_step(name: str, actions: dict[str, Any] | None = None) -> bool:
    d = BUILTIN_CALLS.get(name)
    if d is not None and d.kind == "action":
        return True
    return bool(actions) and name in actions  # type: ignore[operator]


def is_reserved_call(name: str) -> bool:
    return name in RESERVED_CALLS
