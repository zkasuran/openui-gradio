# SPDX-License-Identifier: MIT
"""The OpenUI 1.0 conformance runner, ported from the reference runners.

Program cases follow ``packages/lang-core/src/__tests__/conformance.test.ts`` and interaction cases
follow ``packages/lang-core/src/runtime/renderer/__tests__/conformance.interactions.test.ts``, both
at upstream commit ddaec487. The summary, the comparison rules and the driver match them line for
line, so a pass here means the same as a pass there.

    python -m tests.conformance.harness            # prints the report, exits 1 on any failure
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from openui_gradio.lang import ast as A  # noqa: E402
from openui_gradio.lang.evaluator import EvaluationContext, evaluate, evaluate_root  # noqa: E402
from openui_gradio.lang.jsvalues import UNDEFINED, is_nullish, js_to_string  # noqa: E402
from openui_gradio.lang.library import Library  # noqa: E402
from openui_gradio.lang.merge import merge_statements  # noqa: E402
from openui_gradio.lang.parser import Parser, ParseResult  # noqa: E402
from openui_gradio.lang.rules import parse_structured_rules, validate  # noqa: E402
from openui_gradio.lang.runtime import Runtime  # noqa: E402
from openui_gradio.lang.serialize import to_openui  # noqa: E402
from openui_gradio.lang.store import Store  # noqa: E402
from openui_gradio.lang.values import Element, ReactiveAssign, plan_steps  # noqa: E402

FIXTURES = Path(os.environ.get("OPENUI_FIXTURES", ROOT / "tests" / "fixtures" / "openui-1.0"))


def load_library(fixtures: Path = FIXTURES) -> Library:
    spec = json.loads((fixtures / "library.json").read_text(encoding="utf-8"))

    def upper(args: dict[str, Any]) -> Any:
        text = args.get("text")
        return js_to_string("" if is_nullish(text) else text).upper()

    return Library.from_spec(spec, functions={"Upper": upper})


def jsonify(v: Any) -> Any:
    """``JSON.parse(JSON.stringify(v))``: undefined keys dropped, NaN to null, objects as data."""
    if v is UNDEFINED or v is None:
        return None
    if isinstance(v, (bool, str)):
        return v
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return None
        if isinstance(v, float) and v.is_integer() and abs(v) < 2**53:
            return int(v)  # JSON has one number type
        return v
    if isinstance(v, list):
        return [jsonify(x) for x in v]
    if isinstance(v, dict):
        return {str(k): jsonify(x) for k, x in v.items() if x is not UNDEFINED}
    if isinstance(v, Element):
        out = {"type": "element", "typeName": v.type_name, "props": jsonify(v.props), "partial": v.partial}
        if v.has_dynamic_props is not None:
            out["hasDynamicProps"] = v.has_dynamic_props
        if v.component_id:
            out["componentId"] = v.component_id
        if v.statement_id is not None:
            out["statementId"] = v.statement_id
        return out
    if A.is_node(v):
        return ast_json(v)
    if isinstance(v, ReactiveAssign):
        return {"__reactive": "assign", "target": v.target, "expr": ast_json(v.expr)}
    steps = plan_steps(v)
    if steps is not None:
        return {"steps": jsonify(steps)}
    return None


def ast_json(n: Any) -> Any:
    """An AST node as the reference's object shape (``{k: "StateRef", n: "$x"}``)."""
    if isinstance(n, A.Comp):
        out: dict[str, Any] = {"k": "Comp", "name": n.name, "args": [ast_json(a) for a in n.args]}
        if n.mapped_props is not None:
            out["mappedProps"] = {k: ast_json(v) for k, v in n.mapped_props.items()}
        if n.fn:
            out["fn"] = True
        if n.component_id:
            out["componentId"] = n.component_id
        return out
    if isinstance(n, A.Str):
        return {"k": "Str", "v": n.v}
    if isinstance(n, A.Num):
        return {"k": "Num", "v": jsonify(n.v)}
    if isinstance(n, A.Bool):
        return {"k": "Bool", "v": n.v}
    if isinstance(n, A.Null):
        return {"k": "Null"}
    if isinstance(n, A.Arr):
        return {"k": "Arr", "els": [ast_json(e) for e in n.els]}
    if isinstance(n, A.Obj):
        return {"k": "Obj", "entries": [[k, ast_json(v)] for k, v in n.entries]}
    if isinstance(n, (A.Ref, A.Ph, A.StateRef)):
        return {"k": type(n).__name__, "n": n.n}
    if isinstance(n, A.RuntimeRef):
        return {"k": "RuntimeRef", "n": n.n, "refType": n.ref_type}
    if isinstance(n, A.BinOp):
        return {"k": "BinOp", "op": n.op, "left": ast_json(n.left), "right": ast_json(n.right)}
    if isinstance(n, A.UnaryOp):
        return {"k": "UnaryOp", "op": n.op, "operand": ast_json(n.operand)}
    if isinstance(n, A.Ternary):
        return {"k": "Ternary", "cond": ast_json(n.cond), "then": ast_json(n.then), "else": ast_json(n.else_)}
    if isinstance(n, A.Member):
        return {"k": "Member", "obj": ast_json(n.obj), "field": n.field}
    if isinstance(n, A.Index):
        return {"k": "Index", "obj": ast_json(n.obj), "index": ast_json(n.index)}
    if isinstance(n, A.Assign):
        return {"k": "Assign", "target": n.target, "value": ast_json(n.value)}
    return None


def same(a: Any, b: Any) -> bool:
    return json.dumps(jsonify(a), sort_keys=True) == json.dumps(jsonify(b), sort_keys=True)


# ─── Summary (fixtures README, "How the tree is summarized") ──────────────────


def _summarize_action(
    s: dict[str, Any], ev: Callable[[Any], Any], action_params: dict[str, list[str]]
) -> dict[str, Any]:
    t = s.get("type")
    if t == "continue_conversation":
        ctx = s.get("context", UNDEFINED)
        return {"action": "ToAssistant", "args": [s.get("message")] if is_nullish(ctx) else [s.get("message"), ctx]}
    if t == "open_url":
        return {"action": "OpenUrl", "args": [s.get("url")]}
    if t == "set":
        value = ev(s.get("valueAST"))
        return {"action": "Set", "args": [s.get("target"), None if is_nullish(value) else value]}
    if t == "reset":
        return {"action": "Reset", "args": s.get("targets")}
    if t == "run":
        return {"action": "Run", "args": [s.get("statementId")]}
    params = s.get("params") or {}
    keys = action_params.get(s.get("name") or "") or list(params)
    return {"action": s.get("name"), "args": [summarize(params.get(k), ev, action_params) for k in keys]}


def summarize(v: Any, ev: Callable[[Any], Any], action_params: dict[str, list[str]]) -> Any:
    if v is None or v is UNDEFINED:
        return None
    if isinstance(v, (str, bool, int, float)):
        return v
    if isinstance(v, list):
        return [summarize(x, ev, action_params) for x in v]
    if isinstance(v, Element):
        props = {}
        for k, pv in v.props.items():
            s = summarize(pv, ev, action_params)
            if s is not None:
                props[k] = s
        return {"type": v.type_name, "props": props}
    steps = plan_steps(v)
    if steps is not None:
        return {"actions": [_summarize_action(s, ev, action_params) for s in steps if isinstance(s, dict)]}
    if isinstance(v, ReactiveAssign):
        return {"$binding": v.target}
    if isinstance(v, dict):
        return {k: summarize(x, ev, action_params) for k, x in v.items()}
    if A.is_node(v):
        return summarize(ast_json(v), ev, action_params)  # an unevaluated node reads as its fields
    return None


def evaluate_result(result: ParseResult, library: Library) -> dict[str, Any]:
    """The canonical result at stream end: no fetch has returned, mutations are idle."""
    store = Store()
    store.initialize(result.state_declarations, {})

    def get_state(name: str) -> Any:
        v = store.get(name)
        return None if v is UNDEFINED else v

    ctx: EvaluationContext

    def resolve(name: str) -> Any:
        for q in result.query_statements:
            if q.statement_id == name:
                return evaluate(q.defaults, ctx) if q.defaults is not None else None
        if any(m.statement_id == name for m in result.mutation_statements):
            return {"status": "idle", "data": None, "error": None}
        return None

    ctx = EvaluationContext(
        get_state=get_state,
        resolve_ref=resolve,
        functions=library.runtime_functions() or None,
        actions=library.actions or None,
    )
    runtime_errors: list[Any] = []
    tree = evaluate_root(result.root, result.root_expression, ctx, library.schema_context(), runtime_errors)
    action_params = {name: list((a.get("params") or {}).get("properties") or {}) for name, a in library.actions.items()}

    def ev(node: Any) -> Any:
        return evaluate(node, ctx) if A.is_node(node) else None

    error_objects = []
    for e in result.meta.errors:
        d = {"source": "parser", **e.as_dict()}
        if not d.get("path"):
            d.pop("path", None)
        error_objects.append(d)
    error_objects += [e.as_dict() for e in runtime_errors]
    return {
        "tree": tree,
        "root": summarize(tree, ev, action_params),
        "errors": [{"code": e.get("code"), "statementId": e.get("statementId")} for e in error_objects],
        "errorObjects": error_objects,
        "unresolved": result.meta.unresolved,
        "orphans": result.meta.orphaned,
        "incomplete": result.meta.incomplete,
        "state": jsonify(result.state_declarations),
    }


# ─── Comparison (fixtures README, "Comparison") ───────────────────────────────


def claims(expected: list[dict[str, Any]], actual: list[dict[str, Any]]) -> bool:
    """Each expected entry claims an actual one agreeing on its listed keys; fuller entries first."""
    pool = list(actual)
    for e in sorted(expected, key=lambda d: -len(d)):
        hit = next((i for i, a in enumerate(pool) if all(same(v, a.get(k)) for k, v in e.items())), -1)
        if hit < 0:
            return False
        pool.pop(hit)
    return True


def _as_set(xs: Any) -> Any:
    return sorted(set(xs)) if isinstance(xs, list) else xs


COMPARE: dict[str, Callable[[Any, Any], bool]] = {
    "root": same,
    "errors": lambda w, g: len(w) == len(g) and claims(w, g),
    "unresolved": lambda w, g: same(_as_set(w), _as_set(g)),
    "orphans": lambda w, g: same(_as_set(w), _as_set(g)),
    "incomplete": same,
    "state": same,
    "statements": same,
    "errorObjects": lambda w, g: claims(w, g),
}
OPTIONAL = {"state", "statements", "errorObjects"}


def check(
    case_id: str,
    expected: dict[str, Any],
    result: ParseResult,
    library: Library,
    parser: Parser,
    statements: list[str] | None = None,
) -> list[str]:
    actual = {**evaluate_result(result, library), "statements": statements}
    diffs = [
        f"{k}: expected {json.dumps(jsonify(expected.get(k)))}, got {json.dumps(jsonify(actual.get(k)))}"
        for k, ok in COMPARE.items()
        if (k in expected or k not in OPTIONAL) and not ok(expected.get(k), actual.get(k))
    ]
    if "-roundtrip-" in case_id and actual["tree"] is not None:
        text = to_openui(actual["tree"], library.param_map)
        again = evaluate_result(parser.parse(text), library)["root"]
        if not same(again, expected.get("root")):
            diffs.append(f"roundtrip: {text!r} parses to {json.dumps(jsonify(again))}")
    return diffs


def _statement_names(text: str) -> list[str]:
    import re

    out = []
    for line in text.split("\n"):
        m = re.match(r"^(\$?[A-Za-z0-9_]+)\s*=(?!=)", line)
        if m:
            out.append(m.group(1))
    return out


def run_program(case_id: str, files: dict[str, str], library: Library) -> list[str]:
    parser = Parser(library.schema, library.root)
    expected = json.loads(files["expected.json"])
    if "chunks.json" in files:
        chunks = json.loads(files["chunks.json"])
        stream = parser.stream()
        for i, chunk in enumerate(chunks):
            stream.push(chunk, i == len(chunks) - 1)
        return [f"streamed {d}" for d in check(case_id, expected, stream.result(True), library, parser)] + [
            f"batch {d}" for d in check(case_id, expected, parser.parse("".join(chunks)), library, parser)
        ]
    patch = files.get("patch.oui")
    if patch is None:
        return check(case_id, expected, parser.parse(files["input.oui"]), library, parser)
    merged = merge_statements(files["input.oui"], patch)
    return check(case_id, expected, parser.parse(merged), library, parser, _statement_names(merged))


def run_validation(files: dict[str, str]) -> list[str]:
    cases = json.loads(files["validation.json"])["cases"]
    out = []
    for i, c in enumerate(cases):
        err = validate(c["value"], parse_structured_rules(c["rules"]))
        if (err is None) != c["valid"]:
            out.append(f"case {i} {json.dumps(c['rules'])} {json.dumps(c['value'])}: got {json.dumps(err)}")
    return out


# ─── Interactions (conformance.interactions.test.ts) ──────────────────────────


def handlers_of(rt: Runtime) -> tuple[dict[str, Callable[[], None]], dict[str, Callable[[str], None]]]:
    """Walk the evaluated tree as the reference test renderers do: Form names its subtree,
    Input and Button register handlers by statement id, anything else renders all its props."""
    clicks: dict[str, Callable[[], None]] = {}
    inputs: dict[str, Callable[[str], None]] = {}

    def visit(value: Any, form: str | None) -> None:
        if isinstance(value, list):
            for item in value:
                visit(item, form)
            return
        if not isinstance(value, Element):
            return
        p = value.props
        sid = value.statement_id or ""
        if value.type_name == "Form":
            visit(p.get("children"), p.get("name"))
            return
        if value.type_name == "Input":
            name = p.get("name")
            bound = p.get("value")

            def type_text(text: str, _name: Any = name, _bound: Any = bound, _form: str | None = form) -> None:
                if isinstance(_bound, ReactiveAssign):
                    binding = rt.binding(_form, _name, _bound)
                    rt.write_binding(_form, "input", binding, text, _bound)
                else:
                    rt.set_field_value(_form, "input", _name, text)

            inputs[sid] = type_text
            return
        if value.type_name == "Button":

            def click(_label: Any = p.get("label"), _action: Any = p.get("action"), _form: str | None = form) -> None:
                rt.trigger_action(_label, _form, _action)

            clicks[sid] = click
            return
        for v in p.values():
            visit(v, form)

    visit(rt.tree(), None)
    return clicks, inputs


def run_interactions(program: str, spec: dict[str, Any], library: Library) -> list[str]:
    events: list[dict[str, Any]] = []
    tool_calls: list[dict[str, Any]] = []
    tools: dict[str, Callable[[dict[str, Any]], Any]] = {}

    def set_tool(name: str, result: Any) -> None:
        def tool(args: dict[str, Any], _name: str = name, _result: Any = result) -> Any:
            tool_calls.append({"tool": _name, "args": jsonify(args)})
            return copy.deepcopy(_result)

        tools[name] = tool

    steps = spec["interactions"]
    expected = spec["expected"]
    i = 0
    while i < len(steps) and "tool" in steps[i]:
        set_tool(steps[i]["tool"], steps[i]["result"])
        i += 1
    rt = Runtime(library, tools=tools, on_action=events.append)
    diffs: list[str] = []
    rt.update(program, streaming=False)
    for k in range(i, len(steps)):
        s = steps[k]
        if "tool" in s:
            set_tool(s["tool"], s["result"])
            continue
        clicks, inputs = handlers_of(rt)
        if "type" in s:
            sid, text = s["type"]
            handler = inputs.get(sid)
            if handler is None:
                diffs.append(f"step {k}: nothing rendered for {sid}")
                break
            handler(text)
        else:
            sid = s["click"]
            click = clicks.get(sid)
            if click is None:
                diffs.append(f"step {k}: nothing rendered for {sid}")
                break
            click()
    return diffs + compare_interactions(expected, events, rt.store.get, tool_calls)


def compare_interactions(
    expected: dict[str, Any],
    events: list[dict[str, Any]],
    get_state: Callable[[str], Any],
    tool_calls: list[dict[str, Any]],
) -> list[str]:
    """The reference's assertions: events by claimed keys, state by name, tool calls with repeats folded."""
    diffs: list[str] = []
    want = expected.get("events") or []
    ok = len(want) == len(events) and all(
        all(same(v, events[n].get(key)) for key, v in w.items()) for n, w in enumerate(want)
    )
    if not ok:
        diffs.append(f"events: expected {json.dumps(want)}, got {json.dumps(jsonify(events))}")
    for key, v in (expected.get("state") or {}).items():
        got = get_state(key)
        if not same(v, got):
            diffs.append(f"state {key}: expected {json.dumps(v)}, got {json.dumps(jsonify(got))}")
    calls = [c for n, c in enumerate(tool_calls) if n == 0 or not same(c, tool_calls[n - 1])]
    if "toolCalls" in expected and not same(expected["toolCalls"], calls):
        diffs.append(f"toolCalls: expected {json.dumps(expected['toolCalls'])}, got {json.dumps(calls)}")
    return diffs


# ─── Discovery and the report ────────────────────────────────────────────────


def cases(fixtures: Path = FIXTURES) -> list[str]:
    out = []
    for area in sorted(p for p in fixtures.iterdir() if p.is_dir()):
        for case in sorted(p for p in area.iterdir() if p.is_dir()):
            out.append(f"{area.name}/{case.name}")
    return out


def read_case(case_id: str, fixtures: Path = FIXTURES) -> dict[str, str]:
    folder = fixtures / case_id
    return {f.name: f.read_text(encoding="utf-8") for f in folder.iterdir() if f.is_file()}


def run_case(case_id: str, library: Library) -> tuple[list[str], list[str] | None]:
    """(program-level diffs, interaction diffs or None when the case has no interactions)."""
    files = read_case(case_id)
    level1 = run_validation(files) if "validation.json" in files else run_program(case_id, files, library)
    level2 = None
    if "interactions.json" in files:
        level2 = run_interactions(files["input.oui"], json.loads(files["interactions.json"]), library)
    return level1, level2


def report() -> dict[str, Any]:
    library = load_library()
    out: dict[str, Any] = {
        "upstream": (FIXTURES / "UPSTREAM_COMMIT").read_text().strip()
        if (FIXTURES / "UPSTREAM_COMMIT").exists()
        else None,
        "program": {},
        "interactions": {},
    }
    for case_id in cases():
        try:
            l1, l2 = run_case(case_id, library)
        except Exception as e:  # a crash is a failure with its reason
            l1, l2 = [f"crashed: {type(e).__name__}: {e}"], None
        out["program"][case_id] = {"status": "pass" if not l1 else "fail", **({"diffs": l1} if l1 else {})}
        if l2 is not None:
            out["interactions"][case_id] = {"status": "pass" if not l2 else "fail", **({"diffs": l2} if l2 else {})}
    return out


def main() -> int:
    r = report()
    p_pass = sum(1 for v in r["program"].values() if v["status"] == "pass")
    i_pass = sum(1 for v in r["interactions"].values() if v["status"] == "pass")
    for level in ("program", "interactions"):
        for cid, v in r[level].items():
            if v["status"] != "pass":
                print(f"FAIL {level} {cid}")
                for d in v["diffs"]:
                    print(f"   {d[:900]}")
    print(f"program cases: {p_pass}/{len(r['program'])}   interaction cases: {i_pass}/{len(r['interactions'])}")
    if os.environ.get("OPENUI_CONFORMANCE_REPORT"):
        Path(os.environ["OPENUI_CONFORMANCE_REPORT"]).write_text(json.dumps(r, indent=2) + "\n")
    return 0 if p_pass == len(r["program"]) and i_pass == len(r["interactions"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
