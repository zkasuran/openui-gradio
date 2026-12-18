# SPDX-License-Identifier: MIT
"""One rendered message: parse, state, queries, actions and errors, with no UI framework.

A renderer (Gradio here) asks the runtime for the evaluated tree, writes user input through
``set_field_value`` or a binding, and triggers actions. The runtime owns every gate: queries and
mutations wait for the stream to end, parser errors are reported only at stream end, and state the
user changed survives every later parse.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from . import ast as A
from .evaluator import EvaluationContext, RuntimeErrorInfo, evaluate, evaluate_root
from .jsvalues import UNDEFINED, is_nullish, js_to_string
from .library import Library
from .message import parse_message
from .parser import ParseResult, StreamParser
from .queries import QueryManager, Tool
from .values import Element, ReactiveAssign, plan_steps

ActionHandler = Callable[[dict[str, Any]], None]


def unwrap_field(v: Any) -> Any:
    """Form fields are stored as ``{value, componentType}``; read the value."""
    if isinstance(v, dict) and "value" in v:
        return v["value"]
    return v


@dataclass
class Binding:
    """What an input shows and where its changes go: a ``$variable`` or a form field."""

    name: str
    value: Any
    reactive: bool
    target: str | None = None


class Runtime:
    def __init__(
        self,
        library: Library,
        tools: Mapping[str, Tool] | None = None,
        on_action: ActionHandler | None = None,
        initial_state: dict[str, Any] | None = None,
    ) -> None:
        self.library = library
        self.tools = tools
        self.on_action = on_action
        self.initial_state = initial_state
        self.parser = StreamParser(library.param_map, library.root)
        from .store import Store

        self.store = Store()
        self.queries = QueryManager(tools)
        self.result: ParseResult | None = None
        self.streaming = True
        self.response = ""
        self.context = EvaluationContext(
            get_state=lambda name: unwrap_field(self.store.get(name)),
            resolve_ref=self._resolve_ref,
            functions=library.runtime_functions() or None,
            actions=library.actions or None,
        )
        self.sctx = library.schema_context()
        self.runtime_errors: list[RuntimeErrorInfo] = []
        self.parse_error: dict[str, Any] | None = None
        self._initialized_with: Any = None
        self._root_cache: tuple[Any, Element | None] | None = None

    # ── references ──
    def _resolve_ref(self, name: str) -> Any:
        m = self.queries.get_mutation_result(name)
        if m is not None:
            return m
        return self.queries.get_result(name)

    # ── the response ──
    def update(self, response: str, streaming: bool) -> ParseResult | None:
        """Feed the response so far. ``streaming=False`` ends the stream and runs queries."""
        self.response = response
        self.streaming = streaming
        program = parse_message(response, streaming).content
        try:
            self.result = self.parser.set(program, not streaming)
            self.parse_error = None
        except Exception as e:  # the parser must never take the host down (parse-exception)
            self.result = None
            self.parse_error = {
                "source": "parser",
                "code": "parse-exception",
                "message": f"Parser crashed: {e}",
                "hint": "The response may contain syntax the parser cannot handle",
            }
        self._initialize_state()
        if not streaming:
            self.sync()
        return self.result

    def _initialize_state(self) -> None:
        r = self.result
        if r is None:
            return
        key = (repr(r.state_declarations), repr(self.initial_state))
        if key == self._initialized_with:
            return
        self._initialized_with = key
        bindings: dict[str, Any] = {}
        for k, v in (self.initial_state or {}).items():
            if k.startswith("$"):
                bindings[k] = v
            else:
                self.store.set(k, v)  # form state, restored as stored
        self.store.initialize(r.state_declarations, bindings)

    def sync(self) -> None:
        """Run queries and register mutations against the current state (after the stream)."""
        if self.streaming or self.result is None:
            return
        self.queries.evaluate_statements(self.result.query_statements, self.context)
        self.queries.register_mutations(self.result.mutation_statements, self.context)

    # ── the tree ──
    def tree(self) -> Element | None:
        r = self.result
        if r is None:
            return None
        key = (id(r), self.store.version, self.queries.version)
        if self._root_cache is not None and self._root_cache[0] == key:
            return self._root_cache[1]
        errors: list[RuntimeErrorInfo] = []
        try:
            root = evaluate_root(r.root, r.root_expression, self.context, self.sctx, errors)
        except Exception as e:  # a safety net; props report their own failures
            errors.append(RuntimeErrorInfo("runtime-error", f"Prop evaluation failed: {e}"))
            root = r.root
        self.runtime_errors = errors
        self._root_cache = (key, root)
        return root

    def errors(self) -> list[dict[str, Any]]:
        """The error list a host shows or sends back to the model (language.md, section 8.3)."""
        out: list[dict[str, Any]] = []
        if self.parse_error:
            out.append(self.parse_error)
        r = self.result
        if r is not None and not self.streaming:
            for e in r.meta.errors:
                d = {"source": "parser", **e.as_dict()}
                if not d.get("path"):
                    d.pop("path", None)
                out.append(d)
            if not r.meta.statement_count and js_to_string(self.response).strip():
                out.append(
                    {
                        "source": "parser",
                        "code": "parse-failed",
                        "message": "The response has text but yields no statements",
                    }
                )
        if not self.streaming:
            self.tree()
            out += [e.as_dict() for e in self.runtime_errors]
            out += [e.as_dict() for e in self.queries.errors()]
        return out

    # ── fields and bindings ──
    def get_field_value(self, form: str | None, name: str) -> Any:
        if not form:
            return unwrap_field(self.store.get(name))
        data = self.store.get(form)
        if not isinstance(data, dict):
            return UNDEFINED
        return unwrap_field(data.get(name, UNDEFINED))

    def set_field_value(self, form: str | None, component_type: str | None, name: str, value: Any) -> None:
        wrapped = {"value": value, "componentType": component_type}
        if not form:
            self.store.set(name, wrapped)
        else:
            raw = self.store.get(form)
            data = dict(raw) if isinstance(raw, dict) else {}
            data[name] = wrapped
            self.store.set(form, data)
        self.sync()

    def binding(self, form: str | None, name: str, value: Any) -> Binding:
        """How an input reads and writes: a bound ``$variable``, or a field in its form."""
        if isinstance(value, ReactiveAssign):
            return Binding(name, self.store.get(value.target), True, value.target)
        current = self.get_field_value(form, name)
        return Binding(name, value if is_nullish(current) else current, False)

    def write_binding(
        self,
        form: str | None,
        component_type: str | None,
        binding: Binding,
        value: Any,
        assign: ReactiveAssign | None = None,
    ) -> None:
        if binding.reactive and assign is not None:
            ctx = replace(self.context, extra_scope={"$value": value})
            self.store.set(assign.target, evaluate(assign.expr, ctx))
            self.sync()
        else:
            self.set_field_value(form, component_type, binding.name, value)

    def form_payload(self, form: str | None) -> dict[str, Any]:
        if form:
            raw = self.store.get(form)
            if isinstance(raw, dict):
                return {form: raw}
        return dict(self.store.snapshot())

    def apply_default(self, form: str | None, component_type: str | None, name: str, default: Any) -> None:
        """A component's default value, kept once the stream ends unless the user set one."""
        if self.streaming or is_nullish(default):
            return
        if self.get_field_value(form, name) is UNDEFINED:
            self.set_field_value(form, component_type, name, default)

    # ── actions (language.md, section 6.3) ──
    def trigger_action(self, label: str, form: str | None = None, action: Any = None) -> None:
        if self.streaming:
            return  # actions wait for the finished response
        handler = self.on_action
        steps = plan_steps(action)
        if isinstance(action, dict) and steps is None and "steps" not in action:
            kind = action.get("type") or "continue_conversation"
            if self.library.actions and kind in self.library.actions:
                return  # only a real call delivers a custom action
            params = dict(action.get("params") or {})
            if action.get("url"):
                params["url"] = action["url"]
            if action.get("context"):
                params["context"] = action["context"]
            self._emit(handler, {"type": kind, "params": params, "humanFriendlyMessage": label}, form)
            return
        if steps is not None:
            for step in steps:
                if not isinstance(step, dict) or not self._run_step(step, handler, form):
                    break
            self.sync()
            return
        self._emit(handler, {"type": "continue_conversation", "params": {}, "humanFriendlyMessage": label}, form)

    def _emit(self, handler: ActionHandler | None, event: dict[str, Any], form: str | None) -> None:
        if handler is None:
            return
        event["formState"] = self.form_payload(form)
        if form:
            event["formName"] = form
        handler(event)

    def _run_step(self, step: dict[str, Any], handler: ActionHandler | None, form: str | None) -> bool:
        t = step.get("type")
        r = self.result
        if t == "run":
            sid = step.get("statementId", "")
            if step.get("refType") == "mutation":
                mut = next((m for m in (r.mutation_statements if r else []) if m.statement_id == sid), None)
                args = evaluate(mut.args, self.context) if mut is not None and mut.args is not None else {}
                ok = self.queries.fire_mutation(sid, args if isinstance(args, dict) else {})
                if not ok:
                    return False
            else:
                self.queries.invalidate([sid])
        elif t == "continue_conversation":
            params = {"context": step["context"]} if "context" in step and step["context"] is not UNDEFINED else {}
            self._emit(
                handler,
                {"type": "continue_conversation", "params": params, "humanFriendlyMessage": step.get("message", "")},
                form,
            )
        elif t == "open_url":
            self._emit(
                handler, {"type": "open_url", "params": {"url": step.get("url", "")}, "humanFriendlyMessage": ""}, form
            )
        elif t == "custom_action":
            self._emit(
                handler, {"type": step.get("name"), "params": step.get("params", {}), "humanFriendlyMessage": ""}, form
            )
        elif t == "set":
            value_ast = step.get("valueAST")
            if A.is_node(value_ast):
                self.store.set(step["target"], evaluate(value_ast, self.context))
        elif t == "reset":
            decls = r.state_declarations if r else {}
            for target in step.get("targets", []):
                self.store.set(target, decls.get(target), pristine=True)
        return True
