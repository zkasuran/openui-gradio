# SPDX-License-Identifier: MIT
"""Input validation rules (language.md, section 5.4)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from .builtins import utf16_len
from .jsvalues import is_number, js_number, js_number_to_string, js_parse_float, js_to_string

_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_NUMERIC_RULES = {"min", "max", "minLength", "maxLength"}


@dataclass(slots=True)
class Rule:
    type: str
    arg: Any = None


def parse_structured_rules(rules: Any) -> list[Rule]:
    """``{ required: true, minLength: 5 }`` to rules; false and null values are skipped."""
    if not isinstance(rules, dict):
        return []
    out = []
    for key, val in rules.items():
        if val is False or val is None:
            continue
        out.append(Rule(key) if val is True else Rule(key, val))
    return out


def parse_rules(rules: Any) -> list[Rule]:
    """The legacy list form: ``["required", "minLength:3"]``."""
    if not isinstance(rules, list):
        return []
    out = []
    for r in rules:
        if not isinstance(r, str):
            continue
        if ":" not in r:
            out.append(Rule(r))
            continue
        t, raw = r.split(":", 1)
        n = js_number(raw)
        out.append(Rule(t, n if t in _NUMERIC_RULES and not math.isnan(n) else raw))
    return out


def _is_empty(value: Any) -> bool:
    if value is None or (value == "" and isinstance(value, str)):
        return True
    if isinstance(value, list) and not value:
        return True
    if isinstance(value, dict) and "value" in value:
        return _is_empty(value["value"])
    return isinstance(value, dict) and not value


def _valid_url(value: str) -> bool:
    # WHATWG URL parsing needs a scheme; special schemes need a host.
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*$", parts.scheme or ""):
        return False
    if parts.scheme.lower() in ("http", "https", "ws", "wss", "ftp"):
        return bool(parts.netloc)
    return True


def _num(value: Any) -> float:
    return float(value) if is_number(value) else js_parse_float(js_to_string(value))


def _check(rule: Rule, value: Any) -> str | None:
    t, arg = rule.type, rule.arg
    if t == "required":
        if _is_empty(value):
            return "This field is required"
        if isinstance(value, dict):
            vals = list(value.values())
            if vals and all(isinstance(v, bool) for v in vals) and not any(vals):
                return "At least one option is required"
        return None
    if _is_empty(value):
        return None
    if t == "email":
        if not isinstance(value, str) or not _EMAIL.match(value):
            return "Please enter a valid email"
        return None
    if t == "url":
        if not isinstance(value, str) or not _valid_url(value):
            return "Please enter a valid URL"
        return None
    if t == "numeric":
        if is_number(value) and not (isinstance(value, float) and math.isnan(value)):
            return None
        if isinstance(value, str) and not math.isnan(js_parse_float(value)) and value.strip() != "":
            return None
        return "Must be a number"
    if t in ("min", "max"):
        n = _num(value)
        if math.isnan(n):
            return None
        bound = js_number(arg)
        if t == "min":
            return None if n >= bound else f"Must be at least {js_number_to_string(bound)}"
        return None if n <= bound else f"Must be no more than {js_number_to_string(bound)}"
    if t in ("minLength", "maxLength"):
        if not isinstance(value, str):
            return None
        bound = js_number(arg)
        if t == "minLength":
            return None if utf16_len(value) >= bound else f"Must be at least {js_number_to_string(bound)} characters"
        return None if utf16_len(value) <= bound else f"Must be no more than {js_number_to_string(bound)} characters"
    if t == "pattern":
        if not isinstance(value, str) or not isinstance(arg, str):
            return None
        try:
            return None if re.search(arg, value) else "Invalid format"
        except re.error:
            return None
    return None  # an unknown rule type is ignored


def validate(value: Any, rules: list[Rule]) -> str | None:
    """The first failing rule's message, or None when the value passes."""
    for rule in rules:
        err = _check(rule, value)
        if err:
            return err
    return None
