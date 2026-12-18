# SPDX-License-Identifier: MIT
"""JavaScript value semantics that OpenUI Lang requires of every client.

The spec (language.md, section 3.1) pins string-to-number parsing, loose equality and number
formatting to ECMA-262, so a Python client reproduces them here instead of using Python's own
rules: ``float("inf")``, ``bool([])`` and ``str(1.0)`` all differ from JavaScript.

Values are the JSON data model (``None``, ``bool``, ``int``/``float``, ``str``, ``list``, ``dict``)
plus the runtime's own objects (elements, action plans), which behave like JavaScript objects.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from typing import Any, TypeGuard


class _Undefined:
    """JavaScript ``undefined``: a missing value, distinct from ``null`` (``None``)."""

    _instance: _Undefined | None = None

    def __new__(cls) -> _Undefined:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "UNDEFINED"

    def __bool__(self) -> bool:
        return False


UNDEFINED: Any = _Undefined()


def is_nullish(value: Any) -> bool:
    """``value == null`` in JavaScript: null or undefined."""
    return value is None or value is UNDEFINED


def is_number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def js_typeof(value: Any) -> str:
    if value is UNDEFINED:
        return "undefined"
    if value is None:
        return "object"
    if isinstance(value, bool):
        return "boolean"
    if is_number(value):
        return "number"
    if isinstance(value, str):
        return "string"
    return "object"


def js_truthy(value: Any) -> bool:
    """ECMAScript ToBoolean. Arrays and objects are truthy, unlike Python."""
    if value is None or value is UNDEFINED:
        return False
    if isinstance(value, bool):
        return value
    if is_number(value):
        return not (value == 0 or (isinstance(value, float) and math.isnan(value)))
    if isinstance(value, str):
        return value != ""
    return True


# ECMAScript WhiteSpace and LineTerminator code points, which StringToNumber trims.
_JS_SPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
    "\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
_DECIMAL = re.compile(r"[+-]?(?:(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|Infinity)\Z")
_RADIX = re.compile(r"0(?:([xX][0-9a-fA-F]+)|([oO][0-7]+)|([bB][01]+))\Z")


def js_trim(text: str) -> str:
    """``String.prototype.trim``: JavaScript whitespace, which differs from ``str.strip``."""
    return text.strip(_JS_SPACE)


def js_trim_end(text: str) -> str:
    return text.rstrip(_JS_SPACE)


def js_string_to_number(text: str) -> float:
    """ECMAScript StringToNumber: ``Number("  12 ")`` is 12, ``Number("")`` is 0, else NaN."""
    s = text.strip(_JS_SPACE)
    if s == "":
        return 0.0
    m = _RADIX.match(s)
    if m:
        if m.group(1):
            return float(int(m.group(1)[1:], 16))
        if m.group(2):
            return float(int(m.group(2)[1:], 8))
        return float(int(m.group(3)[1:], 2))
    if not _DECIMAL.match(s):
        return math.nan
    if s.endswith("Infinity"):
        return -math.inf if s.startswith("-") else math.inf
    try:
        return float(s)
    except (ValueError, OverflowError):
        return math.nan


def js_number(value: Any) -> float:
    """ECMAScript ``Number(value)`` for the data model (NaN where JavaScript gives NaN)."""
    if value is UNDEFINED:
        return math.nan
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if is_number(value):
        return float(value)
    if isinstance(value, str):
        return js_string_to_number(value)
    if isinstance(value, list):
        return js_string_to_number(js_to_string(value))
    return math.nan


_MAX_SAFE = 2**53


def js_num(x: float | int) -> float | int:
    """A JavaScript number as Python prefers it: integral values as ``int``.

    JavaScript has one number type, so ``Number("10")`` prints ``10``; Python would print
    ``10.0`` and hand tools a float. Integral values within the safe range become ``int``;
    larger integers become floats, so arithmetic overflows to Infinity as in JavaScript
    instead of growing without bound.
    """
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, int):
        if abs(x) < _MAX_SAFE:
            return x
        try:
            return float(x)
        except OverflowError:
            return math.inf if x > 0 else -math.inf
    if x.is_integer() and abs(x) < _MAX_SAFE:
        return int(x)
    return x


def js_pow10(places: float | int) -> float:
    """``Math.pow(10, places)`` without Python's OverflowError."""
    try:
        return math.pow(10, places)
    except OverflowError:
        return math.inf


def js_object(d: dict[str, Any]) -> dict[str, Any]:
    """JavaScript property order: array-index keys ascending first, then insertion order."""
    index_keys = [k for k in d if _is_index_key(k)]
    if not index_keys:
        return d
    out = {k: d[k] for k in sorted(index_keys, key=int)}
    out.update((k, v) for k, v in d.items() if not _is_index_key(k))
    return out


def _is_index_key(k: str) -> bool:
    return k.isdigit() and k.isascii() and (k == "0" or not k.startswith("0")) and int(k) < 2**32 - 1


def to_number(value: Any) -> float | int:
    """The spec's ``toNumber``: numbers as is, numeric strings parsed, ``true`` is 1, all else 0.

    NaN never appears (language.md, section 3.1).
    """
    if isinstance(value, bool):
        return 1 if value else 0
    if is_number(value):
        return value
    if isinstance(value, str):
        n = js_string_to_number(value)
        return 0 if math.isnan(n) else js_num(n)
    return 0


def js_number_to_string(x: float | int) -> str:
    """ECMAScript Number::toString(10): ``1.0`` is ``"1"``, ``1e21`` is ``"1e+21"``."""
    if isinstance(x, int) and not isinstance(x, bool):
        if abs(x) < 10**21:
            return str(x)
        x = float(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    # repr gives the shortest digits that round-trip, as V8 does. Read them as digits and n,
    # the position of the decimal point, then apply the ECMAScript layout rules.
    r = repr(abs(x))
    if "e" in r:
        mant, exp_s = r.split("e")
        digits = mant.replace(".", "").rstrip("0") or "0"
        n = int(exp_s) + 1
    else:
        ip, _, fp = r.partition(".")
        if fp == "0":
            fp = ""
        if ip != "0":
            digits = (ip + fp).rstrip("0")
            n = len(ip)
        else:
            zeros = len(fp) - len(fp.lstrip("0"))
            digits = fp[zeros:].rstrip("0")
            n = -zeros
    k = len(digits)
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * (-n) + digits
    e = n - 1
    es = f"+{e}" if e >= 0 else str(e)
    if k == 1:
        return sign + digits + "e" + es
    return sign + digits[0] + "." + digits[1:] + "e" + es


def js_to_string(value: Any) -> str:
    """ECMAScript ``String(value)``."""
    if value is UNDEFINED:
        return "undefined"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if is_number(value):
        return js_number_to_string(value)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ",".join("" if is_nullish(v) else js_to_string(v) for v in value)
    return "[object Object]"


def _is_object(value: Any) -> bool:
    return not (value is None or value is UNDEFINED or isinstance(value, (bool, int, float, str)))


def _to_primitive(value: Any) -> Any:
    if isinstance(value, list):
        return js_to_string(value)
    return "[object Object]"


def js_strict_eq(a: Any, b: Any) -> bool:
    """``a === b`` (objects by identity, NaN unequal to itself)."""
    if is_nullish(a) or is_nullish(b):
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if is_number(a) and is_number(b):
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if _is_object(a) and _is_object(b):
        return a is b
    return False


def js_same_value_zero(a: Any, b: Any) -> bool:
    """SameValueZero, as ``Array.prototype.includes`` uses it."""
    if (
        isinstance(a, float)
        and isinstance(b, float)
        and is_number(a)
        and is_number(b)
        and math.isnan(a)
        and math.isnan(b)
    ):
        return True
    return js_strict_eq(a, b)


def js_loose_eq(a: Any, b: Any) -> bool:
    """ECMAScript IsLooselyEqual (``==``): ``5 == "5"`` is true, ``null == 0`` is false."""
    if is_nullish(a) or is_nullish(b):
        return is_nullish(a) and is_nullish(b)
    if isinstance(a, bool):
        return js_loose_eq(1 if a else 0, b)
    if isinstance(b, bool):
        return js_loose_eq(a, 1 if b else 0)
    if is_number(a) and is_number(b):
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if is_number(a) and isinstance(b, str):
        return a == js_string_to_number(b)
    if isinstance(a, str) and is_number(b):
        return js_string_to_number(a) == b
    if _is_object(a) and _is_object(b):
        return a is b
    if _is_object(a):
        return js_loose_eq(_to_primitive(a), b)
    if _is_object(b):
        return js_loose_eq(a, _to_primitive(b))
    return False


def js_round(x: float | int) -> float | int:
    """``Math.round``: halves round toward positive infinity (``-2.5`` is ``-2``)."""
    if isinstance(x, int) and not isinstance(x, bool):
        return x
    if math.isnan(x) or math.isinf(x):
        return x
    floor = math.floor(x)
    return floor + 1 if x - floor >= 0.5 else floor


def js_parse_float(text: str) -> float:
    """``parseFloat``: the longest numeric prefix after leading whitespace, else NaN."""
    s = text.lstrip(_JS_SPACE)
    m = re.match(r"[+-]?(?:Infinity|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", s)
    if not m:
        return math.nan
    t = m.group(0)
    if t.endswith("Infinity"):
        return -math.inf if t.startswith("-") else math.inf
    return float(t)


def js_json_dumps(value: Any) -> str:
    """``JSON.stringify`` for the data model, with JavaScript number formatting."""
    if value is None or value is UNDEFINED:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if is_number(value):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return "null"
        return js_number_to_string(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(js_json_dumps(v) for v in value) + "]"
    if isinstance(value, dict):
        parts = [
            json.dumps(str(k), ensure_ascii=False) + ":" + js_json_dumps(v)
            for k, v in value.items()
            if v is not UNDEFINED
        ]
        return "{" + ",".join(parts) + "}"
    return "{}"


def stable_stringify(value: Any) -> str:
    """JSON with sorted keys at every level, as the query cache key uses (queryManager.ts)."""
    if value is UNDEFINED:
        return json.dumps("__undefined__")
    if isinstance(value, float):
        if math.isnan(value):
            return json.dumps("__NaN__")
        if math.isinf(value):
            return json.dumps("__Inf__" if value > 0 else "__-Inf__")
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(json.dumps(str(k), ensure_ascii=False) + ":" + stable_stringify(value[k]) for k in sorted(value))
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(stable_stringify(v) for v in value) + "]"
    if _is_object(value):
        return "{}"
    return js_json_dumps(value)


# ─── localeCompare ───────────────────────────────────────────────────────────
# ``@Sort`` compares strings with the runtime's locale collation (ECMAScript localeCompare with
# no arguments: ICU's root collation in Node). This key follows the Unicode Collation Algorithm
# levels for the common cases: punctuation and spaces sort before digits, digits before letters,
# letters compare without case or accents first ("a" < "B"), then accents, then lower before upper.


def _primary(ch: str) -> tuple[int, str]:
    base = unicodedata.normalize("NFD", ch)[0]
    if base.isalpha():
        return (2, base.casefold())
    if base.isdigit():
        return (1, str(unicodedata.digit(base, 0)))
    return (0, base)


def _collation_key(text: str) -> tuple[tuple[Any, ...], tuple[Any, ...], tuple[Any, ...]]:
    primary: list[tuple[int, str]] = []
    secondary: list[str] = []
    tertiary: list[int] = []
    for ch in text:
        decomposed = unicodedata.normalize("NFD", ch)
        if unicodedata.combining(decomposed[0]):
            secondary.append(decomposed)
            continue
        primary.append(_primary(ch))
        secondary.append(decomposed[1:])
        tertiary.append(1 if ch.isupper() else 0)
    return (tuple(primary), tuple(secondary), tuple(tertiary))


def locale_compare(a: str, b: str) -> int:
    ka, kb = _collation_key(a), _collation_key(b)
    if ka < kb:
        return -1
    if ka > kb:
        return 1
    return 0 if a == b else (-1 if a < b else 1)
