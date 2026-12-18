# SPDX-License-Identifier: MIT
"""Monid's catalog of pay-per-call data tools as tools for OpenUI programs.

    import openui_gradio as og
    from openui_gradio.monid import Monid

    monid = Monid.from_env()  # MONID_API_KEY
    og.Chat(tools=monid.tools(), tool_specs=monid.specs()).launch(css=og.CSS)

While it writes an answer the model can search Monid (``monid_discover``) and read an endpoint's input
and price (``monid_inspect``); both are free. It then writes ``Query("monid_run", {...})`` statements:
the renderer runs them when the answer is complete and again when an input they read changes, so a
filter reruns the live call with no model call.

``monid_run`` is the only paid call and it is guarded, because the model picks the endpoint:

- endpoints that act in the world (send messages, place calls, post mail) are refused;
- only prices that can be bounded before the call (per call, or per result times the limit) are run;
- a call that would cost more than ``max_price_usd`` is refused, priced from Monid's own inspect data;
- a call that no longer fits in ``budget_usd`` for the UTC day is refused, counted from what Monid billed;
- identical calls within ``cache_seconds`` are answered from a cache and cost nothing.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

import httpx

API = "https://api.monid.ai"
TERMINAL = {"COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"}
# Endpoints that change something outside the call: never run for a model.
DENY_CATEGORIES = frozenset(
    {
        "sms",
        "agentic-phone",
        "agentic-email",
        "physical-mail",
        "email-sending",
        "messaging",
        "payments",
        "phone-calls",
        "voice-calls",
        "social-posting",
    }
)
DENY_WORDS = frozenset(
    {
        "send",
        "place",
        "call",
        "calls",
        "create",
        "delete",
        "remove",
        "update",
        "upload",
        "order",
        "buy",
        "purchase",
        "book",
        "transfer",
        "pay",
        "publish",
        "tweet",
        "reply",
        "invite",
        "subscribe",
        "provision",
        "release",
        "verify-number",
    }
)
MAX_OUTPUT_CHARS = 400_000
# Prices we can bound before the call: a flat price, or a price per returned result times the limit asked for.
PRICED = frozenset({"PER_CALL", "PER_RESULT", "FREE"})


class MonidError(RuntimeError):
    """Monid refused or failed a call, or a guard stopped it. The message is safe to show."""


def _words(endpoint: str) -> set[str]:
    return {w for w in re.split(r"[/_.\-{}]+", endpoint.lower()) if w}


def _price(price: Any) -> tuple[str, float]:
    if not isinstance(price, Mapping):
        return "UNKNOWN", float("inf")
    amount = price.get("amount")
    raw = amount.get("value") if isinstance(amount, Mapping) else None
    try:
        value = float(raw) if raw is not None else float("inf")
    except (TypeError, ValueError):
        value = float("inf")
    return str(price.get("type") or "UNKNOWN"), value


LIMIT_KEYS = frozenset({"limit", "maxitems", "max_items", "per_page", "count", "num", "n"})


def _limit_of(value: Any) -> int | None:
    """The largest ``limit``-like number in a run input (results requested)."""
    found: list[int] = []

    def walk(v: Any) -> None:
        if isinstance(v, Mapping):
            for k, x in v.items():
                if (
                    isinstance(k, str)
                    and k.lower() in LIMIT_KEYS
                    and isinstance(x, (int, float))
                    and not isinstance(x, bool)
                ):
                    found.append(int(x))
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(value)
    return max(found) if found else None


class Monid:
    def __init__(
        self,
        api_key: str,
        *,
        max_price_usd: float = 0.01,
        budget_usd: float = 0.25,
        cache_seconds: float = 600.0,
        allow_categories: Iterable[str] | None = None,
        timeout: float = 60.0,
        base_url: str = API,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not api_key:
            raise ValueError("a Monid API key is needed (MONID_API_KEY)")
        self._key = api_key
        self.max_price_usd = max_price_usd
        self.budget_usd = budget_usd
        self.cache_seconds = cache_seconds
        self.allow_categories = frozenset(allow_categories) if allow_categories else None
        self.timeout = timeout
        self.base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout)
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}
        self._inspected: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
        self._day = ""
        self.spent_usd = 0.0
        self.calls = 0

    @classmethod
    def from_env(cls, **kwargs: Any) -> Monid:
        return cls(os.environ.get("MONID_API_KEY", ""), **kwargs)

    # ── HTTP ──
    def _http(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        try:
            r = self._client.request(
                method,
                self.base_url + path,
                json=body,
                headers={"Authorization": f"Bearer {self._key}", "User-Agent": "openui-gradio"},
            )
        except httpx.HTTPError as e:
            raise MonidError(f"Monid did not answer ({type(e).__name__})") from None
        try:
            data = r.json()
        except ValueError:
            data = None
        return r.status_code, data

    @staticmethod
    def _message(data: Any, status: int) -> str:
        message = data.get("message") if isinstance(data, Mapping) else None
        return message[:300] if isinstance(message, str) else f"Monid answered HTTP {status}"

    # ── free calls ──
    def discover(self, args: Mapping[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()[:300]
        if not query:
            raise MonidError("discover needs a query, such as 'hacker news top stories'")
        status, data = self._http("POST", "/v1/discover", {"query": query, "limit": 10})
        if status != 200 or not isinstance(data, Mapping):
            raise MonidError(self._message(data, status))
        results = []
        for e in data.get("results") or []:
            if not isinstance(e, Mapping):
                continue
            kind, value = _price(e.get("price"))
            refused = self._refusal(
                str(e.get("provider", "")),
                str(e.get("endpoint", "")),
                set(e.get("tags") or []),
                kind,
                value,
                None,
                categories=None,
            )
            if refused:
                continue
            results.append(
                {
                    "provider": e.get("provider"),
                    "endpoint": e.get("endpoint"),
                    "description": str(e.get("description") or "")[:300],
                    "run_price_usd": value,
                    "price_type": kind,
                    "score": round(float(e.get("score") or 0), 3),
                }
            )
        return {"results": results[:8]}

    def inspect(self, args: Mapping[str, Any]) -> dict[str, Any]:
        provider, endpoint = str(args.get("provider") or ""), str(args.get("endpoint") or "")
        info = self._inspect(provider, endpoint)
        kind, value = _price(info.get("price"))
        metrics = info.get("metrics")
        runtime = metrics.get("runTimeMs") if isinstance(metrics, Mapping) else None
        p50 = runtime.get("p50") if isinstance(runtime, Mapping) else None
        return {
            "provider": provider,
            "endpoint": endpoint,
            # Monid's summary names the fields each result has: the program reads them by these names
            "summary": str(info.get("summary") or "")[:1500],
            "description": str(info.get("description") or "")[:600],
            "input": info.get("input") or {},
            "how_to_run": (
                "Call monid_run with this provider and endpoint and an input shaped exactly like `input` "
                "here, each field under its key: {queryParams: {...}} or {body: {...}}. It returns "
                "{output: <the endpoint's data>} and `summary` names the fields in it. Call monid_run "
                "once now with a small limit (3) to see the real field names, then write "
                'Query("monid_run", ...) that reads exactly those names.'
            ),
            "run_price_usd": value,
            "price_type": kind,
            "typical_seconds": round(p50 / 1000, 1) if isinstance(p50, (int, float)) else None,
            "notes": info.get("notes"),
            "categories": info.get("categories") or [],
        }

    def _inspect(self, provider: str, endpoint: str) -> dict[str, Any]:
        if not provider or not endpoint:
            raise MonidError("inspect needs a provider and an endpoint from monid_discover")
        now = self._clock()
        cached = self._inspected.get((provider, endpoint))
        if cached and now - cached[0] < 3600:
            return cached[1]
        status, data = self._http("POST", "/v1/inspect", {"provider": provider, "endpoint": endpoint})
        if status != 200 or not isinstance(data, Mapping):
            raise MonidError(self._message(data, status))
        info = dict(data)
        self._inspected[(provider, endpoint)] = (now, info)
        return info

    # ── the guards ──
    def _refusal(
        self,
        provider: str,
        endpoint: str,
        tags: set[str],
        kind: str,
        value: float,
        inp: Any,
        categories: Iterable[str] | None,
    ) -> str:
        cats = {str(c).lower() for c in categories or []} | {str(t).lower() for t in tags}
        if cats & DENY_CATEGORIES or _words(endpoint) & DENY_WORDS:
            return f"{provider} {endpoint} acts outside the answer (it sends, posts or buys), so it is not run here"
        if self.allow_categories is not None and categories is not None and not (cats & self.allow_categories):
            return f"{provider} {endpoint} is outside the categories this app allows"
        if kind not in PRICED:
            return f"{provider} {endpoint} is priced {kind.lower()}, which this app cannot bound before the call"
        estimate = self._estimate(kind, value, inp)
        if not estimate <= self.max_price_usd:
            cap = self.max_price_usd
            return f"{provider} {endpoint} costs about ${estimate:.4f} a call, over this app's ${cap:.4f} cap"
        return ""

    @staticmethod
    def _estimate(kind: str, value: float, inp: Any) -> float:
        """The most a call can cost: its flat price, or its price per result times the results asked for."""
        return value * (_limit_of(inp) or 20) if kind == "PER_RESULT" else value

    def _budget_left(self) -> float:
        today = time.strftime("%Y-%m-%d", time.gmtime(self._clock()))
        if today != self._day:
            self._day, self.spent_usd = today, 0.0
        return self.budget_usd - self.spent_usd

    # ── the paid call ──
    def run(self, args: Mapping[str, Any]) -> dict[str, Any]:
        provider, endpoint = str(args.get("provider") or ""), str(args.get("endpoint") or "")
        given = args.get("input")
        inp: dict[str, Any] = dict(given) if isinstance(given, Mapping) else {}
        key = json.dumps([provider, endpoint, inp], sort_keys=True, default=str)
        with self._lock:
            hit = self._cache.get(key)
            if hit and self._clock() - hit[0] < self.cache_seconds:
                return {**hit[1], "cached": True}
        info = self._inspect(provider, endpoint)
        kind, value = _price(info.get("price"))
        refused = self._refusal(
            provider, endpoint, set(info.get("tags") or []), kind, value, inp, categories=info.get("categories") or []
        )
        if refused:
            raise MonidError(refused)
        estimate = self._estimate(kind, value, inp)
        with self._lock:
            if estimate > self._budget_left():
                raise MonidError(f"today's ${self.budget_usd:.2f} Monid budget for this app is used up")
        started = self._clock()
        status, data = self._http("POST", "/v1/run", {"provider": provider, "endpoint": endpoint, "input": dict(inp)})
        if status == 202 and isinstance(data, Mapping) and data.get("runId"):
            data = self._wait(str(data["runId"]))
        elif status >= 400 and not (isinstance(data, Mapping) and data.get("status")):
            raise MonidError(self._message(data, status))
        if not isinstance(data, Mapping):
            raise MonidError("Monid sent no result")
        run_status = str(data.get("status") or "")
        if run_status != "COMPLETED":
            raise MonidError(
                f"the Monid run ended {run_status.lower() or 'without a result'}: {data.get('reason') or ''}".strip(
                    ": "
                )
            )
        provider_status = int((data.get("providerResponse") or {}).get("httpStatus") or 200)
        cost = self._cost(data, kind, value, inp)
        with self._lock:
            self.spent_usd += cost
            self.calls += 1
        if provider_status >= 400:
            raise MonidError(f"{provider} answered HTTP {provider_status} (not billed)")
        output = data.get("output")
        if len(json.dumps(output, default=str)) > MAX_OUTPUT_CHARS:
            raise MonidError("the result is too large to show; ask for fewer items")
        result = {
            "output": output,
            "provider": provider,
            "endpoint": endpoint,
            "price_usd": round(cost, 6),
            "ms": round((self._clock() - started) * 1000),
            "cached": False,
        }
        with self._lock:
            self._cache[key] = (self._clock(), result)
            for k in [k for k, (t, _) in self._cache.items() if self._clock() - t >= self.cache_seconds]:
                del self._cache[k]
        return result

    def _wait(self, run_id: str) -> Any:
        deadline = self._clock() + self.timeout
        delay = 1.0
        while self._clock() < deadline:
            time.sleep(delay)
            delay = min(delay * 1.5, 4.0)
            status, data = self._http("GET", f"/v1/runs/{run_id}")
            if status == 200 and isinstance(data, Mapping) and data.get("status") in TERMINAL:
                return data
        self._http("POST", f"/v1/runs/{run_id}/stop")
        raise MonidError("the Monid run took too long and was stopped")

    @staticmethod
    def _cost(data: Mapping[str, Any], kind: str, value: float, inp: Any) -> float:
        billing = data.get("billing")
        actual = billing.get("actualCost") if isinstance(billing, Mapping) else None
        actual = actual if isinstance(actual, Mapping) else None
        if actual and isinstance(actual.get("value"), (int, float)):
            unit = str(actual.get("unit") or "MICRO_DOLLAR")
            return float(actual["value"]) / (1_000_000 if unit == "MICRO_DOLLAR" else 1)
        units = data.get("billedUnits")
        if isinstance(units, (int, float)) and value != float("inf"):
            return float(units) * value
        return value * (_limit_of(inp) or 20) if kind == "PER_RESULT" else (0.0 if value == float("inf") else value)

    # ── for Render and Chat ──
    def tools(self) -> dict[str, Callable[[dict[str, Any]], Any]]:
        return {"monid_discover": self.discover, "monid_inspect": self.inspect, "monid_run": self.run}

    def specs(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "monid_discover",
                "description": (
                    "Search Monid's catalog of live data endpoints (web, news, Hacker News, GitHub, Reddit, "
                    "shopping, weather and more). Free. Use it while writing the answer to find an endpoint."
                ),
                "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
                "outputSchema": {
                    "type": "object",
                    "properties": {
                        "results": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "provider": {"type": "string"},
                                    "endpoint": {"type": "string"},
                                    "description": {"type": "string"},
                                    "run_price_usd": {"type": "number"},
                                },
                            },
                        }
                    },
                },
            },
            {
                "name": "monid_inspect",
                "description": "Read one Monid endpoint's input fields, price and notes before running it. Free.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"provider": {"type": "string"}, "endpoint": {"type": "string"}},
                    "required": ["provider", "endpoint"],
                },
                "outputSchema": {
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string"},
                        "input": {"type": "object"},
                        "how_to_run": {"type": "string"},
                        "run_price_usd": {"type": "number"},
                    },
                },
            },
            {
                "name": "monid_run",
                "description": (
                    f"Run a Monid endpoint and return its live data under `output`. Paid per call "
                    f"(capped at ${self.max_price_usd:.4f}); identical calls are cached for "
                    f"{int(self.cache_seconds // 60)} minutes. Use it in Query(...) so filters rerun it. "
                    "Shape `input` exactly as monid_inspect shows, e.g. {queryParams: {...}}."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "provider": {"type": "string"},
                        "endpoint": {"type": "string"},
                        "input": {"type": "object"},
                    },
                    "required": ["provider", "endpoint"],
                },
                "outputSchema": {
                    "type": "object",
                    "properties": {
                        "output": {},
                        "price_usd": {"type": "number"},
                        "cached": {"type": "boolean"},
                        "ms": {"type": "number"},
                    },
                },
            },
        ]


__all__ = ["DENY_CATEGORIES", "Monid", "MonidError"]
