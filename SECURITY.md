# Security

openui-gradio draws whatever a model writes, so it treats every answer as untrusted input. Each row
below names an attack, the defence and the test that proves it. `./verify.sh` runs all of them.

| Attack | Defence | Test |
|---|---|---|
| Model text injects HTML or script through Markdown | Text shown as plain text is Markdown-escaped. Props that are Markdown by design go through Gradio's sanitizer, which is on for every `gr.Markdown` the renderer makes. | `tests/test_security.py::test_model_text_cannot_inject_markdown_or_html`, `tests/test_render.py::test_markdown_from_the_model_is_sanitized` |
| `javascript:`, `data:`, `file:` or relative URLs in `@OpenUrl`, links and images | Only `http` and `https` URLs of at most 2,048 characters pass. SVG images are refused. `@OpenUrl` opens a safe URL with `noopener` and nothing else. | `test_unsafe_urls_are_refused`, `test_safe_urls_pass_and_svg_images_do_not`, `test_open_url_opens_only_safe_urls` |
| Server-side request forgery through image components (cloud metadata, the private network) | Images reach the page as URLs for the browser to load. The server makes no request for them. | `test_images_are_never_fetched_by_the_server` (a local server counts requests: 0) |
| A program calls a tool the app never registered | Only the Python functions passed to `Render` or `Chat` can run. Any other name reports `tool-not-found` and stops the action. | `test_tool_names_outside_the_registry_are_not_called`, conformance case `actions/008-tool-not-found-stops-plan` |
| Data posing as a custom action | A custom action runs only from a real `@Name(...)` call in the program. A tool result shaped like an action step is dropped. | conformance cases in `actions/` and the differential test, which compares every action plan with the reference |
| Oversized answers | Answers are cut at 400,000 characters. One answer draws at most 1,500 components and a table at most 500 rows. | `test_oversized_answers_are_cut`, `test_component_count_is_capped`, `test_table_rows_are_capped` |
| Deep nesting to exhaust the stack | Answers nested deeper than 96 levels are refused before parsing. A parser failure becomes a reported error, never a crash. | `test_deep_nesting_is_refused_without_a_crash`, `test_the_core_reports_deep_nesting_as_an_error` |
| A `@ToAssistant` loop that keeps calling the model | Actions run only when a person clicks. They wait until the answer has finished streaming. | `test_actions_run_only_on_a_click`, `test_actions_wait_for_the_stream_to_end` |
| Malformed answers that crash the server | The runtime and the renderer accept any text. | `tests/test_properties.py::test_no_input_breaks_the_runtime` (400 random programs), `test_no_input_breaks_the_renderer` (60) |
| A model runs a paid Monid endpoint that acts in the world (sends a text, places a call, posts a letter) | `Monid.run` refuses an endpoint whose categories or path words name a side effect before any paid call. `monid_discover` never shows one to the model. | `tests/test_monid.py::test_guards_refuse_before_any_paid_call`, `test_discover_hides_endpoints_that_act_outside_the_answer` |
| A model runs up a bill through Monid | Only prices known before the call run: a price per call or a price per result times the limit asked for. A call over the per-call cap ($0.01 by default) or over the UTC day's budget ($0.25 by default) is refused. Identical calls within 10 minutes come from a cache and cost nothing. A provider miss is reported and not billed. | `test_guards_refuse_before_any_paid_call`, `test_a_per_result_price_is_bounded_by_the_limit_asked_for`, `test_the_daily_budget_stops_paid_calls`, `test_identical_calls_are_cached_and_free`, `test_a_provider_miss_is_an_error_and_not_billed` |
| A tool result too large to draw | A Monid result over 400,000 characters is refused and the answer is asked to request fewer items. A tool result sent back to the model is cut at 12,000 characters. | `test_an_oversized_result_is_refused`, `tests/test_chat.py::test_a_tool_result_sent_back_to_the_model_is_cut` |

## Keys

The model key is read from the environment (`THESYS_API_KEY`, else `OPENAI_API_KEY` with
`OPENAI_BASE_URL`) and is never logged, rendered or sent anywhere but the configured endpoint. On a
Hugging Face Space it is a Space secret. The Monid key (`MONID_API_KEY`) is sent only to
`api.monid.ai`, which every Monid test asserts. `./verify.sh` fails if a key-shaped string or a home path
is committed.

## Reporting a vulnerability

Open a private advisory at https://github.com/zkasuran/openui-gradio/security/advisories/new. You
will get an answer within 72 hours.
