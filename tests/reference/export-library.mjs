// SPDX-License-Identifier: MIT
// Exports the official OpenUI libraries and golden prompts that openui-gradio is checked against.
//   node export-library.mjs <package-data-dir> <golden-dir>
// Writes <data>/{standard,chat}.spec.json and .options.json, and golden system prompts for a grid
// of prompt options to <golden>/prompts.json (tests/test_prompt.py compares them byte for byte).
import fs from "node:fs";
import path from "node:path";
import { generateSystemPrompt } from "@openuidev/lang-core";

const [data = ".", golden = "."] = process.argv.slice(2);
const lib = await import("@openuidev/react-ui/genui-lib");

const TOOLS = [
  "list_items",
  {
    name: "search_models",
    description: "Search Hugging Face models by task and language",
    inputSchema: { type: "object", properties: { query: { type: "string" }, task: { type: "string", enum: ["asr", "tts"] }, limit: { type: "number" } }, required: ["query"] },
    outputSchema: { type: "object", properties: { rows: { type: "array", items: { type: "object", properties: { id: { type: "string" }, downloads: { type: "number" }, gated: { type: "boolean" } } } }, total: { type: "integer" } } },
    annotations: { readOnlyHint: true },
  },
  { name: "save_note", inputSchema: { type: "object", properties: { text: { type: "string" } } }, outputSchema: { type: "object" } },
];
const GRID = [
  {},
  { tools: TOOLS },
  { tools: TOOLS, editMode: true },
  { inlineMode: true },
  { bindings: true },
  { toolCalls: true, bindings: false },
  { builtinFunctions: true },
  { tools: TOOLS, preamble: "You are a test.", toolExamples: ["x = Query(\"list_items\", {}, {rows: []})"], additionalRules: ["Be brief."] },
];

const prompts = [];
for (const [key, name] of [["openuiLibrary", "standard"], ["openuiChatLibrary", "chat"]]) {
  const l = lib[key];
  const options = lib[key === "openuiLibrary" ? "openuiPromptOptions" : "openuiChatPromptOptions"];
  const spec = l.toSpec();
  fs.writeFileSync(path.join(data, `${name}.spec.json`), JSON.stringify(spec, null, 2) + "\n");
  fs.writeFileSync(path.join(data, `${name}.options.json`), JSON.stringify(options, null, 2) + "\n");
  for (const extra of GRID) {
    const promptOptions = { ...options, ...extra };
    prompts.push({ library: name, options: extra, prompt: generateSystemPrompt({ library: spec, promptOptions }) });
  }
}
// The fixture library too: custom functions and actions, a restricted action slot.
const fixtures = JSON.parse(fs.readFileSync(path.join(golden, "..", "..", "fixtures", "openui-1.0", "library.json"), "utf8"));
for (const extra of GRID) prompts.push({ library: "fixtures", options: extra, prompt: generateSystemPrompt({ library: fixtures, promptOptions: extra }) });
fs.writeFileSync(path.join(golden, "prompts.json"), JSON.stringify(prompts, null, 1) + "\n");
console.log("prompts", prompts.length, "chars", prompts.reduce((n, p) => n + p.prompt.length, 0));
