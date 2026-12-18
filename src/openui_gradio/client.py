# SPDX-License-Identifier: MIT
"""Stream OpenUI Lang from any OpenAI-compatible endpoint: the OpenUI Gateway by default.

The conversation goes to the model as the spec describes (prompt.md, section 6): earlier answers as
their program text, clicks as the next user turn with ``context and form values = <json>``, and the
error list of the previous answer so the model can correct itself. With tool specs, the model may
call the tools first to see the real data shape, then writes ``Query(...)`` statements that the
renderer keeps live.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from .lang.message import parse_message
from .lang.queries import call_tool

GATEWAY_URL = "https://api.thesys.dev/v1"
DEFAULT_MODEL = "openai/gpt-6.2-sol"
# Free on the OpenUI Gateway (about 100 calls a day). On 18 Dec 2026 it answered the Hindi demo question
# with its first chunk at 5.2 s, done at 8.1 s, one tool call and 0 OpenUI Lang errors.
GATEWAY_DEFAULT_MODEL = "google/gemini-3.6-flash-free"
MAX_TOOL_ROUNDS = 3
MAX_TOOL_RESULT_CHARS = 12_000


class ModelError(RuntimeError):
    """The model endpoint refused or stopped the answer (a quota, credits, a bad model id)."""


QUOTA_WORDS = ("free-model requests", "quota", "rate limit", "too many requests")


def is_quota_error(error: BaseException) -> bool:
    """The endpoint said this account is out of requests for now (HTTP 429, or the Gateway's daily
    free-model limit, which it reports inside a 200 stream)."""
    message = str(error).lower()
    return "http 429" in message or any(word in message for word in QUOTA_WORDS)


@dataclass
class Config:
    """Where answers come from. ``from_env`` reads THESYS_API_KEY (the OpenUI Gateway), else
    OPENAI_API_KEY with OPENAI_BASE_URL, and OPENUI_MODEL. Keys stay in the environment."""

    base_url: str = GATEWAY_URL
    api_key: str | None = None
    model: str = DEFAULT_MODEL
    temperature: float = 0.3
    max_tokens: int = 6000
    timeout: float = 120.0
    extra_headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, model: str | None = None) -> Config:
        if os.environ.get("THESYS_API_KEY"):
            return cls(
                GATEWAY_URL,
                os.environ["THESYS_API_KEY"],
                model or os.environ.get("OPENUI_MODEL", GATEWAY_DEFAULT_MODEL),
            )
        if os.environ.get("OPENAI_API_KEY"):
            return cls(
                os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1",
                os.environ["OPENAI_API_KEY"],
                model or os.environ.get("OPENUI_MODEL", DEFAULT_MODEL),
            )
        return cls(model=model or os.environ.get("OPENUI_MODEL", DEFAULT_MODEL))

    @property
    def ready(self) -> bool:
        return bool(self.api_key)


def user_message(text: str, context: Any = None) -> str:
    """A user turn as the reference client sends it (prompt.md, section 6.3)."""
    if context is None:
        return text
    return f"{text}\ncontext and form values = {json.dumps(context, ensure_ascii=False, default=str)}"


def history(turns: Sequence[Any], system: str) -> list[dict[str, Any]]:
    """Messages for the next request from the conversation's turns (the last one has no answer yet)."""
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    feedback: list[dict[str, Any]] = []
    for turn in turns:
        if turn.user is not None:
            content = user_message(turn.user, turn.user_context)
            if feedback:
                content += "\n\nThe previous answer had these errors; fix them if they still apply: " + json.dumps(
                    feedback
                )
                feedback = []
            messages.append({"role": "user", "content": content})
        if turn.text:
            messages.append({"role": "assistant", "content": parse_message(turn.text).content})
            feedback = [e for e in turn.runtime.errors() if e.get("severity") != "warning"][:20]
    return messages


def _functions(tool_specs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for t in tool_specs:
        if isinstance(t, Mapping) and t.get("name"):
            out.append(
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t.get("description") or "",
                        "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
                    },
                }
            )
    return out


class OpenAIStream:
    """Streams one answer. Iterating yields text pieces as they arrive."""

    def __init__(self, config: Config | None = None, client: httpx.Client | None = None) -> None:
        self.config = config or Config.from_env()
        self._client = client

    def _post(self, body: dict[str, Any]) -> Any:
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "openui-gradio/0.1",
            **self.config.extra_headers,
        }
        client = self._client or httpx.Client(timeout=self.config.timeout)
        return client.stream("POST", self.config.base_url.rstrip("/") + "/chat/completions", json=body, headers=headers)

    def stream(
        self,
        messages: list[dict[str, Any]],
        tools: Mapping[str, Callable[..., Any]] | None = None,
        tool_specs: Sequence[Mapping[str, Any]] | None = None,
        on_tool: Callable[[str, Any], None] | None = None,
    ) -> Iterator[str]:
        if not self.config.ready:
            raise RuntimeError("No model key: set THESYS_API_KEY (OpenUI Gateway) or OPENAI_API_KEY")
        messages = list(messages)
        functions = _functions(tool_specs or []) if tools else []
        for _round in range(MAX_TOOL_ROUNDS + 1):
            body: dict[str, Any] = {
                "model": self.config.model,
                "messages": messages,
                "stream": True,
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
            }
            if functions and _round < MAX_TOOL_ROUNDS:
                body["tools"] = functions
            calls: dict[int, dict[str, Any]] = {}
            with self._post(body) as resp:
                if resp.status_code >= 400:
                    detail = resp.read().decode("utf-8", "replace")[:300]
                    raise RuntimeError(f"model endpoint answered HTTP {resp.status_code}: {detail}")
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    error = event.get("error")
                    if error:  # gateways report quota and credit errors inside a 200 stream
                        message = error.get("message") if isinstance(error, dict) else str(error)
                        raise ModelError(str(message or "the model endpoint reported an error")[:300])
                    for choice in event.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield delta["content"]
                        for tc in delta.get("tool_calls") or []:
                            slot = calls.setdefault(int(tc.get("index", 0)), {"id": "", "name": "", "arguments": ""})
                            slot["id"] = tc.get("id") or slot["id"]
                            fn = tc.get("function") or {}
                            slot["name"] += fn.get("name") or ""
                            slot["arguments"] += fn.get("arguments") or ""
            if not calls:
                return
            # The model looked at the data first: run each tool and continue.
            messages.append(
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": c["id"] or f"call_{i}",
                            "type": "function",
                            "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
                        }
                        for i, c in sorted(calls.items())
                    ],
                }
            )
            for i, c in sorted(calls.items()):
                try:
                    args = json.loads(c["arguments"] or "{}")
                    result = call_tool(tools or {}, c["name"], args if isinstance(args, dict) else {})
                except Exception as e:  # the model sees the failure and writes the UI anyway
                    result = {"error": str(e)}
                if on_tool is not None:
                    on_tool(c["name"], result)
                content = json.dumps(result, ensure_ascii=False, default=str)[:MAX_TOOL_RESULT_CHARS]
                messages.append({"role": "tool", "tool_call_id": c["id"] or f"call_{i}", "content": content})


@dataclass
class Replay:
    """A recorded answer streamed back with its original chunks and timing."""

    text: str
    chunks: list[str]
    ms: list[int]
    model: str
    speed: float = 1.0

    max_pause: float = 1.0  # seconds: a longer pause in the recording is cut to this

    def stream(self) -> Iterator[str]:
        """The chunks at their recorded times. Pauses longer than ``max_pause`` (a model thinking
        before its first token, a tool call) are cut to ``max_pause``; nothing else is changed."""
        start = time.monotonic()
        cut = previous = 0.0
        for chunk, at in zip(self.chunks, self.ms, strict=False):
            when = at / 1000 / self.speed
            cut += max(0.0, when - previous - self.max_pause)
            previous = when
            wait = when - cut - (time.monotonic() - start)
            if wait > 0:
                time.sleep(wait)
            yield chunk


def load_replays(path: str | os.PathLike[str]) -> dict[str, Replay]:
    """Recorded answers keyed by their prompt (JSON lines from tests/corpus/record_answers.py)."""
    out: dict[str, Replay] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            out.setdefault(rec["user"].strip().lower(), Replay(rec["text"], rec["chunks"], rec["ms"], rec["model"]))
    return out
