# SPDX-License-Identifier: MIT
"""Differential test: every streamed state of every program against the TypeScript reference.

For each program the reference (@openuidev/lang-core 1.3.1, tests/reference/canonical.mjs) and
this package compute the canonical result after every chunk, after the stream ends, and for a batch
parse of the whole text: the evaluated tree, the error objects (source, code, statement, component,
path), unresolved names, orphans, the incomplete flag and the state defaults. Each state is hashed
on both sides and compared.

Programs: the conformance fixtures (streamed one character at a time and in random chunks), the
Intelligent UI example programs from the OpenUI repository, real model answers with the chunk
boundaries the models streamed (tests/corpus/answers.jsonl), and random programs from a fuzzer.

    python tests/differential.py                 # all programs
    python tests/differential.py --fuzz 3000     # more fuzz programs
    python tests/differential.py --show 3        # print the first 3 mismatches in full
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from openui_gradio.lang.jsvalues import js_number_to_string  # noqa: E402
from openui_gradio.lang.library import Library  # noqa: E402
from openui_gradio.lang.parser import Parser  # noqa: E402
from tests.conformance.harness import evaluate_result, load_library  # noqa: E402

REFERENCE = ROOT / "tests" / "reference"
DATA = ROOT / "src" / "openui_gradio" / "libraries" / "data"
FIXTURES = ROOT / "tests" / "fixtures" / "openui-1.0"
INTELLIGENT_UI = ROOT.parent / "upstream-openui" / "packages" / "libraries" / "intelligent-ui-kotlin"


def canon(v: Any) -> str:
    """Sorted keys, no spaces, JavaScript number formatting (the bytes canonical.mjs writes)."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
            return "null"
        return js_number_to_string(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ",".join(canon(x) for x in v) + "]"
    if isinstance(v, dict):
        return (
            "{"
            + ",".join(
                json.dumps(str(k), ensure_ascii=False) + ":" + canon(v[k]) for k in sorted(v) if v[k] is not _MISSING
            )
            + "}"
        )
    return "null"


_MISSING = object()


def canonical(result: Any, library: Library) -> str:
    r = evaluate_result(result, library)
    errors = []
    for e in r["errorObjects"]:
        if e.get("source") == "parser":
            item = {
                "source": "parser",
                "code": e.get("code"),
                "statementId": e.get("statementId"),
                "component": e.get("component"),
            }
            if e.get("path"):
                item["path"] = e["path"]
        else:
            item = {
                "source": e.get("source"),
                "code": e.get("code"),
                "statementId": e.get("statementId"),
                "component": e.get("component"),
            }
        errors.append({k: v for k, v in item.items() if v is not None})
    errors.sort(key=canon)
    from tests.conformance.harness import jsonify

    return canon(
        jsonify(
            {
                "root": r["root"],
                "errors": errors,
                "unresolved": sorted(set(r["unresolved"])),
                "orphans": sorted(set(r["orphans"])),
                "incomplete": r["incomplete"],
                "state": r["state"],
            }
        )
    )


def digest(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


# ─── Programs ────────────────────────────────────────────────────────────────


def chunk_randomly(text: str, rng: random.Random, max_len: int = 12) -> list[str]:
    out, i = [], 0
    while i < len(text):
        n = rng.randint(1, max_len)
        out.append(text[i : i + n])
        i += n
    return out or [""]


def fixture_programs(rng: random.Random) -> list[dict[str, Any]]:
    progs = []
    for case in sorted(FIXTURES.glob("*/*")):
        text = None
        if (case / "chunks.json").exists():
            chunks = json.loads((case / "chunks.json").read_text())
            progs.append(
                {"id": f"fixture:{case.parent.name}/{case.name}:given", "library": "fixtures", "chunks": chunks}
            )
            text = "".join(chunks)
        elif (case / "input.oui").exists():
            text = (case / "input.oui").read_text()
        if text is None:
            continue
        progs.append(
            {"id": f"fixture:{case.parent.name}/{case.name}:chars", "library": "fixtures", "chunks": list(text) or [""]}
        )
        progs.append(
            {
                "id": f"fixture:{case.parent.name}/{case.name}:random",
                "library": "fixtures",
                "chunks": chunk_randomly(text, rng),
            }
        )
    return progs


def intelligent_ui_programs(rng: random.Random) -> list[dict[str, Any]]:
    progs = []
    for f in sorted(INTELLIGENT_UI.rglob("*.oui")) if INTELLIGENT_UI.exists() else []:
        text = f.read_text()
        progs.append({"id": f"iui:{f.name}", "library": "standard", "chunks": chunk_randomly(text, rng, 24)})
    return progs


def corpus_programs() -> list[dict[str, Any]]:
    path = ROOT / "tests" / "corpus" / "answers.jsonl"
    progs = []
    for line in path.read_text().splitlines() if path.exists() else []:
        rec = json.loads(line)
        progs.append(
            {"id": f"answer:{rec['id']}:{rec['model']}", "library": rec["library"], "chunks": rec["chunks"] or [""]}
        )
    return progs


# A grammar-shaped fuzzer: statements built from the language's tokens, then damaged on purpose.
_COMPONENTS = [
    "Stack",
    "Card",
    "CardHeader",
    "TextContent",
    "Button",
    "Buttons",
    "Table",
    "Col",
    "Form",
    "FormControl",
    "Input",
    "Select",
    "SelectItem",
    "Tabs",
    "TabItem",
    "BarChart",
    "Series",
    "Callout",
    "Tag",
    "Nope",
]
_CALLS = [
    "@Count",
    "@Sum",
    "@Filter",
    "@Sort",
    "@Round",
    "@Each",
    "@Set",
    "@Reset",
    "@Run",
    "@ToAssistant",
    "@OpenUrl",
    "@First",
    "@Last",
    "@Avg",
    "@Abs",
    "@Nope",
    "Action",
]
_ATOMS = [
    '"a"',
    '"x\\ny"',
    '"q\\"t"',
    "'s'",
    "'it\\'s'",
    '"é✓"',
    "0",
    "1",
    "-2",
    "3.5",
    "1e3",
    "1.",
    ".5",
    "1e",
    "true",
    "false",
    "null",
    "a",
    "b",
    "rows",
    "$x",
    "$q",
    "data.rows",
    "items[0]",
    "t",
    "_z",
    "Count",
]
_OPS = ["+", "-", "*", "/", "%", "==", "!=", ">", "<", ">=", "<=", "&&", "||", "&", "|"]
_NOISE = [
    "\n",
    "  ",
    "\t",
    ",",
    ":",
    "(",
    ")",
    "[",
    "]",
    "{",
    "}",
    "=",
    "?",
    "#c\n",
    "// c\n",
    "```",
    "```openui\n",
    ";",
    "@",
    "$",
]


def _expr(rng: random.Random, depth: int) -> str:
    if depth <= 0 or rng.random() < 0.25:
        return rng.choice(_ATOMS)
    k = rng.random()
    if k < 0.3:
        args = ", ".join(_expr(rng, depth - 1) for _ in range(rng.randint(0, 4)))
        return f"{rng.choice(_COMPONENTS)}({args})"
    if k < 0.45:
        args = ", ".join(_expr(rng, depth - 1) for _ in range(rng.randint(0, 3)))
        return f"{rng.choice(_CALLS)}({args})"
    if k < 0.6:
        return "[" + ", ".join(_expr(rng, depth - 1) for _ in range(rng.randint(0, 4))) + "]"
    if k < 0.7:
        keys = ["a", "b", '"k k"', "2", "$v", "Card"]
        return "{" + ", ".join(f"{rng.choice(keys)}: {_expr(rng, depth - 1)}" for _ in range(rng.randint(0, 3))) + "}"
    if k < 0.85:
        return f"{_expr(rng, depth - 1)} {rng.choice(_OPS)} {_expr(rng, depth - 1)}"
    if k < 0.93:
        nl = "\n  " if rng.random() < 0.3 else " "
        return f"{_expr(rng, depth - 1)}{nl}? {_expr(rng, depth - 1)} : {_expr(rng, depth - 1)}"
    if k < 0.97:
        return f'Query("t{rng.randint(0, 2)}", {{a: $x}}, {{rows: []}})'
    return f"!{_expr(rng, depth - 1)}"


def fuzz_program(rng: random.Random) -> str:
    names = ["root", "a", "b", "c", "rows", "$x", "$q", "t", "items", "data", "Card"]
    lines = []
    for _ in range(rng.randint(1, 8)):
        lines.append(f"{rng.choice(names)} = {_expr(rng, rng.randint(1, 4))}")
    text = "\n".join(lines)
    if rng.random() < 0.15:
        text = "Here you go:\n```openui-lang\n" + text + ("\n```\nDone." if rng.random() < 0.7 else "")
    chars = list(text)
    for _ in range(rng.randint(0, 4)):  # damage
        op = rng.random()
        pos = rng.randint(0, len(chars)) if chars else 0
        if op < 0.4 and chars:
            del chars[min(pos, len(chars) - 1)]
        elif op < 0.8:
            chars.insert(pos, rng.choice(_NOISE))
        elif chars:
            chars = chars[: rng.randint(0, len(chars))]
    return "".join(chars)


def fuzz_programs(rng: random.Random, n: int) -> list[dict[str, Any]]:
    progs = []
    for i in range(n):
        text = fuzz_program(rng)
        lib = "fixtures" if i % 2 else "standard"
        progs.append({"id": f"fuzz:{i}", "library": lib, "chunks": chunk_randomly(text, rng, 9)})
    return progs


# ─── Python side ──────────────────────────────────────────────────────────────


def python_states(
    prog: dict[str, Any], libs: dict[str, Library], parsers: dict[str, Parser], dump: bool = False
) -> dict[str, Any]:
    lib = libs[prog["library"]]
    parser = parsers[prog["library"]]
    out = (lambda s: s) if dump else digest

    def safe(fn: Any) -> str:
        try:
            return fn()  # type: ignore[no-any-return]
        except Exception as e:
            return canon({"crash": f"{type(e).__name__}: {e}"})

    stream = parser.stream()
    states = [out(safe(lambda c=c: canonical(stream.push(c, False), lib))) for c in prog["chunks"]]
    final = out(safe(lambda: canonical(stream.result(True), lib)))
    batch = out(safe(lambda: canonical(parser.parse("".join(prog["chunks"])), lib)))
    return {"id": prog["id"], "states": states, "final": final, "batch": batch}


def libraries() -> tuple[dict[str, Library], dict[str, Parser]]:
    fixtures = load_library()
    libs = {
        "fixtures": fixtures,
        "standard": Library.from_spec(DATA / "standard.spec.json"),
        "chat": Library.from_spec(DATA / "chat.spec.json"),
    }
    return libs, {k: Parser(v.schema, v.root) for k, v in libs.items()}


def run_reference(programs: list[dict[str, Any]], workdir: Path, dump: bool = False) -> dict[str, dict[str, Any]]:
    src, dst = workdir / "programs.jsonl", workdir / ("reference-dump.jsonl" if dump else "reference.jsonl")
    src.write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in programs), encoding="utf-8")
    cmd = ["node", str(REFERENCE / "canonical.mjs"), str(src), str(dst)] + (["--dump"] if dump else [])
    subprocess.run(
        cmd, check=True, cwd=REFERENCE, env={"PATH": __import__("os").environ["PATH"], "OPENUI_TELEMETRY_DISABLED": "1"}
    )
    return {rec["id"]: rec for rec in map(json.loads, dst.read_text(encoding="utf-8").splitlines())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzz", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=20261218)
    ap.add_argument("--show", type=int, default=2)
    ap.add_argument("--only", default="", help="comma-separated id prefixes")
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    rng = random.Random(a.seed)
    programs = fixture_programs(rng) + intelligent_ui_programs(rng) + corpus_programs() + fuzz_programs(rng, a.fuzz)
    if a.only:
        programs = [p for p in programs if any(p["id"].startswith(x) for x in a.only.split(","))]
    work = ROOT / ".differential"
    work.mkdir(exist_ok=True)
    t0 = time.monotonic()
    ref = run_reference(programs, work)
    t_ref = time.monotonic() - t0
    libs, parsers = libraries()
    t1 = time.monotonic()
    mismatched: list[tuple[str, int]] = []
    total = 0
    by_kind: dict[str, list[int]] = {}
    for p in programs:
        mine = python_states(p, libs, parsers)
        theirs = ref[p["id"]]
        mine_all = [*mine["states"], mine["final"], mine["batch"]]
        theirs_all = [*theirs["states"], theirs["final"], theirs["batch"]]
        kind = p["id"].split(":", 1)[0]
        stats = by_kind.setdefault(kind, [0, 0, 0])
        stats[0] += 1
        stats[1] += len(mine_all)
        total += len(mine_all)
        bad = [i for i, (x, y) in enumerate(zip(mine_all, theirs_all, strict=False)) if x != y]
        if bad or len(mine_all) != len(theirs_all):
            stats[2] += len(bad) or 1
            mismatched.append((p["id"], bad[0] if bad else -1))
    t_py = time.monotonic() - t1
    for kind, (n, s, m) in sorted(by_kind.items()):
        print(f"{kind:8s} {n:5d} programs {s:7d} states  mismatched {m}")
    print(
        f"total {len(programs)} programs, {total} streamed states compared, {len(mismatched)} programs differ "
        f"(reference {t_ref:.1f} s, python {t_py:.1f} s)"
    )
    if mismatched and a.show:
        show = [p for p in programs if p["id"] in {m[0] for m in mismatched[: a.show]}]
        ref_dump = run_reference(show, work, dump=True)
        for p in show:
            mine = python_states(p, libs, parsers, dump=True)
            theirs = ref_dump[p["id"]]
            idx = next(i for pid, i in mismatched if pid == p["id"])
            m_all = [*mine["states"], mine["final"], mine["batch"]]
            t_all = [*theirs["states"], theirs["final"], theirs["batch"]]
            i = idx if idx >= 0 else 0
            text = "".join(p["chunks"][: i + 1]) if i < len(p["chunks"]) else "".join(p["chunks"])
            print(f"\n=== {p['id']} state {i} of {len(t_all)}\n--- text: {text!r}"[:2000])
            print(f"--- reference: {t_all[i][:1500]}\n--- python:    {m_all[i][:1500]}")
    if a.report:
        Path(a.report).write_text(
            json.dumps(
                {
                    "programs": len(programs),
                    "states": total,
                    "mismatched_programs": [m[0] for m in mismatched],
                    "by_kind": {k: {"programs": v[0], "states": v[1], "mismatched": v[2]} for k, v in by_kind.items()},
                    "reference": "@openuidev/lang-core 1.3.1",
                },
                indent=2,
            )
            + "\n"
        )
    return 1 if mismatched else 0


if __name__ == "__main__":
    raise SystemExit(main())
