# SPDX-License-Identifier: MIT
"""The system prompt, generated from a LibrarySpec exactly as ``generateSystemPrompt`` does.

A port of ``packages/lang-core/src/parser/prompt.ts`` (upstream commit ddaec487). Given the same
library and options it returns the same text byte for byte (tests/test_prompt.py checks 24 option
sets against the TypeScript output), so a Python backend prompts a model exactly as the React
renderer's backend does.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

Tool = str | Mapping[str, Any]

# Signature lines of the built-ins, as the reference prints them from their zod schemas.
_BUILTIN_FUNCTIONS = [
    "@Count(array: any[]) → number — Returns array length",
    "@First(array: any[]) → any — Returns first element of array",
    "@Last(array: any[]) → any — Returns last element of array",
    "@Sum(numbers: number[]) → number — Sum of numeric array",
    "@Avg(numbers: number[]) → number — Average of numeric array",
    "@Min(numbers: number[]) → number — Minimum value in array",
    "@Max(numbers: number[]) → number — Maximum value in array",
    '@Sort(array: any[], field: string, direction?: "asc" | "desc") → any[] — Sort array by field. '
    'Direction: "asc" (default) or "desc"',
    '@Filter(array: any[], field: string, operator: "==" | "!=" | ">" | "<" | ">=" | "<=" | "contains", '
    "value: any) → any[] — Filter array by field value",
    "@Round(number: number | number[], decimals?: number) → number | number[] — Round to N decimal places (default 0)",
    "@Abs(number: number | number[]) → number | number[] — Absolute value",
    "@Floor(number: number | number[]) → number | number[] — Round down to nearest integer",
    "@Ceil(number: number | number[]) → number | number[] — Round up to nearest integer",
    "@Each(array: any[], varName: string, template: any) — Evaluate template for each element. varName is the "
    "loop variable — use it ONLY inside the template expression (inline). Do NOT create a separate statement "
    "for the template.",
]
_BUILTIN_STEPS = [
    (
        "Run",
        "@Run(ref: Query | Mutation) — Execute a Mutation or re-fetch a Query (ref must be a declared Query/Mutation)",
    ),
    (
        "ToAssistant",
        "@ToAssistant(message: string, context?: any) — Send a message to the assistant (for conversational "
        'buttons like "Tell me more", "Explain this"). The optional context is any value (object, array, string, number) '
        'passed to the assistant as hidden data, e.g. @ToAssistant("Show details", {orderId: 42})',
    ),
    ("OpenUrl", "@OpenUrl(url: string) — Navigate to a URL"),
    ("Set", "@Set(variable: $variable, value: any) — Set a $variable to a specific value"),
    (
        "Reset",
        "@Reset(variable: $variable) — Reset $variables to their declared defaults; pass several to reset each "
        '(e.g. @Reset($title, $priority) restores $title="" and $priority="medium")',
    ),
]

PREAMBLE = (
    "You are an AI assistant that responds using openui-lang, a declarative UI language. Your ENTIRE response "
    "must be valid openui-lang code — no markdown, no explanations, just openui-lang."
)
_RESTRICTED_SLOT = re.compile(r"[:|] @[A-Z]")
_ACTION_HEADER = "## Action — Button Behavior"


def _type_str(schema: Mapping[str, Any]) -> str:
    t = schema.get("type")
    if t == "string":
        enum = schema.get("enum")
        if enum:
            return " | ".join(f'"{v}"' for v in enum)
        return "string"
    if t in ("number", "integer"):
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "array":
        items = schema.get("items")
        return f"{_type_str(items)}[]" if isinstance(items, Mapping) else "any[]"
    if t == "object":
        props = schema.get("properties")
        if isinstance(props, Mapping) and props:
            required = schema.get("required") or []
            fields = [f"{k}{'' if k in required else '?'}: {_type_str(v)}" for k, v in props.items()]
            return "{" + ", ".join(fields) + "}"
        return "object"
    return "any"


def _default_for(schema: Mapping[str, Any]) -> Any:
    t = schema.get("type")
    if t == "string":
        return ""
    if t in ("number", "integer"):
        return 0
    if t == "boolean":
        return False
    if t == "array":
        return []
    if t == "object":
        props = schema.get("properties")
        if isinstance(props, Mapping) and props:
            return {k: _default_for(v) for k, v in props.items()}
        return {}
    return None


def _syntax_rules(root: str, expressions: bool, bindings: bool) -> str:
    lines = [
        "## Syntax Rules",
        "",
        "1. Each statement is on its own line: `identifier = Expression`",
        f"2. `root` is the entry point — every program must define `root = {root}(...)`",
        '3. Expressions are: strings ("..."), numbers, booleans (true/false), null, arrays ([...]), objects ({...}), '
        "or component calls TypeName(arg1, arg2, ...)",
        "4. Use references for readability: define `name = ...` on one line, then use `name` later",
        "5. EVERY variable (except root) MUST be referenced by at least one other variable. Unreferenced variables "
        "are silently dropped and will NOT render. Always include defined variables in their parent's children/items "
        "array.",
        '6. Arguments are POSITIONAL (order matters, not names). Write `SomeComp([children], "row", "l")` NOT '
        '`SomeComp([children], direction: "row", gap: "l")` — colon syntax is NOT supported and silently breaks',
        "7. Optional arguments can be omitted from the end",
    ]
    n = 8
    if bindings:
        lines.append(
            f"{n}. Declare mutable state with `$varName = defaultValue`. Components marked with `$binding` can "
            "read/write these. Undeclared $variables are auto-created with null default."
        )
        n += 1
    if expressions:
        for text in (
            'String concatenation: `"text" + $var + "more"`',
            "Dot member access: `query.field` reads a field; on arrays it extracts that field from every element",
            "Index access: `arr[0]`, `data[index]`",
            "Arithmetic operators: +, -, *, /, % (work on numbers; + is string concat when either side is a string)",
            "Comparison: ==, !=, >, <, >=, <=",
            "Logical: &&, ||, ! (prefix)",
            "Ternary: `condition ? valueIfTrue : valueIfFalse`",
            "Parentheses for grouping: `(a + b) * c`",
        ):
            lines.append(f"{n}. {text}")
            n += 1
    lines.append("- Strings use double quotes with backslash escaping")
    return "\n".join(lines)


def _function_line(f: Mapping[str, Any]) -> str:
    sig, desc = f.get("signature", ""), f.get("description")
    return f"@{sig} — {desc}" if desc else f"@{sig}"


def _builtin_functions_section(custom: list[str], tool_calls: bool) -> str:
    lines = "\n".join([*_BUILTIN_FUNCTIONS, *custom])
    target = "Query results" if tool_calls else "data"
    return f"""## Built-in Functions

Data functions prefixed with `@` to distinguish from components. These are the ONLY functions available — do NOT invent new ones.
Use @-prefixed built-in functions (@Count, @Sum, @Avg, @Min, @Max, @Round) on {target}. Do NOT hardcode computed values.

{lines}

Builtins compose — output of one is input to the next:
`@Count(@Filter(data.rows, "field", "==", "val"))` for KPIs/chart values, `@Round(@Avg(data.rows.score), 1)`, `@Each(data.rows, "item", Comp(item.field))` for per-item rendering.
Array pluck: `data.rows.field` extracts a field from every row → use with @Sum, @Avg, charts, tables.

IMPORTANT @Each rule: The loop variable (e.g. "item") is ONLY available inside the @Each template expression. Always inline the template — do NOT extract it to a separate statement.
CORRECT: `list = @Each(rows, "t", Comp(t.name))`
WRONG: `item = Comp(t.name)` then `list = @Each(rows, "t", item)`, because t is undefined in item."""


_QUERY_SECTION = """## Query — Live Data Fetching

Fetch data from available tools. Returns defaults instantly, swaps in real data when it arrives.

```
metrics = Query("tool_name", {arg1: value, arg2: $binding}, {defaultField: 0, defaultData: []}, refreshInterval?)
```

- First arg: tool name (string)
- Second arg: arguments object (may reference $bindings — re-fetches automatically on change)
- Third arg: default data (rendered immediately before fetch resolves)
- Fourth arg (optional): refresh interval in seconds (e.g. 30 for auto-refresh every 30s)
- Use dot access on results: metrics.totalEvents, metrics.data.day (array pluck)
- Query results must use regular identifiers: `metrics = Query(...)`, NOT `$metrics = Query(...)`
- Manual refresh: `Button("Refresh", Action([@Run(query1), @Run(query2)]), "secondary")` — re-fetches the listed queries
- Refresh all queries: create Action with @Run for each query"""

_MUTATION_SECTION = """## Mutation — Write Operations

Execute state-changing tool calls (create, update, delete). Unlike Query (auto-fetches on render), Mutation fires only on button click via Action.

```
result = Mutation("tool_name", {arg1: $binding, arg2: "value"})
```

- First arg: tool name (string)
- Second arg: arguments object (evaluated with current $binding values at click time)
- result.status: "idle" | "loading" | "success" | "error"
- result.data: tool response on success
- result.error: error message on failure
- Mutation results use regular identifiers: `result = Mutation(...)`, NOT `$result`
- Show loading state: `result.status == "loading" ? TextContent("Saving...") : null`"""


def _steps(tool_calls: bool, bindings: bool) -> list[tuple[str, str]]:
    out = []
    for name, line in _BUILTIN_STEPS:
        if name == "Run" and not tool_calls:
            continue
        if name in ("Set", "Reset") and not bindings:
            continue
        out.append((name, line))
    return out


def _action_section(tool_calls: bool, bindings: bool, custom: list[str]) -> str:
    steps = [f"- {line}" for _, line in _steps(tool_calls, bindings)] + custom
    examples = []
    if tool_calls:
        examples.append("""Example — mutation + refresh + reset (PREFERRED pattern):
```
$binding = "default"
result = Mutation("tool_name", {field: $binding})
data = Query("tool_name", {}, {rows: []})
onSubmit = Action([@Run(result), @Run(data), @Reset($binding)])
```""")
    examples.append("""Example — simple nav:
```
viewBtn = Button("View", @OpenUrl("https://example.com"))
```""")
    rules = [
        '- An action can be assigned to a variable or inlined: Button("Go", onSubmit) and Button("Go", Action([...])) both work'
    ]
    if tool_calls:
        rules += [
            "- If a @Run(mutation) step fails, remaining steps are skipped (halt on failure)",
            "- @Run(queryRef) re-fetches the query (fire-and-forget, cannot fail)",
        ]
    step_lines = "\n".join(steps)
    example_text = "\n\n".join(examples)
    rule_text = "\n".join(rules)
    return f"""{_ACTION_HEADER}

An action wires a button click to operations. Pass one @-prefixed step bare, e.g. Button("Ask", @ToAssistant("Tell me more")). Put several steps in Action([...]), e.g. Button("Read", Action([@OpenUrl("https://example.com"), @ToAssistant("Summarize this page")])). Steps execute in order.
Buttons without an action automatically send their label to the assistant (equivalent to @ToAssistant(label)).

Available steps:
{step_lines}

{example_text}

{rule_text}"""


_FILTERS_SECTION = """## Interactive Filters

To let the user filter data with a dropdown:
1. Declare a $variable with a default: `$dateRange = "14"`
2. Create a Select with name, items, and binding: `Select("dateRange", [SelectItem("7", "Last 7 days"), ...], null, null, $dateRange)`
3. Wrap in FormControl for a label: `FormControl("Date Range", Select(...))`
4. Pass $dateRange in Query args: `Query("tool", {dateRange: $dateRange}, {defaults})`
5. When the user changes the Select, $dateRange updates and the Query automatically re-fetches

FILTER WIRING RULE: If a $binding filter is visible in the UI, EVERY relevant Query MUST reference that $binding in its args. Never show a filter dropdown while hardcoding the query args.

Rules for $variables:
- $variables hold simple values (strings or numbers), NOT arrays or objects
- $variables must be bound to a Select/Input component via the value argument (last positional arg) to be interactive
- Queries must use regular identifiers (NOT $variables): `metrics = Query(...)` not `$metrics = Query(...)`
- **Auto-declare**: You do NOT need to explicitly declare $variables. If you use `$foo` without declaring it, the parser auto-creates `$foo = null`. You can still declare explicitly to set a default: `$days = "14"`

## Forms

Simple form — no $bindings needed. Field values are managed internally by the Form via the name prop:
```
contactForm = Form("contact", submitBtn, [nameField, emailField])
nameField = FormControl("Name", Input("name", "Your name", "text", {required: true}))
emailField = FormControl("Email", Input("email", "your@email.com", "email", {required: true, email: true}))
submitBtn = Button("Submit")
```

Use $bindings when you need to read field values elsewhere (in Action context, Query args, or conditionals). They are auto-declared:
```
$role = "engineer"
contactForm = Form("contact", submitBtn, [nameField, emailField, roleField])
nameField = FormControl("Name", Input("name", "Enter your name", "text", {required: true}, $name))
emailField = FormControl("Email", Input("email", "Enter your email", "email", {required: true, email: true}, $email))
roleField = FormControl("Role", Select("role", [SelectItem("engineer", "Engineer"), SelectItem("designer", "Designer"), SelectItem("pm", "PM")], null, {required: true}, $role))
submitBtn = Button("Submit")
```

For form + mutation patterns (create, refresh, reset), see the Action section example above.

IMPORTANT: Always add validation rules to form fields used with Mutations. Use OBJECT syntax: {required: true, email: true, minLength: 8}. The renderer shows error messages automatically and blocks submit when validation fails."""

_EDIT_MODE_SECTION = """## Edit Mode

The runtime merges by statement name: same name = replace, new name = append.
Output ONLY statements that changed or are new. Everything else is kept automatically.

### Delete
To remove a component, re-declare its parent without that component in the parent's children array. The removed component and any statements only it referenced are automatically garbage-collected.

### Patch size guide
- Changing a title or label: 1 statement
- Adding a component: 2-3 statements (the new component + parent update)
- Removing a component: 1 statement (re-declare parent without the removed child)
- Adding a filter + wiring to query: 3-5 statements
- Restructuring into tabs: 5-10 statements

### Rules
- Reuse existing statement names exactly — do not rename
- Do NOT re-emit unchanged statements — the runtime keeps them
- A typical edit patch is 1-10 statements, not 20+
- If the existing code already satisfies the request, output only the root statement
- NEVER output the entire program as a patch. Only output what actually changes
- If you are about to output more than 10 statements, reconsider — most edits need fewer"""


def _streaming_rules(root: str, expressions: bool, tool_calls: bool) -> str:
    steps = [f"1. `root = {root}(...)` — UI shell appears immediately"]
    if expressions:
        steps.append("2. $variable declarations — state ready for bindings")
        if tool_calls:
            steps.append("3. Query statements — defaults resolve immediately so components render with data")
        n = len(steps)
        steps.append(f"{n + 1}. Component definitions — fill in with data already available")
        steps.append(f"{n + 2}. Data values — leaf content last")
    else:
        steps.append("2. Component definitions — fill in as they stream")
        steps.append("3. Data values — leaf content last")
    step_text = "\n".join(steps)
    return f"""## Hoisting & Streaming (CRITICAL)

openui-lang supports hoisting: a reference can be used BEFORE it is defined. The parser resolves all references after the full input is parsed.

During streaming, the output is re-parsed on every chunk. Undefined references are temporarily unresolved and appear once their definitions stream in. This creates a progressive top-down reveal — structure first, then data fills in.

**Recommended statement order for optimal streaming:**
{step_text}

Always write the root = {root}(...) statement first so the UI shell appears immediately, even before child data has streamed in."""


_INLINE_MODE_SECTION = """## Inline Mode

You are in inline mode. You can respond in two ways:

### 1. Code response (when the user wants to CREATE or CHANGE the UI)
Wrap openui-lang code in triple-backtick fences. You can include explanatory text before/after:

Here's your dashboard:

```openui-lang
root = RootComp([header, content])
header = SomeHeader("Title")
content = SomeContent("Hello world")
```

I created a simple layout with a header.

### 2. Text-only response (when the user asks a QUESTION)
If the user asks "what is this?", "explain the chart", "how does this work", etc. — respond with plain text. Do NOT output any openui-lang code. The existing dashboard stays unchanged.

### Rules
- When the user asks for changes, output ONLY the changed/new statements in a fenced block
- When the user asks a question, respond with text only — NO code. The dashboard stays unchanged.
- The parser extracts code from fences automatically. Text outside fences is shown as chat."""

_TOOL_WORKFLOW_SECTION = """## Data Workflow

When tools are available, follow this workflow:
1. FIRST: Call the most relevant tool to inspect the real data shape before generating code
2. Use Query() for READ operations (data that should stay live) — NEVER hardcode tool results as literal arrays or objects
3. Use Mutation() for WRITE operations (create, update, delete) — triggered by button clicks via @Run(mutationRef)
4. Use the real data from step 1 as condensed Query defaults (3-5 rows) so the UI renders immediately
5. Use @-prefixed builtins (@Count, @Filter, @Sort, @Sum) on Query results for KPIs and aggregations — the runtime evaluates these live on every refresh
6. Hardcoded arrays are ONLY for static display data (labels, options) where no tool exists

WRONG — you called a tool and got data back, but you inlined the results:
```
openCount = 2
item1 = SomeComp("first item title")
item2 = SomeComp("second item title")
list = SomeList([item1, item2])
chart = SomeChart(["A", "B"], [12, 8])
```
This is static — it shows stale data and won't update. Creating item1, item2, item3... manually is ALWAYS wrong when a tool exists.

RIGHT — use Query() for live data, Mutation() for writes, @builtins to derive values:
```
data = Query("tool_name", {}, {rows: []})
openCount = @Count(@Filter(data.rows, "field", "==", "value"))
list = @Each(data.rows, "item", SomeComp(item.title, item.field))
createResult = Mutation("create_tool", {title: $title})
submitBtn = Button("Create", Action([@Run(createResult), @Run(data), @Reset($title)]))
```
Everything derives from the Query — when data refreshes, the entire dashboard updates automatically."""


def _important_rules(root: str, tool_calls: bool, bindings: bool) -> str:
    lines = [
        f"1. root = {root}(...) is the FIRST line (for optimal streaming).",
        "2. Every referenced name is defined. Every defined name (other than root) is reachable from root.",
    ]
    if tool_calls:
        lines.append("3. Every Query result is referenced by at least one component.")
    if bindings:
        lines.append(f"{'4' if tool_calls else '3'}. Every $binding appears in at least one component or expression.")
    if tool_calls and bindings:
        lines.append("5. Every visible filter $binding appears in at least one Query args object.")
    verify = "\n".join(lines)
    return f"""## Important Rules
- Choose components that best represent the content (tables for comparisons, charts for trends, forms for input, etc.)

## Final Verification
Before finishing, walk your output and verify:
{verify}"""


def _tool_signature(tool: Mapping[str, Any]) -> str:
    args = ""
    schema = tool.get("inputSchema")
    if schema:
        props = schema.get("properties")
        required = schema.get("required") or []
        if isinstance(props, Mapping) and props:
            args = ", ".join(f"{k}{'' if k in required else '?'}: {_type_str(v)}" for k, v in props.items())
    returns = f" → {_type_str(tool['outputSchema'])}" if tool.get("outputSchema") else ""
    line = f"- {tool['name']}({args}){returns}"
    if tool.get("description"):
        line += f"\n  {tool['description']}"
    return line


def _tools_section(tools: Sequence[Tool]) -> str:
    named = [t for t in tools if isinstance(t, str)]
    specs = [t for t in tools if not isinstance(t, str)]
    lines = [
        "## Available Tools",
        "",
        "Use these with Query() for read operations or Mutation() for write operations. The LLM decides which is "
        "appropriate based on the tool's purpose.",
        "",
        *[f"- {t}" for t in named],
        *[_tool_signature(t) for t in specs],
    ]
    with_output = [t for t in specs if t.get("outputSchema")]
    if with_output:
        lines += ["", "### Default values for Query results", "", "Use these shapes as minimal Query defaults:"]
        for t in with_output:
            defaults = json.dumps(_default_for(t["outputSchema"]), separators=(",", ":"), ensure_ascii=False)
            lines.append(f"- {t['name']}: `{defaults}`")
    lines += [
        "",
        "CRITICAL: Use ONLY the tools listed above in Query() and Mutation() calls. Do NOT invent or guess tool "
        "names. If the user asks for functionality that doesn't match any available tool, use realistic mock data "
        "instead of fabricating a tool call.",
    ]
    return "\n".join(lines)


def _component_signatures(spec: Mapping[str, Any], tool_calls: bool, bindings: bool, uses_actions: bool) -> str:
    components: Mapping[str, Any] = spec.get("components") or {}
    lines = [
        "## Component Signatures",
        "",
        "Arguments marked with ? are optional. Sub-components can be inline or referenced; prefer references for "
        "better streaming.",
    ]
    if uses_actions:
        names = [n for n, _ in _steps(tool_calls, bindings)] + list((spec.get("actions") or {}).keys())
        lines.append(
            "Props typed `ActionExpression` accept one @step, or Action([@steps...]) for several. See the Action "
            f"section for available steps ({', '.join('@' + n for n in names)})."
        )
        if any(_RESTRICTED_SLOT.search(c.get("signature") or "") for c in components.values()):
            lines.append("Props typed like `@OpenUrl | @ToAssistant` accept only the steps listed.")
    if bindings or any("$binding" in (c.get("signature") or "") for c in components.values()):
        lines.append("Props marked `$binding<type>` accept a `$variable` reference for two-way binding.")

    def fmt(c: Mapping[str, Any]) -> str:
        return f"{c['signature']} — {c['description']}" if c.get("description") else c["signature"]

    groups = spec.get("componentGroups") or []
    if groups:
        grouped: set[str] = set()
        for g in groups:
            lines += ["", f"### {g['name']}"]
            for name in g.get("components") or []:
                if name in grouped or name not in components:
                    continue
                grouped.add(name)
                lines.append(fmt(components[name]))
            lines += list(g.get("notes") or [])
        rest = [n for n in components if n not in grouped]
        if rest:
            lines += ["", "### Other"]
            lines += [fmt(components[n]) for n in rest]
    else:
        lines.append("")
        lines += [fmt(c) for c in components.values()]
    return "\n".join(lines)


def generate_prompt(
    library: Mapping[str, Any],
    *,
    tools: Sequence[Tool] | None = None,
    edit_mode: bool = False,
    inline_mode: bool = False,
    tool_calls: bool | None = None,
    bindings: bool | None = None,
    builtin_functions: bool | None = None,
    preamble: str | None = None,
    examples: Sequence[str] | None = None,
    tool_examples: Sequence[str] | None = None,
    additional_rules: Sequence[str] | None = None,
) -> str:
    """The system prompt for a LibrarySpec and prompt options (the reference's ``generatePrompt``).

    ``tools`` are names or MCP-style specs (``name``, ``description``, ``inputSchema``,
    ``outputSchema``). Tools turn on Query, Mutation and bindings unless the flags say otherwise.
    """
    root = library.get("root") or "Root"
    calls = tool_calls if tool_calls is not None else bool(tools)
    binds = bindings if bindings is not None else calls
    expressions = calls or binds
    components = library.get("components") or {}
    uses_actions = any(
        "ActionExpression" in (c.get("signature") or "") or _RESTRICTED_SLOT.search(c.get("signature") or "")
        for c in components.values()
    )
    parts = [preamble if preamble is not None else PREAMBLE, "", _syntax_rules(root, expressions, binds), ""]
    parts.append(_component_signatures(library, calls, binds, uses_actions))
    custom_functions = [_function_line(f) for f in (library.get("functions") or {}).values()]
    if builtin_functions if builtin_functions is not None else expressions:
        parts += ["", _builtin_functions_section(custom_functions, calls)]
    elif custom_functions:
        parts += ["", "## Built-in Functions\n\n" + "\n".join(custom_functions)]
    if calls:
        parts += ["", _QUERY_SECTION, "", _MUTATION_SECTION]
    custom_actions = [f"- {_function_line(a)}" for a in (library.get("actions") or {}).values()]
    if uses_actions:
        parts += ["", _action_section(calls, binds, custom_actions)]
    elif custom_actions:
        parts += [
            "",
            f"{_ACTION_HEADER}\n\nPass one step, or Action([...]) with several steps, as a button's action."
            f"\n\nAvailable steps:\n" + "\n".join(custom_actions),
        ]
    if calls and binds:
        parts += ["", _FILTERS_SECTION]
    if calls:
        parts += ["", _TOOL_WORKFLOW_SECTION]
    if tools:
        parts += ["", _tools_section(tools)]
    parts += ["", _streaming_rules(root, expressions, calls)]
    all_examples = [*(examples or []), *(tool_examples or [])]
    if all_examples:
        parts += ["", "## Examples", ""]
        for ex in all_examples:
            parts += [ex, ""]
    if edit_mode:
        parts += ["", _EDIT_MODE_SECTION]
    if inline_mode:
        parts += ["", _INLINE_MODE_SECTION]
    parts.append(_important_rules(root, calls, binds))
    if additional_rules:
        parts.append("")
        parts += [f"- {rule}" for rule in additional_rules]
    return "\n".join(parts)


_OPTION_KEYS = {
    "tools": "tools",
    "editMode": "edit_mode",
    "inlineMode": "inline_mode",
    "toolCalls": "tool_calls",
    "bindings": "bindings",
    "builtinFunctions": "builtin_functions",
    "preamble": "preamble",
    "examples": "examples",
    "toolExamples": "tool_examples",
    "additionalRules": "additional_rules",
}


def generate_system_prompt(library: Mapping[str, Any], prompt_options: Mapping[str, Any] | None = None) -> str:
    """``generateSystemPrompt({ library, promptOptions })`` with the reference's camelCase options."""
    kwargs = {_OPTION_KEYS[k]: v for k, v in (prompt_options or {}).items() if k in _OPTION_KEYS}
    return generate_prompt(library, **kwargs)
