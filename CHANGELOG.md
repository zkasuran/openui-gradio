# Changelog

## 0.1.2 (2026-12-18)

- When the model endpoint says its quota is used up (HTTP 429 or the OpenUI Gateway's daily free-model
  limit, which arrives inside the stream), `Chat` stops asking it until 00:00 UTC. Example prompts replay
  their recordings at once and other questions get a one-line reason.
- A turn that gets no answer at all says "No answer" instead of "The answer stopped early".

## 0.1.1 (2026-12-18)

- The line under an answer counts every component it holds, including the items of lists and card
  blocks, which were left out before.
- The tool calls drawn while the model writes use the code font, so they read as calls.

## 0.1.0 (2026-12-18)

First release.

- `openui_gradio.lang`: OpenUI Lang 1.0 in pure Python, a port of `@openuidev/lang-core` 1.3.1.
  Streaming parser, evaluator, state store, forms and validation, queries and mutations backed by
  Python functions, actions, edit merge and stored messages. 59 of 59 program cases and 12 of 12
  interaction cases of `spec/fixtures/1.0` pass.
- The same system prompt as the React renderer, generated from the official library specs.
- `openui_gradio.Render` and `openui_gradio.Chat`: the 86 components of `openuiLibrary` and
  `openuiChatLibrary` drawn as native Gradio components while the answer streams.
- `components=` hook for an app's own components and `Library.extend` to teach the model about them.
- Stable child slots: Gradio mounts children by position, so every child keeps the slot it was first
  drawn in and no component instance receives another component's props while an answer streams.
- `openui_gradio.monid.Monid`: Monid's data endpoints as three tools. The model searches the
  catalog and reads an endpoint's input and price while it writes, then writes `Query("monid_run", ...)`
  so filters rerun the live call. Runs that act in the world, have an open-ended price or go over the
  per-call cap or the day's budget are refused; identical calls are cached for 10 minutes.
- Each tool call shows under the answer while the model writes, so a long lookup says what it is
  doing. The answer's source panel keeps the list.
- Each answer lists the paid tool calls it made and their cost. A Query whose tool fails says that
  the page shows the sample values the answer was written with.
- `Chat` replays an example prompt's recorded answer when the live model fails before it sends
  anything. The turn says so and gives the reason.
- `./verify.sh`: lint, strict types, conformance, a differential test against the TypeScript
  reference, property tests, browser tests in Chromium, a dependency audit and the package build.
