// SPDX-License-Identifier: MIT
// The reference side of the differential test: @openuidev/lang-core 1.3.1 computes the canonical
// result of every streamed state of every program, as the conformance runner summarizes it.
//
//   node canonical.mjs <programs.jsonl> <out.jsonl>          hash every state
//   node canonical.mjs <programs.jsonl> <out.jsonl> --dump   write the canonical JSON instead
//
// A program line is { id, library: "standard" | "chat" | "fixtures", chunks: [string] }. An output
// line is { id, states: [sha256-prefix per chunk], final, batch } (or the JSON itself with --dump).
// tests/differential.py computes the same summary in Python and compares state by state.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";
import * as z from "zod/v4";
import {
  createLibrary,
  createParser,
  createStore,
  createStreamingParser,
  defineAction,
  defineComponent,
  evaluate,
  evaluateRoot,
  markReactive,
} from "@openuidev/lang-core";

const here = path.dirname(fileURLToPath(import.meta.url));
console.warn = () => {}; // the reference warns on unmapped calls; the result is what is compared
const [input, output, mode] = process.argv.slice(2);
const DUMP = mode === "--dump";
const SPECS = {
  standard: path.join(here, "../../src/openui_gradio/libraries/data/standard.spec.json"),
  chat: path.join(here, "../../src/openui_gradio/libraries/data/chat.spec.json"),
  fixtures: path.join(here, "../fixtures/openui-1.0/library.json"),
};
const FUNCTIONS = { Upper: ({ text }) => String(text ?? "").toUpperCase() };

function loadLibrary(file) {
  const spec = JSON.parse(fs.readFileSync(file, "utf8"));
  const schema = spec.schema;
  const props = ({ properties = {} }, bindable = new Set()) =>
    z.object(Object.fromEntries(Object.keys(properties).map((k) => {
      const s = z.any();
      if (bindable.has(k)) markReactive(s);
      return [k, s];
    })));
  const library = {
    ...createLibrary({
      components: Object.entries(spec.components).map(([name, { signature, description }]) =>
        defineComponent({
          name,
          description,
          props: props(schema.$defs[name], new Set([...signature.matchAll(/(\w+)\??: \$binding</g)].map((m) => m[1]))),
          component: null,
        })),
      actions: Object.entries(schema.actions ?? {}).map(([name, a]) => defineAction({ name, description: "", params: props(a.params) })),
      root: spec.root,
    }),
    toJSONSchema: () => schema,
  };
  const functions = Object.fromEntries(Object.entries(schema.functions ?? {}).map(([n, f]) => [n, { ...f, fn: FUNCTIONS[n] }]));
  const actionParams = Object.fromEntries(Object.entries(schema.actions ?? {}).map(([n, a]) => [n, Object.keys(a.params.properties ?? {})]));
  return { spec, schema, library, functions, actionParams };
}
const LIBS = Object.fromEntries(Object.entries(SPECS).map(([k, f]) => [k, loadLibrary(f)]));

// ─── The summary (conformance.test.ts) ───
function summarizeAction(s, ev, actionParams) {
  switch (s.type) {
    case "continue_conversation":
      return { action: "ToAssistant", args: s.context == null ? [s.message] : [s.message, s.context] };
    case "open_url":
      return { action: "OpenUrl", args: [s.url] };
    case "set":
      return { action: "Set", args: [s.target, ev(s.valueAST) ?? null] };
    case "reset":
      return { action: "Reset", args: s.targets };
    case "run":
      return { action: "Run", args: [s.statementId] };
    default: {
      const params = s.params ?? {};
      const keys = actionParams[s.name] ?? Object.keys(params);
      return { action: s.name, args: keys.map((k) => summarize(params[k], ev, actionParams)) };
    }
  }
}
function summarize(v, ev, actionParams) {
  if (v == null || typeof v !== "object") return v ?? null;
  if (Array.isArray(v)) return v.map((x) => summarize(x, ev, actionParams));
  if (v.type === "element") {
    const props = Object.entries(v.props).map(([k, pv]) => [k, summarize(pv, ev, actionParams)]).filter(([, s]) => s !== null);
    return { type: v.typeName, props: Object.fromEntries(props) };
  }
  if (Array.isArray(v.steps)) return { actions: v.steps.map((s) => summarizeAction(s, ev, actionParams)) };
  if (v.__reactive === "assign") return { $binding: v.target };
  return Object.fromEntries(Object.entries(v).map(([k, pv]) => [k, summarize(pv, ev, actionParams)]));
}

function canonical(result, lib) {
  const store = createStore();
  store.initialize(result.stateDeclarations ?? {}, {});
  const ctx = {
    getState: (name) => store.get(name) ?? null,
    resolveRef: (name) => {
      const q = result.queryStatements.find((s) => s.statementId === name);
      if (q) return q.defaultsAST ? evaluate(q.defaultsAST, ctx) : null;
      return result.mutationStatements.some((s) => s.statementId === name) ? { status: "idle", data: null, error: null } : null;
    },
    functions: lib.functions,
    actions: lib.schema.actions,
  };
  const runtimeErrors = [];
  const tree = evaluateRoot(result, { ctx, library: lib.library, store, errors: runtimeErrors });
  const errors = [
    ...result.meta.errors.map((e) => ({ source: "parser", code: e.code, statementId: e.statementId, component: e.component, path: e.path || undefined })),
    ...runtimeErrors.map((e) => ({ source: e.source, code: e.code, statementId: e.statementId, component: e.component })),
  ]
    .map((e) => [canon(e), e])
    .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
    .map(([, e]) => e);
  return canon({
    root: summarize(tree, (ast) => evaluate(ast, ctx), lib.actionParams),
    errors,
    unresolved: [...new Set(result.meta.unresolved)].sort(),
    orphans: [...new Set(result.meta.orphaned)].sort(),
    incomplete: result.meta.incomplete,
    state: result.stateDeclarations ?? {},
  });
}

// Sorted keys, no spaces, JavaScript number formatting: the same bytes the Python side writes.
function canon(v) {
  if (v === null || v === undefined) return "null";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "null";
  if (typeof v === "string" || typeof v === "boolean") return JSON.stringify(v);
  if (Array.isArray(v)) return "[" + v.map((x) => (x === undefined ? "null" : canon(x))).join(",") + "]";
  const keys = Object.keys(v).filter((k) => v[k] !== undefined).sort();
  return "{" + keys.map((k) => JSON.stringify(k) + ":" + canon(v[k])).join(",") + "}";
}
const out = (s) => (DUMP ? s : crypto.createHash("sha256").update(s).digest("hex").slice(0, 16));

const sink = fs.createWriteStream(output);
const lines = readline.createInterface({ input: fs.createReadStream(input), crlfDelay: Infinity });
let n = 0;
let states = 0;
for await (const line of lines) {
  if (!line.trim()) continue;
  const p = JSON.parse(line);
  const lib = LIBS[p.library];
  const stream = createStreamingParser(lib.schema, lib.spec.root);
  const hashes = [];
  for (const chunk of p.chunks) {
    hashes.push(out(safe(() => canonical(stream.push(chunk, false), lib))));
  }
  const final = out(safe(() => canonical(stream.getResult(true), lib)));
  const batch = out(safe(() => canonical(createParser(lib.schema, lib.spec.root).parse(p.chunks.join("")), lib)));
  sink.write(JSON.stringify({ id: p.id, states: hashes, final, batch }) + "\n");
  n += 1;
  states += hashes.length + 2;
}
sink.end();
console.error(`reference: ${n} programs, ${states} states`);

function safe(fn) {
  try {
    return fn();
  } catch (e) {
    return canon({ crash: String(e && e.message ? e.message : e) });
  }
}
