# SPDX-License-Identifier: MIT
"""Query and Mutation lifecycles (language.md, sections 6.1, 6.2 and 6.4).

Tools are Python callables keyed by name, sync or async. A fetch runs to completion before the
manager answers, so a render always sees a settled result; the cache key is the tool name, its
arguments and the state the arguments read, so an unchanged query never fetches twice.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .evaluator import EvaluationContext, evaluate
from .jsvalues import UNDEFINED, is_nullish, js_json_dumps, stable_stringify
from .parser import MutationStatement, QueryStatement

Tool = Callable[..., Any]


class ToolNotFoundError(Exception):
    def __init__(self, name: str, available: list[str]) -> None:
        super().__init__(f'Tool "{name}" not found')
        self.available = available


def call_tool(tools: Mapping[str, Tool], name: str, args: dict[str, Any]) -> Any:
    """Run a tool by exact (case-sensitive) name. Async tools are awaited to completion."""
    if not isinstance(name, str) or name not in tools:
        raise ToolNotFoundError(str(name), sorted(tools))
    result = tools[name](args)
    if inspect.isawaitable(result):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(_await(result))
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, _await(result)).result()
    return result


async def _await(awaitable: Any) -> Any:
    return await awaitable


@dataclass
class QueryError:
    source: str
    code: str
    message: str
    statement_id: str
    tool_name: str
    hint: str | None = None
    component: str = "Query"

    def as_dict(self) -> dict[str, Any]:
        out = {
            "source": self.source,
            "code": self.code,
            "message": self.message,
            "statementId": self.statement_id,
            "component": self.component,
            "toolName": self.tool_name,
        }
        if self.hint:
            out["hint"] = self.hint
        return out


@dataclass
class _Query:
    tool_name: str
    args: Any
    defaults: Any
    cache_key: str
    prev_cache_key: str | None = None
    ever_fetched: bool = False
    refresh_seconds: float = 0
    last_fetch: float = 0.0
    waiting: bool = False
    wait_for: list[str] | None = None
    error: QueryError | None = None


@dataclass
class _Cache:
    data: Any = UNDEFINED
    failed: bool = False


@dataclass
class _Mutation:
    tool_name: str
    result: dict[str, Any] = field(default_factory=lambda: {"status": "idle"})
    error: QueryError | None = None


def _cache_key(tool: str, args: Any, deps: Any) -> str:
    dk = "::" + stable_stringify(deps) if deps is not None else ""
    return f"{tool}::{stable_stringify(args)}{dk}"


class QueryManager:
    def __init__(self, tools: Mapping[str, Tool] | None) -> None:
        self.tools = tools
        self._queries: dict[str, _Query] = {}
        self._mutations: dict[str, _Mutation] = {}
        self._cache: dict[str, _Cache] = {}
        self._statements: list[QueryStatement] = []
        self._ctx: EvaluationContext | None = None
        self._seen: dict[str, dict[str, Any]] = {}
        self.tool_calls: list[dict[str, Any]] = []  # every call made, for tests and debugging
        self.version = 0
        self._reevaluating = False

    # ── queries ──
    def _node(self, st: QueryStatement, ctx: EvaluationContext) -> dict[str, Any]:
        tool = evaluate(st.tool, ctx) if st.tool is not None else ""
        deps = {ref: ctx.get_state(ref) for ref in st.deps or []}
        refresh = evaluate(st.refresh, ctx) if st.refresh is not None else None
        return {
            "id": st.statement_id,
            "tool": tool if isinstance(tool, str) else js_json_dumps(tool),
            "args": evaluate(st.args, ctx) if st.args is not None else None,
            "defaults": evaluate(st.defaults, ctx) if st.defaults is not None else None,
            "refresh": refresh if isinstance(refresh, (int, float)) and not isinstance(refresh, bool) else 0,
            "deps": deps or None,
            "wait_for": st.wait_for,
        }

    def _data(self, sid: str) -> Any:
        q = self._queries.get(sid)
        if q is None:
            return UNDEFINED
        data = self._cache[q.cache_key].data if q.cache_key in self._cache else UNDEFINED
        if data is UNDEFINED and q.prev_cache_key and q.prev_cache_key in self._cache:
            return self._cache[q.prev_cache_key].data
        return data

    def evaluate_statements(self, statements: list[QueryStatement], ctx: EvaluationContext) -> None:
        """Run the program's queries: new ones, and ones whose arguments or inputs changed."""
        self._statements = statements
        self._ctx = ctx
        self._seen = {}
        self._apply([self._build(st, ctx) for st in statements])
        self._reevaluate_readers()

    def _build(self, st: QueryStatement, ctx: EvaluationContext) -> dict[str, Any]:
        self._seen[st.statement_id] = {dep: self._data(dep) for dep in st.wait_for or []}
        return self._node(st, ctx)

    def _reevaluate_readers(self) -> None:
        """Rebuild the queries whose awaited result changed; bounded, so cycles stop."""
        ctx = self._ctx
        if ctx is None or self._reevaluating:
            return
        self._reevaluating = True
        try:
            for _ in range(len(self._statements) + 1):
                stale = [
                    st
                    for st in self._statements
                    if any(self._data(d) is not self._seen.get(st.statement_id, {}).get(d) for d in st.wait_for or [])
                ]
                if not stale:
                    return
                self._apply([self._build(st, ctx) for st in stale], keep_others=True)
        finally:
            self._reevaluating = False

    def _apply(self, nodes: list[dict[str, Any]], keep_others: bool = False) -> None:
        """Register query nodes, then call every tool that needs a fetch, then follow readers.

        The reference starts all of a batch's fetches before any result arrives, so tools are
        called in statement order and dependent queries only after the whole batch."""
        to_fetch: list[tuple[str, str]] = []
        active = {n["id"] for n in nodes}
        if not keep_others:
            for sid in [s for s in self._queries if s not in active]:
                dropped = self._queries.pop(sid)
                self._cleanup(dropped.cache_key)
                if dropped.prev_cache_key:
                    self._cleanup(dropped.prev_cache_key)
        for node in nodes:
            key = _cache_key(node["tool"], node["args"], node["deps"])
            q = self._queries.get(node["id"])
            if q is not None:
                if q.cache_key != key:
                    q.prev_cache_key = q.cache_key
                q.tool_name, q.args, q.defaults, q.cache_key = node["tool"], node["args"], node["defaults"], key
            else:
                q = _Query(node["tool"], node["args"], node["defaults"], key)
                self._queries[node["id"]] = q
            q.wait_for = node["wait_for"]
            q.waiting = any(self._data(d) is UNDEFINED for d in q.wait_for or [])
            q.refresh_seconds = node["refresh"] or 0
            if q.waiting:
                continue
            entry = self._cache.get(key)
            settled = entry is not None and (entry.data is not UNDEFINED or entry.failed)
            if self.tools is not None and not settled and (key, node["id"]) not in to_fetch:
                to_fetch.append((key, node["id"]))
        self.version += 1
        for key, sid in to_fetch:
            self._fetch(key, sid, follow=False)
        if to_fetch:
            self._reevaluate_readers()

    def _cleanup(self, key: str) -> None:
        if any(key in (q.cache_key, q.prev_cache_key) for q in self._queries.values()):
            return
        self._cache.pop(key, None)

    def _fetch(self, key: str, sid: str, follow: bool = True) -> None:
        q = self._queries.get(sid)
        if q is None or self.tools is None:
            return
        entry = self._cache.setdefault(key, _Cache())
        args = q.args if isinstance(q.args, dict) else {}
        self.tool_calls.append({"tool": q.tool_name, "args": args})
        q.last_fetch = time.monotonic()
        try:
            data = call_tool(self.tools, q.tool_name, args)
        except ToolNotFoundError as e:
            hint = f"Available tools: {', '.join(e.available)}" if e.available else None
            self._fail(
                key,
                QueryError("query", "tool-not-found", f'Query tool "{q.tool_name}" not found', sid, q.tool_name, hint),
            )
            entry.failed = True
            return
        except Exception as e:  # a tool failure is data for the page, never a crash
            self._fail(key, QueryError("query", "tool-error", f'Query "{q.tool_name}" failed: {e}', sid, q.tool_name))
            entry.failed = True
            return
        entry.data = None if is_nullish(data) else data
        entry.failed = False
        q.ever_fetched = True
        for other in self._queries.values():
            if other.cache_key == key:
                other.error = None
        if q.prev_cache_key and q.prev_cache_key != key:
            prev = q.prev_cache_key
            q.prev_cache_key = None
            self._cleanup(prev)
        self.version += 1
        if follow:
            self._reevaluate_readers()

    def _fail(self, key: str, err: QueryError) -> None:
        for sid, q in self._queries.items():
            if q.cache_key == key:
                q.error = QueryError(err.source, err.code, err.message, sid, err.tool_name, err.hint)
        self.version += 1

    def get_result(self, sid: str) -> Any:
        q = self._queries.get(sid)
        if q is None:
            return None
        data = self._data(sid)
        return data if data is not UNDEFINED else q.defaults

    def has_query(self, sid: str) -> bool:
        return sid in self._queries

    def invalidate(self, ids: list[str] | None = None) -> None:
        if self.tools is None:
            return
        targets = [i for i in ids if i in self._queries] if ids else list(self._queries)
        for sid in targets:
            q = self._queries[sid]
            if not q.waiting:
                self._fetch(q.cache_key, sid, follow=False)
        if targets:
            self._reevaluate_readers()

    def refresh_due(self) -> bool:
        """Run queries whose refresh interval has passed. True when anything ran."""
        now = time.monotonic()
        ran = False
        for sid, q in list(self._queries.items()):
            if (
                q.refresh_seconds
                and q.refresh_seconds > 0
                and not q.waiting
                and now - q.last_fetch >= q.refresh_seconds
            ):
                self._fetch(q.cache_key, sid)
                ran = True
        return ran

    def errors(self) -> list[QueryError]:
        out = [q.error for q in self._queries.values() if q.error is not None]
        out += [m.error for m in self._mutations.values() if m.error is not None]
        return out

    # ── mutations ──
    def register_mutations(self, statements: list[MutationStatement], ctx: EvaluationContext) -> None:
        active = {m.statement_id for m in statements}
        for sid in [s for s in self._mutations if s not in active]:
            del self._mutations[sid]
        for m in statements:
            tool = evaluate(m.tool, ctx) if m.tool is not None else ""
            tool_name = tool if isinstance(tool, str) else ""
            existing = self._mutations.get(m.statement_id)
            if existing is not None:
                if existing.tool_name != tool_name:
                    existing.tool_name = tool_name
                    existing.result = {"status": "idle", "data": None, "error": None}
                    existing.error = None
            else:
                self._mutations[m.statement_id] = _Mutation(tool_name)

    def fire_mutation(self, sid: str, args: dict[str, Any]) -> bool:
        m = self._mutations.get(sid)
        if m is None or self.tools is None or m.result.get("status") == "loading":
            return False
        m.result = {"status": "loading"}
        self.tool_calls.append({"tool": m.tool_name, "args": args})
        try:
            data = call_tool(self.tools, m.tool_name, args)
        except ToolNotFoundError as e:
            m.result = {"status": "error", "error": str(e)}
            hint = f"Available tools: {', '.join(e.available)}" if e.available else None
            m.error = QueryError(
                "mutation",
                "tool-not-found",
                f'Mutation tool "{m.tool_name}" not found',
                sid,
                m.tool_name,
                hint,
                "Mutation",
            )
            self.version += 1
            return False
        except Exception as e:
            m.result = {"status": "error", "error": str(e)}
            m.error = QueryError(
                "mutation", "tool-error", f'Mutation "{m.tool_name}" failed: {e}', sid, m.tool_name, None, "Mutation"
            )
            self.version += 1
            return False
        m.result = {"status": "success", "data": data}
        m.error = None
        self.version += 1
        return True

    def get_mutation_result(self, sid: str) -> dict[str, Any] | None:
        m = self._mutations.get(sid)
        return m.result if m is not None else None
