# SPDX-License-Identifier: MIT
"""The state store: a flat map from ``$name`` (and form names) to values (language.md, 5.1)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .jsvalues import UNDEFINED


def _same(a: Any, b: Any) -> bool:
    """``Object.is`` for the data model: identity for containers, value for primitives."""
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if a is None or b is None or a is UNDEFINED or b is UNDEFINED:
        return a is b
    try:
        return (type(a) is type(b) and bool(a == b)) or (
            isinstance(a, (int, float)) and isinstance(b, (int, float)) and a == b
        )
    except Exception:
        return a is b


class Store:
    def __init__(self) -> None:
        self._state: dict[str, Any] = {}
        self._pristine: set[str] = set()  # keys still holding their declared default
        self._listeners: list[Callable[[], None]] = []
        self._snapshot: dict[str, Any] = {}
        self.version = 0  # bumps on every change, for cheap change detection

    def get(self, name: str) -> Any:
        return self._state.get(name, UNDEFINED)

    def has(self, name: str) -> bool:
        return name in self._state

    def set(self, name: str, value: Any, pristine: bool = False) -> None:
        if pristine:
            self._pristine.add(name)
        else:
            self._pristine.discard(name)
        existing = self._state.get(name, UNDEFINED)
        if _same(existing, value):
            return
        if (
            isinstance(value, dict)
            and isinstance(existing, dict)
            and len(value) == len(existing)
            and all(k in existing and _same(value[k], existing[k]) for k in value)
        ):
            return
        self._state[name] = value
        self._changed()

    def snapshot(self) -> dict[str, Any]:
        return self._snapshot

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def initialize(self, defaults: dict[str, Any], persisted: dict[str, Any] | None = None) -> None:
        """Apply defaults where there is no value yet; never overwrite what the user set."""
        changed = False
        for key, value in (persisted or {}).items():
            self._pristine.discard(key)
            if key not in self._state or not _same(self._state[key], value):
                self._state[key] = value
                changed = True
        for key, value in defaults.items():
            if key not in self._state:
                self._state[key] = value
                self._pristine.add(key)
                changed = True
            elif key in self._pristine and not _same(self._state[key], value):
                self._state[key] = value
                changed = True
        if changed:
            self._changed()

    def _changed(self) -> None:
        self._snapshot = dict(self._state)
        self.version += 1
        for listener in list(self._listeners):
            listener()
