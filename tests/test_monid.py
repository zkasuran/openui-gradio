# SPDX-License-Identifier: MIT
"""Monid as a Query source: the guards around the one paid call, against a mocked Monid API."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from openui_gradio.monid import Monid, MonidError

ENDPOINTS: dict[tuple[str, str], dict[str, Any]] = {
    ("litescrape", "/hackernews/stories"): {
        "price": {"type": "PER_CALL", "amount": {"value": 0.00015, "currency": "USD"}},
        "categories": ["hackernews", "litescrape"],
        "description": "Ranked Hacker News stories",
        "summary": "Read one of Hacker News's ranked story feeds. Returns stories (id, by, title, url, score).",
        "metrics": {"status": "healthy", "runTimeMs": {"p50": 6065, "p95": 12460}},
        "input": {
            "queryParams": {"type": "object", "properties": {"feed": {"type": "string"}, "limit": {"type": "integer"}}}
        },
    },
    ("saperly", "/send-messages"): {
        "price": {"type": "PER_CALL", "amount": {"value": 0.02, "currency": "USD"}},
        "categories": ["saperly", "sms"],
    },
    ("serpapi", "/google/shopping"): {
        "price": {"type": "PER_CALL", "amount": {"value": 0.015, "currency": "USD"}},
        "categories": ["google-shopping"],
    },
    ("everyinfra", "/reddit/subreddit_posts"): {
        "price": {"type": "PER_RESULT", "amount": {"value": 0.000556, "currency": "USD"}},
        "categories": ["reddit"],
    },
    ("anyapi", "/reddit.subreddit_posts"): {
        "price": {"type": "PER_UNIT_MATRIX", "amount": {"value": 0.00032, "currency": "USD"}},
        "categories": ["reddit"],
    },
    ("apify", "/slow/actor"): {
        "price": {"type": "PER_CALL", "amount": {"value": 0.001, "currency": "USD"}},
        "categories": ["web-scraping"],
    },
    ("pdl", "/person/enrich"): {
        "price": {"type": "PER_CALL", "amount": {"value": 0.003, "currency": "USD"}},
        "categories": ["people"],
    },
    ("bulk", "/everything"): {
        "price": {"type": "PER_CALL", "amount": {"value": 0.001, "currency": "USD"}},
        "categories": ["web-scraping"],
    },
}


class FakeMonid:
    """Answers /v1/discover, /v1/inspect, /v1/run and /v1/runs/:id like the documented API."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []
        self.polls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.monid.ai"  # the key goes to Monid and nowhere else
        assert request.headers["authorization"] == "Bearer monid_test"
        body = json.loads(request.content or b"null")
        path = request.url.path
        if path == "/v1/discover":
            results = [
                {
                    "provider": p,
                    "endpoint": e,
                    "description": d.get("description", ""),
                    "score": 0.9,
                    "tags": [],
                    "price": d["price"],
                }
                for (p, e), d in ENDPOINTS.items()
            ]
            return httpx.Response(200, json={"results": results, "query": body["query"], "count": len(results)})
        if path == "/v1/inspect":
            info = ENDPOINTS.get((body["provider"], body["endpoint"]))
            return (
                httpx.Response(200, json={**info, **body})
                if info
                else httpx.Response(404, json={"code": 404, "message": "Not found"})
            )
        if path == "/v1/run":
            self.runs.append(body)
            if body["endpoint"] == "/slow/actor":
                return httpx.Response(202, json={"runId": "01SLOW", "status": "READY"})
            if body["endpoint"] == "/person/enrich":
                return httpx.Response(
                    404,
                    json={
                        "status": "COMPLETED",
                        "output": None,
                        "providerResponse": {"httpStatus": 404},
                        "billedUnits": 0,
                    },
                )
            output: Any = {"stories": [{"title": "OpenUI in Gradio", "score": 375}]}
            if body["endpoint"] == "/everything":
                output = {"page": "x" * 500_000}
            return httpx.Response(
                200,
                json={
                    "status": "COMPLETED",
                    "output": output,
                    "providerResponse": {"httpStatus": 200},
                    "billing": {"actualCost": {"value": 150, "unit": "MICRO_DOLLAR"}},
                    "billedUnits": 1,
                },
            )
        if path == "/v1/runs/01SLOW":
            self.polls += 1
            done = self.polls >= 2
            return httpx.Response(
                200,
                json={
                    "status": "COMPLETED" if done else "RUNNING",
                    "output": {"rows": [1, 2]} if done else None,
                    "providerResponse": {"httpStatus": 200},
                    "billedUnits": 1,
                },
            )
        return httpx.Response(404, json={"code": 404, "message": "Not found"})


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeMonid:
    monkeypatch.setattr("openui_gradio.monid.time.sleep", lambda s: None)
    return FakeMonid()


def make(fake: FakeMonid, **kwargs: Any) -> Monid:
    return Monid("monid_test", client=httpx.Client(transport=httpx.MockTransport(fake)), **kwargs)


def test_discover_hides_endpoints_that_act_outside_the_answer(fake: FakeMonid) -> None:
    found = make(fake).discover({"query": "anything"})["results"]
    names = {r["endpoint"] for r in found}
    assert "/send-messages" not in names
    assert "/hackernews/stories" in names
    assert all("run_price_usd" in r for r in found)


def test_inspect_gives_the_model_the_field_names_and_how_to_call(fake: FakeMonid) -> None:
    info = make(fake).inspect({"provider": "litescrape", "endpoint": "/hackernews/stories"})
    assert "score" in info["summary"]
    assert "feed" in info["input"]["queryParams"]["properties"]
    assert info["run_price_usd"] == pytest.approx(0.00015)
    assert info["typical_seconds"] == pytest.approx(6.1)
    assert "small limit" in info["how_to_run"]


def test_run_returns_live_output_with_its_price(fake: FakeMonid) -> None:
    monid = make(fake)
    result = monid.run(
        {"provider": "litescrape", "endpoint": "/hackernews/stories", "input": {"queryParams": {"feed": "top"}}}
    )
    assert result["output"]["stories"][0]["score"] == 375
    assert result["price_usd"] == pytest.approx(0.00015)
    assert result["cached"] is False
    assert fake.runs == [
        {"provider": "litescrape", "endpoint": "/hackernews/stories", "input": {"queryParams": {"feed": "top"}}}
    ]


def test_identical_calls_are_cached_and_free(fake: FakeMonid) -> None:
    monid = make(fake)
    args = {"provider": "litescrape", "endpoint": "/hackernews/stories", "input": {"queryParams": {"feed": "top"}}}
    monid.run(args)
    again = monid.run(args)
    assert again["cached"] is True
    assert len(fake.runs) == 1
    assert monid.spent_usd == pytest.approx(0.00015)


@pytest.mark.parametrize(
    ("provider", "endpoint", "why"),
    [
        ("saperly", "/send-messages", "acts outside"),
        ("serpapi", "/google/shopping", "over this app's"),
        ("anyapi", "/reddit.subreddit_posts", "cannot bound"),
    ],
)
def test_guards_refuse_before_any_paid_call(fake: FakeMonid, provider: str, endpoint: str, why: str) -> None:
    with pytest.raises(MonidError, match=why):
        make(fake, max_price_usd=0.01).run({"provider": provider, "endpoint": endpoint, "input": {}})
    assert fake.runs == []


def test_a_per_result_price_is_bounded_by_the_limit_asked_for(fake: FakeMonid) -> None:
    monid = make(fake, max_price_usd=0.01)
    ok = {"provider": "everyinfra", "endpoint": "/reddit/subreddit_posts", "input": {"body": {"limit": 10}}}
    monid.run(ok)  # 10 x $0.000556 = $0.0056
    with pytest.raises(MonidError, match="over this app's"):
        monid.run({**ok, "input": {"body": {"limit": 50}}})  # $0.0278


def test_the_daily_budget_stops_paid_calls(fake: FakeMonid) -> None:
    monid = make(fake, budget_usd=0.0002)
    monid.run({"provider": "litescrape", "endpoint": "/hackernews/stories", "input": {"queryParams": {"feed": "top"}}})
    with pytest.raises(MonidError, match="budget"):
        monid.run(
            {"provider": "litescrape", "endpoint": "/hackernews/stories", "input": {"queryParams": {"feed": "new"}}}
        )
    assert len(fake.runs) == 1


def test_async_runs_are_polled_to_completion(fake: FakeMonid) -> None:
    result = make(fake).run({"provider": "apify", "endpoint": "/slow/actor", "input": {}})
    assert result["output"] == {"rows": [1, 2]}
    assert fake.polls == 2


def test_a_provider_miss_is_an_error_and_not_billed(fake: FakeMonid) -> None:
    monid = make(fake)
    with pytest.raises(MonidError, match="404"):
        monid.run({"provider": "pdl", "endpoint": "/person/enrich", "input": {}})
    assert monid.spent_usd == 0


def test_an_oversized_result_is_refused(fake: FakeMonid) -> None:
    with pytest.raises(MonidError, match="too large"):
        make(fake).run({"provider": "bulk", "endpoint": "/everything", "input": {}})


def test_the_specs_name_three_tools_for_the_prompt(fake: FakeMonid) -> None:
    monid = make(fake)
    assert [s["name"] for s in monid.specs()] == ["monid_discover", "monid_inspect", "monid_run"]
    assert set(monid.tools()) == {"monid_discover", "monid_inspect", "monid_run"}


def test_a_query_reruns_monid_when_the_program_state_changes(fake: FakeMonid) -> None:
    """The point of a Query: changing $feed reruns the live call, with no model call."""
    from openui_gradio.lang.runtime import Runtime
    from openui_gradio.libraries import standard_library

    monid = make(fake)
    program = (
        '$feed = "top"\n'
        'root = Stack([Table([Col("Story", hn.output.stories.title)])])\n'
        'hn = Query("monid_run", {provider: "litescrape", endpoint: "/hackernews/stories", '
        "input: {queryParams: {feed: $feed, limit: 10}}}, {output: {stories: []}})\n"
    )
    rt = Runtime(standard_library(), tools=monid.tools())
    rt.update(program, streaming=False)
    assert [r["input"]["queryParams"]["feed"] for r in fake.runs] == ["top"]
    rt.store.set("$feed", "new")
    rt.sync()
    assert [r["input"]["queryParams"]["feed"] for r in fake.runs] == ["top", "new"]
