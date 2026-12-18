<!-- SPDX-License-Identifier: MIT -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/banner-dark.svg">
    <img src="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/banner-light.svg" alt="openui-gradio: OpenUI Lang drawn as native Gradio components while it streams" width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://huggingface.co/spaces/zkasuran/openui-gradio"><b>Live demo</b></a> ·
  <a href="https://youtu.be/FE1P3-XAC4U"><b>Demo video</b></a> ·
  <a href="#try-it-in-60-seconds">Try it</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="https://github.com/zkasuran/openui-gradio/blob/main/SECURITY.md">Security</a> ·
  <a href="https://github.com/zkasuran/openui-gradio/blob/main/docs/components.md">Components</a> ·
  <a href="https://www.openui.com/docs/openui-lang/specification">Spec</a>
</p>

<p align="center">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square">
  <img alt="Gradio 6" src="https://img.shields.io/badge/gradio-6-ff7c00?style=flat-square">
  <img alt="Conformance 59/59 and 12/12" src="https://img.shields.io/badge/conformance-59%2F59%20%C2%B7%2012%2F12-2ea44f?style=flat-square">
  <img alt="Tests" src="https://img.shields.io/badge/tests-161%20passing-2ea44f?style=flat-square">
  <img alt="Audit" src="https://img.shields.io/badge/pip--audit-0%20findings-2ea44f?style=flat-square">
  <img alt="Licence MIT" src="https://img.shields.io/badge/licence-MIT-555?style=flat-square">
</p>

---

**openui-gradio draws OpenUI Lang as native Gradio components while the answer streams.** A model
answers in OpenUI Lang; every chunk is parsed as it arrives and the interface grows in place, with
forms you can type into before the answer finishes, tables, charts and buttons that run the
program's actions. The language core is pure Python and matches the TypeScript reference on
**233,487 of 233,487 streamed states**.

> **Why now.** On [openui.com/integrations](https://www.openui.com/integrations) (read 18 Dec 2026)
> every Python entry is a backend that streams to a React app. Gradio is how Python developers ship
> model demos on Hugging Face. Until now none of them could draw an OpenUI answer in Python.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/hero-dark.png">
    <img src="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/hero-light.png" alt="The Space answering which open Hindi speech model to try: a likes filter, KPI cards, a table of live Hugging Face Hub models and a downloads chart" width="100%">
  </picture>
</p>

## Try it in 60 seconds

Open **[the Space](https://huggingface.co/spaces/zkasuran/openui-gradio)**, or watch the
[94-second demo](https://youtu.be/FE1P3-XAC4U) first.

| | Do this | You will see |
|---|---|---|
| 1 | Click *What is Hacker News talking about right now?…* | Each Monid lookup the model makes appears while it writes. Then the stories on Hacker News right now, read live through [Monid](https://monid.ai): a feed picker, a points filter, KPI cards and a table. The line under the answer lists each paid call and its cost ($0.00015 a call) |
| 2 | Switch to the newest stories | The newest stories from Monid, with no second model call |
| 3 | Click *Which open Hindi speech recognition model should I try?* | The interface streams in piece by piece: a likes filter, KPI cards, a table and a chart, filled with live models from the Hugging Face Hub |
| 4 | Pick a higher *Minimum likes* while you watch | The table, the cards and the chart change at once, with no second model call |
| 5 | Click *Create a signup form…*, enter an email without a domain and press *Create Account* | *Please enter a valid email* under the email and *This field is required* under the empty password: the rules come from the program |
| 6 | Open the *All 86 components* tab | Every component of both official OpenUI libraries, drawn with Gradio |

Or in Python:

```bash
pip install openui-gradio
THESYS_API_KEY=... python -c "import openui_gradio as og; og.Chat().launch(css=og.CSS)"
```

## What is proven

Each line is a check in [`./verify.sh`](https://github.com/zkasuran/openui-gradio/blob/main/verify.sh), which CI runs on every commit.

| Check | Result |
|---|---|
| Official conformance suite, `spec/fixtures/1.0` at a pinned commit | **59 / 59** program cases, **12 / 12** interaction cases |
| The same 12 interaction cases, clicked and typed through the real app in Chromium | **12 / 12**; every `@OpenUrl` opens its tab |
| Every streamed state compared with `@openuidev/lang-core` 1.3.1: the fixtures one character at a time and in random chunks, 67 official example programs, 180 recorded model answers, 5,000 generated programs | **233,487** states in 5,367 programs, **0** differ |
| System prompt generated from the official library specs | **24 / 24** byte for byte equal to the reference |
| Components of `openuiLibrary` and `openuiChatLibrary` | **86 / 86** drawn ([table](https://github.com/zkasuran/openui-gradio/blob/main/docs/components.md)), at 390 and 1,360 px, light and dark, 0 console errors |
| Typing into a form while the answer streams | **36 / 36** characters kept at 0 and at 200 ms of network latency. **21 / 21** on the hosted Space during a live answer. Focus and caret kept |
| Child positions across streamed frames of 18 recorded answers | no position ever changes component type; 0 values handed to the wrong component in Chromium |
| Monid tools against a mock of the Monid API | **14 / 14**: endpoints that send, post or buy are refused before any paid call, open-ended prices are refused, the per-call cap, the day's budget and the 10-minute cache hold, a provider miss is not billed and a feed change reruns the Query |
| Property tests (Hypothesis) | streaming equals a batch parse for 300 random chunkings; 460 random programs never break the runtime or the renderer |
| `mypy --strict`, `ruff`, `pip-audit` | clean, clean, 0 known vulnerabilities |

## How it works

```mermaid
sequenceDiagram
    autonumber
    participant U as You
    participant G as Gradio app
    participant L as openui_gradio.lang
    participant M as Model
    participant T as Python tools
    U->>G: Ask for an interface
    G->>M: System prompt from the library spec
    M-->>G: OpenUI Lang, chunk by chunk
    G->>L: Each chunk: parse, evaluate, keep state
    L-->>G: Element tree, drawn as keyed Gradio components
    G->>T: Queries run when the answer is complete
    U->>G: Type, pick, click
    G->>L: Bindings, forms, actions, no model call
```

1. **Parse as it streams.** The streaming parser follows the spec's section 4: complete statements are parsed once and the pending tail is closed implicitly. The result after the last chunk equals a batch parse.
2. **Draw with Gradio.** One keyed `@gr.render` draws the element tree with native components at most about ten times a second. Keys come from statement names, so a component that appears early keeps its identity while its siblings stream in.
3. **Keep every position stable.** Gradio mounts a layout's children by position, so a child inserted early would hand its props to the wrong component for one frame. Each child keeps the slot it was first drawn in. One that goes away leaves a hidden placeholder of its own type. A CSS order class puts late arrivals where the program says.
4. **Keep what you type.** A text field on screen gets a value from the server only when the program changes it, so a re-render never echoes an older keystroke back over the ones still in flight.
5. **Run the program.** `$variables`, forms, validation, `@Set`, `@Reset`, `@Run`, `@ToAssistant` and `@OpenUrl` run in Python. Queries and mutations call your Python functions.

<table>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/dashboard.png" alt="A sales dashboard answer with KPI cards, a bar chart, a pie chart and a table"><p align="center"><sub><b>Dashboards.</b> Charts, tables and cards from one answer.</sub></p></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/form.png" alt="A signup form answer showing a validation message under the email field"><p align="center"><sub><b>Forms.</b> Validation rules from the program, checked on submit.</sub></p></td>
  </tr>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/gallery.png" alt="Gallery tab: metric cards above a donut chart, a radial chart and a single stacked bar"><p align="center"><sub><b>86 components.</b> Both official libraries.</sub></p></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/source.png" alt="The OpenUI Lang source of an answer under its interface"><p align="center"><sub><b>Open source.</b> Every answer shows its program and its errors.</sub></p></td>
  </tr>
</table>

## Use it

A chat app in one line. With `THESYS_API_KEY` it streams from the OpenUI Gateway, by default from
`google/gemini-3.6-flash-free`, which costs nothing on the free plan. Any OpenAI-compatible endpoint
works too: set `OPENAI_API_KEY`, `OPENAI_BASE_URL` and `OPENUI_MODEL`.

```python
import openui_gradio as og

og.Chat(examples=["Plan a three day trip to Kyoto"]).launch(css=og.CSS)
```

Python functions become the program's tools. A `Query` calls them when the answer is complete and
again whenever an input it reads changes ([examples/hub_models.py](https://github.com/zkasuran/openui-gradio/blob/main/examples/hub_models.py)):

```python
og.Chat(tools={"search_models": search_models}, tool_specs=[SEARCH_MODELS]).launch(css=og.CSS)
```

Live data from any of [Monid](https://monid.ai)'s endpoints (Hacker News, GitHub, Reddit, shopping,
the web and more) with one key:

```python
from openui_gradio.monid import Monid

monid = Monid.from_env()  # MONID_API_KEY
og.Chat(tools=monid.tools(), tool_specs=monid.specs()).launch(css=og.CSS)
```

While it writes, the model searches Monid's catalog and reads an endpoint's input and price (both
free). Then it writes `Query("monid_run", ...)`, so a filter or a feed picker reruns the live call
with no model call. Runs are paid per call and guarded: endpoints that send, post or buy are refused,
a call costs at most `max_price_usd` ($0.01 by default) and a UTC day at most `budget_usd` ($0.25).
Identical calls within 10 minutes come from a cache. Every answer lists its paid calls and their cost.
The answer's *OpenUI Lang* panel lists every tool call it made. A runnable app:
[examples/monid_live.py](https://github.com/zkasuran/openui-gradio/blob/main/examples/monid_live.py).
On the hosted Space on 18 Dec 2026, switching the feed from Top to Newest reloaded the stories from Monid
in 14.6 s with no new model call.

<p align="center">
  <img src="https://raw.githubusercontent.com/zkasuran/openui-gradio/main/docs/assets/monid.png" alt="The Hacker News example: a feed picker set to Top Stories, a points filter, cards with 30 stories, 503 average points and 5,461 comments above a table of live stories with Read buttons" width="90%">
</p>

Your own components: the model learns them from the system prompt, your function draws them
([examples/custom_component.py](https://github.com/zkasuran/openui-gradio/blob/main/examples/custom_component.py)):

```python
library = og.standard_library().extend("Rating", {"label": {"type": "string"}, "stars": {"type": "number"}})
og.Chat(library, components={"Rating": draw_rating}).launch(css=og.CSS)
```

Inside your own `gr.Blocks`, `og.Render` is the answer view and `view.respond(stream)` turns any
generator of text chunks into an event handler:

```python
with gr.Blocks() as demo:
    view = og.Render(tools=TOOLS)
    box = gr.Textbox()
    box.submit(view.respond(my_stream), [box, view.state, view.tick], [view.tick])
demo.launch(css=og.CSS)
```

The language core works without Gradio: `openui_gradio.lang.Runtime(library).update(text, streaming)`
gives the evaluated tree, the state and the errors of section 8.3.

## What is real and what is recorded

| Real | Recorded |
|---|---|
| On the Space every answer streams live from `google/gemini-3.6-flash-free` on the OpenUI Gateway, up to 40 answers a day | The example prompts also carry real answers recorded on 18 Dec 2026, replayed with their own chunks and timing (pauses over a second cut to one) and labelled *replay* under the answer |
| The Hindi speech example reads the Hugging Face Hub live, in replays too | The gallery programs are written by hand to show every component |
| The Hacker News example reads Monid live, in replays too, at $0.00015 a call and at most $0.05 a day for the Space | Its recorded answer was written by `google/gemini-3.6-flash-free` on 18 Dec 2026 with the Monid tools running live |
| Every number on this page comes from `./verify.sh` or the measurement it names | |

## Architecture

```mermaid
flowchart LR
  M[(Model: OpenUI Gateway or any OpenAI-compatible API)] -->|chunks| C[client.OpenAIStream]
  C --> P[lang.StreamParser]
  P --> R[lang.Runtime: state, forms, queries, actions]
  R --> D[gradio.draw: 86 drawers]
  D --> G[Gradio components]
  G -->|edits and clicks| R
  R -->|Query and Mutation| T[(Your Python tools)]
  T -->|monid_run, guarded| N[(Monid data endpoints)]
  S[libraries: official specs] --> P
  S --> Q[lang.prompt: system prompt]
  Q --> M
```

## Run it locally

```bash
git clone https://github.com/zkasuran/openui-gradio && cd openui-gradio
uv venv && uv pip install -e ".[dev]"
python examples/hub_models.py          # needs THESYS_API_KEY or OPENAI_API_KEY in the environment
python examples/monid_live.py          # also needs MONID_API_KEY
python -m tests.browser.gallery_app    # the 86 components, no key needed
```

## Built to be attacked

See **[SECURITY.md](https://github.com/zkasuran/openui-gradio/blob/main/SECURITY.md)**: one row per attack, each with its test.

- **Model text is data.** Plain text is Markdown-escaped and Markdown goes through Gradio's sanitizer.
- **Only safe links.** `http` and `https` only; images are loaded by the browser, never fetched by the server.
- **Only your tools.** A program can call only the functions you registered.
- **Bounded work.** Ceilings on answer size, nesting, components and table rows.
- **Bounded spend.** A Monid run that acts in the world, has an open-ended price or goes over the per-call cap or the day's budget is refused before it is paid for.

```bash
./verify.sh    # prints ALL GREEN or stops at the first failure; CI runs the same script
```

It runs ruff, `mypy --strict`, the conformance suite, the differential test against the TypeScript
reference, pytest with Hypothesis and Playwright, `pip-audit` on the lock file, the wheel and sdist
build with `twine check`, a clean install and a scan for keys, home paths and licence headers.

## Repository

```
src/openui_gradio/lang/        the language core (pure Python, no dependencies)
src/openui_gradio/gradio/      the renderer: session, drawers, styles, Render and Chat
src/openui_gradio/libraries/   the official component library specs
src/openui_gradio/monid.py     Monid's data endpoints as guarded tools
tests/conformance/             the spec's suite, ported from the reference runners
tests/differential.py          every streamed state against @openuidev/lang-core
tests/browser/                 Chromium tests: interactions, gallery, typing mid-stream
examples/                      hello, live Hub search, live Monid data, a custom component
space/                         the Hugging Face Space
```

## Roadmap

- [x] OpenUI Lang 1.0 core with conformance, differential and property tests
- [x] 86 components, live tools, custom components, the Space
- [ ] Listing on openui.com/integrations
- [ ] Streaming tool results into an answer that is still arriving

## Licence

MIT: [`MIT`](https://github.com/zkasuran/openui-gradio/blob/main/LICENSE). The component specs, the conformance fixtures and the reference prompt text
are MIT-licensed by Thesys Inc. ([NOTICE](https://github.com/zkasuran/openui-gradio/blob/main/NOTICE)).
