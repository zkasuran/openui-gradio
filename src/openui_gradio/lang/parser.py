# SPDX-License-Identifier: MIT
"""The batch and streaming parsers (language.md, sections 1.2, 2 and 4)."""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field
from typing import Any

from . import ast as A
from .builtins import BUILTIN_CALLS, RESERVED_CALLS, is_builtin, is_reserved_call
from .expressions import parse_expression
from .jsvalues import js_trim, js_trim_end
from .lexer import T, tokenize
from .materialize import materialize_expr, materialize_value, with_statement, with_statement_id
from .schema import ParamMap, compile_schema
from .statements import RawStmt, auto_close, split
from .validation import MaterializeCtx, ValidationError, push_issue
from .values import Element


@dataclass(eq=False)
class QueryStatement:
    statement_id: str
    tool: A.Node | None
    args: A.Node | None
    defaults: A.Node | None
    refresh: A.Node | None
    deps: list[str] | None = None  # $variables the args read
    wait_for: list[str] | None = None  # queries whose results the tool name or args read
    complete: bool = True


@dataclass(eq=False)
class MutationStatement:
    statement_id: str
    tool: A.Node | None
    args: A.Node | None


@dataclass
class ParseMeta:
    incomplete: bool = True
    unresolved: list[str] = field(default_factory=list)
    orphaned: list[str] = field(default_factory=list)
    statement_count: int = 0
    errors: list[ValidationError] = field(default_factory=list)


@dataclass(eq=False)
class ParseResult:
    root: Element | None = None
    root_expression: A.Node | None = None
    meta: ParseMeta = field(default_factory=ParseMeta)
    state_declarations: dict[str, Any] = field(default_factory=dict)
    query_statements: list[QueryStatement] = field(default_factory=list)
    mutation_statements: list[MutationStatement] = field(default_factory=list)
    statements: dict[str, A.Node] = field(default_factory=dict)


def _empty(incomplete: bool = True) -> ParseResult:
    return ParseResult(meta=ParseMeta(incomplete=incomplete))


def _materialize_all(nodes: list[A.Node], ctx: MaterializeCtx) -> list[Any]:
    return [materialize_expr(a, ctx) for a in nodes]


def _state_refs(node: Any) -> list[str]:
    if not A.is_node(node):
        return []
    refs: dict[str, None] = {}

    def visit(n: A.Node) -> None:
        if isinstance(n, A.StateRef):
            refs.setdefault(n.n, None)

    A.walk(node, visit)
    return list(refs)


def _query_reads(nodes: list[A.Node | None]) -> list[str]:
    reads: dict[str, None] = {}
    for node in nodes:
        if node is None:
            continue

        def visit(n: A.Node) -> None:
            if isinstance(n, A.RuntimeRef) and n.ref_type == "query":
                reads.setdefault(n.n, None)

        A.walk(node, visit)
    return list(reads)


def _query_cycles(queries: list[QueryStatement]) -> list[list[str]]:
    order = {q.statement_id: i for i, q in enumerate(queries)}
    reads = {q.statement_id: q.wait_for or [] for q in queries}
    done: set[str] = set()
    path: list[str] = []
    cycles: list[list[str]] = []

    def visit(qid: str) -> None:
        path.append(qid)
        for dep in reads[qid]:
            if dep in path:
                cycles.append(sorted(path[path.index(dep) :], key=lambda x: order[x]))
            elif dep in reads and dep not in done:
                visit(dep)
        path.pop()
        done.add(qid)

    for q in queries:
        if q.statement_id not in done:
            visit(q.statement_id)
    return cycles


def _only_builtin_functions(node: A.Node) -> bool:
    ok = True

    def visit(n: A.Node) -> None:
        nonlocal ok
        if isinstance(n, A.Comp):
            d = BUILTIN_CALLS.get(n.name)
            if d is None or d.kind != "function":
                ok = False

    A.walk(node, visit)
    return ok


def _state_default(value: Any, declared: dict[str, Any]) -> Any:
    """A state default, evaluated once with the defaults declared above it (language.md, 5.1)."""
    from .evaluator import EvaluationContext, evaluate

    if A.is_node(value):
        if not _only_builtin_functions(value):
            return None
        ctx = EvaluationContext(
            get_state=declared.get,
            resolve_ref=lambda name: None,
        )
        return evaluate(value, ctx)
    if isinstance(value, list):
        return [_state_default(v, declared) for v in value]
    if isinstance(value, dict):
        return {k: _state_default(v, declared) for k, v in value.items()}
    return value


def _classify(raw: RawStmt, expr: A.Node) -> A.Statement:
    if isinstance(expr, A.Comp) and expr.name == RESERVED_CALLS["Query"]:
        return A.Statement("query", raw.id, expr, A.CallNode("Query", expr.args))
    if isinstance(expr, A.Comp) and expr.name == RESERVED_CALLS["Mutation"]:
        return A.Statement("mutation", raw.id, expr, A.CallNode("Mutation", expr.args))
    if raw.id_token_type == T.STATE_VAR:
        return A.Statement("state", raw.id, expr)
    return A.Statement("value", raw.id, expr)


@dataclass
class _PartialRef:
    """A ``$name`` ending the streamed text, which may still grow (``$d`` of ``$dishes``)."""

    name: str
    stmts: set[int]


def _extract(
    stmts: list[A.Statement], ctx: MaterializeCtx, partial: _PartialRef | None
) -> tuple[dict[str, Any], list[QueryStatement], list[MutationStatement]]:
    states: dict[str, Any] = {}
    queries: list[QueryStatement] = []
    mutations: list[MutationStatement] = []
    for stmt in stmts:
        if stmt.kind == "state":
            states[stmt.id] = _state_default(materialize_value(stmt.expr, ctx), states)
        elif stmt.kind == "query":
            assert stmt.call is not None
            call_args = stmt.call.args
            args = with_statement(ctx, stmt.id, functools.partial(_materialize_all, call_args, ctx))
            deps = _state_refs(args[1]) if len(args) > 1 else []
            wait = _query_reads([args[0] if args else None, args[1] if len(args) > 1 else None])
            queries.append(
                QueryStatement(
                    stmt.id,
                    args[0] if len(args) > 0 else None,
                    args[1] if len(args) > 1 else None,
                    args[2] if len(args) > 2 else None,
                    args[3] if len(args) > 3 else None,
                    deps or None,
                    wait or None,
                    True,
                )
            )
        elif stmt.kind == "mutation":
            assert stmt.call is not None
            call_args = stmt.call.args
            args = with_statement(ctx, stmt.id, functools.partial(_materialize_all, call_args, ctx))
            mutations.append(
                MutationStatement(
                    stmt.id,
                    args[0] if args else None,
                    args[1] if len(args) > 1 else None,
                )
            )
    for cycle in _query_cycles(queries):
        with_statement(ctx, cycle[0], lambda c=cycle: push_issue(ctx, "Query", "", {"code": "query-cycle", "cycle": c}))  # type: ignore[misc]
    for stmt in stmts:
        nodes = stmt.call.args if stmt.call is not None else [stmt.expr]
        for node in nodes:
            for dep in _state_refs(node):
                if partial is not None and dep == partial.name and id(stmt) in partial.stmts:
                    continue
                if dep not in states:
                    states[dep] = None
    return states, queries, mutations


def _is_component_call(node: Any) -> bool:
    return isinstance(node, A.Comp) and not node.fn and not is_builtin(node.name) and not is_reserved_call(node.name)


def _pick_entry(stmt_map: dict[str, A.Statement], root_name: str | None) -> tuple[str, bool] | None:
    if "root" in stmt_map:
        return "root", False
    for stmt in stmt_map.values():
        if stmt.kind == "value" and _is_component_call(stmt.expr) and stmt.expr.name == root_name:  # type: ignore[union-attr]
            return stmt.id, True
    return None


def _resolves_to_component(node: A.Node | None, syms: dict[str, A.Node]) -> bool:
    seen: set[str] = set()
    while isinstance(node, A.Ref) and node.n not in seen:
        seen.add(node.n)
        node = syms.get(node.n)
    return _is_component_call(node)


def _contains_component(node: A.Node) -> bool:
    found = False

    def visit(n: A.Node) -> None:
        nonlocal found
        if _is_component_call(n):
            found = True

    A.walk(node, visit)
    return found


def _stamp(expr: A.Node, stmt_id: str) -> None:
    """Give component calls ids: the statement's own call its name, inline ones ``name.n``."""
    count = 0

    def visit(n: A.Node) -> None:
        nonlocal count
        if _is_component_call(n):
            if n is expr:
                n.component_id = stmt_id  # type: ignore[union-attr]
            else:
                n.component_id = f"{stmt_id}.{count}"  # type: ignore[union-attr]
                count += 1

    A.walk(expr, visit)


def build_result(
    stmt_map: dict[str, A.Statement],
    incomplete: bool,
    count: int,
    cat: ParamMap | None,
    root_name: str | None,
    partial: _PartialRef | None = None,
) -> ParseResult:
    entry = _pick_entry(stmt_map, root_name)
    syms: dict[str, A.Node] = {}
    for sid, stmt in stmt_map.items():
        syms[sid] = stmt.expr
        if not stmt.stamped:  # a statement the streaming parser reuses is stamped already
            _stamp(stmt.expr, sid)
            stmt.stamped = True
    unres: list[str] = []
    errors: list[ValidationError] = []
    unreached: set[str] = set()
    unreached_order: list[str] = []
    for sid, stmt in stmt_map.items():
        if entry is not None and sid == entry[0]:
            continue
        if stmt.kind in ("state", "query", "mutation"):
            continue
        unreached.add(sid)
        unreached_order.append(sid)
    ctx = MaterializeCtx(
        syms=syms,
        cat=cat,
        errors=errors,
        unres=unres,
        partial=incomplete,
        current_statement_id=entry[0] if entry else None,
        unreached=unreached,
    )
    root: Element | None = None
    root_expression: A.Node | None = None
    if entry is not None:
        m = materialize_value(syms[entry[0]], ctx)
        if isinstance(m, Element):
            root = with_statement_id(m, entry[0])
        elif A.is_node(m) and _contains_component(m):
            root_expression = m
    states, queries, mutations = _extract(list(stmt_map.values()), ctx, partial)
    ctx.current_statement_id = entry[0] if entry else None
    component = root_name or ""
    if entry is None:
        push_issue(ctx, component, "", {"code": "no-root", "reason": "missing"})
    elif root is None and root_expression is None and not _resolves_to_component(syms.get(entry[0]), syms):
        push_issue(ctx, component, "", {"code": "no-root", "reason": "not-component"})
    elif entry[1]:
        push_issue(ctx, component, "", {"code": "no-root", "reason": "fallback" if root is not None else "missing"})
    orphaned = [sid for sid in unreached_order if sid in unreached] if entry is not None else []
    return ParseResult(
        root=root,
        root_expression=root_expression,
        meta=ParseMeta(incomplete, unres, orphaned, count, errors),
        state_declarations=states,
        query_statements=queries,
        mutation_statements=mutations,
        statements=syms,
    )


# ─── Source text preparation (language.md, section 1.2) ──────────────────────

# JavaScript's \s and \w differ from Python's Unicode classes, so the classes are spelled out.
_WS = "[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"
_ANY = "[^\n\r\u2028\u2029]"  # JavaScript's "." without the s flag
STATEMENT_START = re.compile("^" + _WS + "*\\$?[A-Za-z_][A-Za-z0-9_]*" + _WS + "*=(?!=)")
_FENCE_LINE = re.compile("^[ \t]*```[ \t]*([A-Za-z0-9_.+-]*)[ \t]*(" + _ANY + "*?)[ \t]*\r?\\Z")
_LEADING_COMMENTS = re.compile("^(" + _WS + "*(//|#)[^\n]*\n)+")


def _opener_code(tag: str, rest: str) -> str | None:
    if STATEMENT_START.search(rest):
        return rest
    if tag and re.match("^=(?!=)", rest):
        return tag + " " + rest
    return None


def _scan_code(line: str, state: dict[str, Any]) -> None:
    i = 0
    while i < len(line):
        c = line[i]
        if state["open"]:
            if c == "\\":
                i += 1
            elif c == '"':
                state["open"] = False
        elif c == '"':
            state["open"] = True
        elif c in "([{":
            state["depth"] += 1
        elif c in ")]}" and state["depth"] > 0:
            state["depth"] -= 1
        i += 1


def _starts_program(block: str) -> bool:
    return bool(STATEMENT_START.search(_LEADING_COMMENTS.sub("", block, count=1)))


def strip_fences(text: str) -> str:
    """The program from markdown code fences, or the text itself when no fence holds one."""
    if "```" not in text:
        return text
    blocks: list[str] = []
    outside: list[str] = []
    body: list[str] | None = None
    script = False
    scan = {"open": False, "depth": 0}
    for line in text.split("\n"):
        fence = None if scan["open"] else _FENCE_LINE.match(line)
        if fence is None:
            if script:
                continue
            (body if body is not None else outside).append(line)
            if scan["open"] or scan["depth"] > 0 or body is not None or STATEMENT_START.search(line):
                _scan_code(line, scan)
            continue
        scan["depth"] = 0
        tag, rest = fence.group(1) or "", fence.group(2) or ""
        if body is not None:
            if not script:
                blocks.append("\n".join(body))
            body = None
            script = False
            continue
        if "```" in rest:
            continue  # inline code in prose
        code = _opener_code(tag, rest)
        script = tag.lower() == "openui-js"
        body = [] if code is None else [code]
    if body is not None and not script:
        blocks.append("\n".join(body))
    if any(_starts_program(b) for b in blocks):
        return "\n".join(blocks)
    unfenced = any(STATEMENT_START.search(line) for line in outside)
    if unfenced or all(js_trim(b) == "" for b in blocks):
        return "\n".join(outside)
    return "\n".join(blocks)


def _strip_comments(text: str) -> str:
    in_str: str | None = None
    out_lines = []
    for line in text.split("\n"):
        i = 0
        cut: int | None = None
        while i < len(line):
            c = line[i]
            if in_str:
                if c == "\\" and i + 1 < len(line):
                    i += 2
                    continue
                if c == in_str:
                    in_str = None
                i += 1
                continue
            if c in "\"'":
                in_str = c
                i += 1
                continue
            if c == "/" and i + 1 < len(line) and line[i + 1] == "/":
                cut = i
                break
            if c == "#":
                cut = i
                break
            i += 1
        out_lines.append(line if cut is None else js_trim_end(line[:cut]))
    return "\n".join(out_lines)


def preprocess(text: str) -> str:
    """Fence extraction, comment stripping and trimming, in that order."""
    return js_trim(_strip_comments(strip_fences(js_trim(text))))


# ─── Public API ──────────────────────────────────────────────────────────────


def parse_program(text: str, cat: ParamMap | None, root_name: str | None = None) -> ParseResult:
    trimmed = preprocess(text)
    if not trimmed:
        return _empty()
    closed, incomplete = auto_close(trimmed)
    raws = split(tokenize(closed))
    if not raws:
        return _empty(incomplete)
    stmt_map: dict[str, A.Statement] = {}
    for raw in raws:
        # A later duplicate wins and keeps the first one's position, as a JavaScript Map does.
        stmt_map[raw.id] = _classify(raw, parse_expression(raw.tokens))
    return build_result(stmt_map, incomplete, len(stmt_map), cat, root_name)


class StreamParser:
    """Feed chunks; completed statements are parsed once and never change (language.md, 4)."""

    def __init__(self, cat: ParamMap | None, root_name: str | None = None) -> None:
        self._cat = cat
        self._root = root_name
        self._buf = ""
        self._cleaned = ""
        self._completed_end = 0
        self._completed: dict[str, A.Statement] = {}
        self._count = 0

    @property
    def text(self) -> str:
        return self._buf

    def _add(self, text: str) -> None:
        t = js_trim(text)
        if not t:
            return
        for raw in split(tokenize(t)):
            self._completed[raw.id] = _classify(raw, parse_expression(raw.tokens))
            self._count += 1

    def _refresh(self) -> None:
        nxt = preprocess(self._buf)
        if not nxt.startswith(self._cleaned[: self._completed_end]):
            self._completed_end = 0
            self._completed.clear()
            self._count = 0
        self._cleaned = nxt

    def _scan(self) -> int:
        depth = 0
        ternary = 0
        in_str: str | None = None
        esc = False
        cleaned = self._cleaned
        n = len(cleaned)
        start = self._completed_end
        i = self._completed_end
        while i < n:
            c = cleaned[i]
            if esc:
                esc = False
                i += 1
                continue
            if c == "\\" and in_str:
                esc = True
                i += 1
                continue
            if in_str:
                if c == in_str:
                    in_str = None
                i += 1
                continue
            if c in "\"'":
                in_str = c
                i += 1
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth = max(0, depth - 1)
            elif c == "?" and depth == 0:
                ternary += 1
            elif c == ":" and depth == 0 and ternary > 0:
                ternary -= 1
            elif c == "\n" and depth <= 0 and ternary <= 0:
                peek = i + 1
                while peek < n and cleaned[peek] in " \t\r\n":
                    peek += 1
                if peek < n and (cleaned[peek] == "?" or (cleaned[peek] == ":" and ternary > 0)):
                    i += 1
                    continue
                t = js_trim(cleaned[start:i])
                if t:
                    self._add(t)
                start = i + 1
                self._completed_end = i + 1
            i += 1
        return start

    def result(self, complete: bool = False) -> ParseResult:
        self._refresh()
        pending_start = self._scan()
        pending = js_trim(self._cleaned[pending_start:])
        if not pending:
            if self._count == 0:
                return _empty()
            return build_result(dict(self._completed), False, self._count, self._cat, self._root)
        closed, incomplete = auto_close(pending)
        raws = split(tokenize(closed))
        if not raws:
            if self._count == 0:
                return _empty(incomplete)
            return build_result(dict(self._completed), incomplete, self._count, self._cat, self._root)
        all_map = dict(self._completed)
        pending_ids: set[int] = set()
        for raw in raws:
            if raw.id in self._completed and incomplete:
                continue
            stmt = _classify(raw, parse_expression(raw.tokens))
            all_map[raw.id] = stmt
            pending_ids.add(id(stmt))
        tail_name = None
        if not complete:
            m = re.search("\\$[A-Za-z0-9_]+\\Z", self._buf)
            if m:
                tail = m.group(0)
                earlier = pending[: -len(tail)]
                if pending.endswith(tail) and not re.search(re.escape(tail) + "(?![A-Za-z0-9_])", earlier):
                    tail_name = tail
        partial = _PartialRef(tail_name, pending_ids) if tail_name else None
        return build_result(all_map, incomplete, self._count + len(raws), self._cat, self._root, partial)

    def push(self, chunk: str, complete: bool = False) -> ParseResult:
        self._buf += chunk
        return self.result(complete)

    def set(self, full_text: str, complete: bool = False) -> ParseResult:
        if len(full_text) < len(self._buf) or not full_text.startswith(self._buf):
            self.reset()
        delta = full_text[len(self._buf) :]
        if delta:
            self._buf += delta
        return self.result(complete)

    def reset(self) -> None:
        self._buf = ""
        self._cleaned = ""
        self._completed_end = 0
        self._completed.clear()
        self._count = 0


class Parser:
    def __init__(self, schema: dict[str, Any], root_name: str | None = None) -> None:
        self.param_map = compile_schema(schema)
        self.root_name = root_name

    def parse(self, text: str) -> ParseResult:
        return parse_program(text, self.param_map, self.root_name)

    def stream(self) -> StreamParser:
        return StreamParser(self.param_map, self.root_name)
