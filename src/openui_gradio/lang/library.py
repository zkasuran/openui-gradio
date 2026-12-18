# SPDX-License-Identifier: MIT
"""A component library from a LibrarySpec document (prompt.md, section 2)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .evaluator import RuntimeFunction, SchemaContext
from .schema import ParamMap, compile_schema

_BINDABLE = re.compile(r"(\w+)\??: \$binding<")


@dataclass
class Library:
    """The parser's schema, the root component, bindable props, and the system prompt."""

    spec: dict[str, Any]
    prompt: str = ""
    functions: dict[str, Callable[[dict[str, Any]], Any]] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)  # prompt options (examples, additionalRules)
    _param_map: ParamMap | None = None
    _bindable: dict[str, set[str]] | None = None

    @classmethod
    def from_spec(
        cls,
        spec: dict[str, Any] | str | Path,
        prompt: str | Path | None = None,
        functions: dict[str, Callable[[dict[str, Any]], Any]] | None = None,
    ) -> Library:
        if isinstance(spec, (str, Path)) and Path(spec).exists():
            spec = json.loads(Path(spec).read_text(encoding="utf-8"))
        elif isinstance(spec, str):
            spec = json.loads(spec)
        text = ""
        if prompt is not None:
            p = Path(prompt) if not isinstance(prompt, Path) else prompt
            text = p.read_text(encoding="utf-8") if p.exists() else str(prompt)
        assert isinstance(spec, dict)
        return cls(spec, text, dict(functions or {}))

    @property
    def schema(self) -> dict[str, Any]:
        return self.spec.get("schema") or {}

    @property
    def root(self) -> str | None:
        return self.spec.get("root")

    @property
    def id(self) -> str | None:
        return self.spec.get("id")

    @property
    def param_map(self) -> ParamMap:
        if self._param_map is None:
            self._param_map = compile_schema(self.schema)
        return self._param_map

    @property
    def components(self) -> list[str]:
        return list((self.schema.get("properties") or {}).keys())

    @property
    def bindable(self) -> dict[str, set[str]]:
        """Props whose signature prints ``$binding<...>``; the schema has no marker for them."""
        if self._bindable is None:
            out: dict[str, set[str]] = {}
            for name, comp in (self.spec.get("components") or {}).items():
                found = set(_BINDABLE.findall(comp.get("signature", "")))
                if found:
                    out[name] = found
            self._bindable = out
        return self._bindable

    def schema_context(self) -> SchemaContext:
        return SchemaContext(self.bindable)

    def runtime_functions(self) -> dict[str, RuntimeFunction]:
        out: dict[str, RuntimeFunction] = {}
        for name, d in (self.schema.get("functions") or {}).items():
            fn = self.functions.get(name)
            if fn is None:
                continue
            out[name] = RuntimeFunction(d.get("params") or {}, fn, d.get("returns"), d.get("description", ""))
        return out

    @property
    def actions(self) -> dict[str, dict[str, Any]]:
        return dict(self.schema.get("actions") or {})

    def signature(self, component: str) -> str:
        return str(((self.spec.get("components") or {}).get(component) or {}).get("signature", ""))

    def extend(
        self,
        name: str,
        props: dict[str, dict[str, Any]],
        description: str = "",
        *,
        required: list[str] | None = None,
        group: str = "Custom",
    ) -> Library:
        """A copy of this library with one more component, for the model to use and the app to draw.

        ``props`` is JSON Schema by prop name, in parameter order. The signature the prompt shows is
        written from it, so the model learns the new component the same way as the built-in ones::

            lib = standard_library().extend(
                "Rating", {"label": {"type": "string"}, "stars": {"type": "number"}},
                "A score out of five stars", required=["label", "stars"])
        """
        spec = json.loads(json.dumps(self.spec))
        needed = list(props) if required is None else list(required)
        schema = spec.setdefault("schema", {})
        schema.setdefault("properties", {})[name] = {"$ref": f"#/$defs/{name}"}
        schema.setdefault("required", []).append(name)
        schema.setdefault("$defs", {})[name] = {
            "type": "object",
            "properties": props,
            "required": needed,
            "additionalProperties": False,
            "id": name,
            "description": description,
        }
        params = ", ".join(f"{k}{'' if k in needed else '?'}: {_type_text(v)}" for k, v in props.items())
        spec.setdefault("components", {})[name] = {"signature": f"{name}({params})", "description": description}
        groups = spec.setdefault("componentGroups", [])
        found = next((g for g in groups if g.get("name") == group), None)
        if found is None:
            groups.append({"name": group, "components": [name]})
        else:
            found["components"].append(name)
        return Library(spec, "", dict(self.functions), dict(self.options))

    def system_prompt(self, **options: Any) -> str:
        """The system prompt for this library, as ``generateSystemPrompt`` writes it.

        Options use the reference's names (``tools``, ``editMode``, ``inlineMode``, ``preamble``,
        ``examples``, ``additionalRules``...) and extend the library's own options."""
        from .prompt import generate_system_prompt

        if self.prompt and not options:
            return self.prompt
        return generate_system_prompt(self.spec, {**self.options, **options})


def _type_text(schema: dict[str, Any]) -> str:
    """A JSON Schema type as the prompt's signatures print it (``string``, ``"a" | "b"``, ``number[]``)."""
    if "enum" in schema:
        return " | ".join(json.dumps(v) for v in schema["enum"])
    kind = schema.get("type")
    if kind == "array":
        return f"{_type_text(schema.get('items') or {})}[]"
    if kind == "object":
        inner = ", ".join(f"{k}: {_type_text(v)}" for k, v in (schema.get("properties") or {}).items())
        return f"{{{inner}}}" if inner else "Record<string, any>"
    if kind in ("string", "number", "boolean"):
        return str(kind)
    if kind == "integer":
        return "number"
    return "any"
