# SPDX-License-Identifier: MIT
"""Record real streamed OpenUI Lang answers from models, with their real chunk boundaries.

The answers are the corpus for the differential test (every streamed state compared with the
TypeScript reference) and for the demo's replay mode. Each record keeps the exact chunks as they
arrived and their arrival times, so a replay streams at the model's own pace.

    python tests/corpus/record_answers.py --out tests/corpus/answers.jsonl --model openai/gpt-6.2-sol

The key is read from RECORD_API_KEY, else GMI_API_KEY, else the HQ .env. It is never printed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from openui_gradio.lang.prompt import generate_system_prompt  # noqa: E402

DATA = ROOT / "src" / "openui_gradio" / "libraries" / "data"

REQUESTS = [
    # dashboards and data
    "Show a sales dashboard for Q3: revenue, orders, average order value, a monthly revenue chart "
    "and the top five products.",
    "Compare iPhone 17, Pixel 11 and Galaxy S27 on price, battery, camera and weight.",
    "Give me a weekly workout plan for a beginner who can train three days a week.",
    "Plan a three day trip to Kyoto in April with a budget of 900 dollars.",
    "Show the population of the ten largest cities in India as a bar chart with a table.",
    "Make a monthly household budget for a family of four earning 6,000 dollars a month.",
    "Track my reading: five books I'm reading with progress, pages left and a pie chart by genre.",
    "Explain how a solar panel works in four steps with a diagram-like layout.",
    "Show server health for five services with status tags, latency and an uptime chart.",
    "Create a recipe card for masala chai for 4 cups with ingredients and steps.",
    "Compare three savings accounts by interest rate, minimum balance and fees, and recommend one.",
    "Give a summary of the 2026 football league table: top six teams, points, goal difference.",
    "Make a study schedule for the next 7 days for a physics exam, 3 hours a day.",
    "Show a portfolio overview: 60% stocks, 30% bonds, 10% cash, with a chart and returns by year.",
    "List the planets of the solar system with distance from the sun and number of moons.",
    "Make a packing checklist for a week of camping in the mountains.",
    "Summarise the pros and cons of electric versus petrol cars for a city commuter.",
    "Show a hiring pipeline: 120 applied, 40 screened, 15 interviewed, 4 offers, 3 hired.",
    "Create a timeline of the history of the internet from 1969 to 2025.",
    "Give me a meal plan for a vegetarian for three days with calories per meal.",
    # forms and interaction
    "I want to book a table for dinner. Ask for date, time, number of guests and any notes.",
    "Create a signup form with name, email, password and a newsletter checkbox, with validation.",
    "Let me set my notification preferences: email, push and SMS for orders, offers and news.",
    "Make a bug report form with title, severity, steps to reproduce and a screenshot link.",
    "Help me pick a laptop: let me choose budget, use case and screen size, then show matching models.",
    "Create a feedback survey for a workshop with ratings from 1 to 5 and a comment box.",
    "Build a tip calculator where I enter the bill and choose the tip percentage.",
    "Make a loan calculator with amount, interest rate and years, showing the monthly payment.",
    "Let me plan a party: guest list with RSVP status, a budget slider and a food checklist.",
    "Create a shopping list I can tick off, grouped by produce, dairy and pantry.",
    "Set up a meeting: title, date range, attendees and a choice of video or in person.",
    "Make a to-do list with priorities and a filter for high, medium and low.",
    "Build an expense splitter for four friends who paid different amounts on a trip.",
    "Create a habit tracker for water, sleep and steps for this week.",
    "Let me rate five movies and show the average rating.",
    # explanations and content
    "Explain the difference between TCP and UDP with a comparison table and examples.",
    "What are the symptoms of dehydration and what should I do? Keep it practical.",
    "Teach me the basics of chess openings with three common openings.",
    "Explain compound interest with an example of 10,000 dollars over 20 years at 7%.",
    "Give me five tips to improve sleep, each with a short reason.",
    "What is the water cycle? Explain each stage.",
    "Show a glossary of ten machine learning terms with short definitions.",
    "Explain the rules of cricket for a complete beginner.",
    "What should I check before buying a used car? Make it a checklist.",
    "Show the steps to make a cup of pour-over coffee with timings.",
    "Compare Python, JavaScript and Go for building a web backend.",
    "Explain how vaccines work in simple terms for a 12 year old.",
    "Give me an overview of the French Revolution: causes, key events and results.",
    "Show me how to read a nutrition label with an example.",
    "Explain the difference between a Roth IRA and a traditional IRA.",
]
TOOL_REQUESTS = [
    "Show my open support tickets with a filter by status and a chart of tickets per day.",
    "Show the inventory of my store and let me filter by category and restock items.",
    "List the team's tasks, let me filter by assignee and mark tasks done.",
    "Show orders from the last 14 days with revenue per day and a status breakdown.",
    "Show my calendar events this week and let me add a new event.",
    "Find open Hindi speech recognition models and compare them by downloads and likes.",
    "Show customer accounts with a search box and let me update a customer's plan.",
    "Show the weather forecast for my city for the next 5 days.",
    "Show sign-ups per week for the last two months with a breakdown by source.",
    "List pull requests waiting for review and let me approve one.",
    "Which open Hindi speech recognition model should I try? Let me filter them by minimum likes.",
]
TOOLS = [
    {
        "name": "list_tickets",
        "description": "Support tickets, optionally filtered",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["open", "pending", "closed", "all"]},
                "days": {"type": "number"},
            },
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "title": {"type": "string"},
                            "status": {"type": "string"},
                            "priority": {"type": "string"},
                            "created": {"type": "string"},
                        },
                    },
                }
            },
        },
    },
    {
        "name": "update_ticket",
        "description": "Change a ticket's status",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "status": {"type": "string"}},
            "required": ["id", "status"],
        },
        "outputSchema": {"type": "object", "properties": {"ok": {"type": "boolean"}}},
    },
    {
        "name": "list_items",
        "description": "Store inventory items",
        "inputSchema": {"type": "object", "properties": {"category": {"type": "string"}, "query": {"type": "string"}}},
        "outputSchema": {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "sku": {"type": "string"},
                            "name": {"type": "string"},
                            "category": {"type": "string"},
                            "stock": {"type": "number"},
                            "price": {"type": "number"},
                        },
                    },
                }
            },
        },
    },
    {
        "name": "restock_item",
        "description": "Order more units of an item",
        "inputSchema": {
            "type": "object",
            "properties": {"sku": {"type": "string"}, "quantity": {"type": "number"}},
            "required": ["sku", "quantity"],
        },
        "outputSchema": {"type": "object", "properties": {"ok": {"type": "boolean"}, "stock": {"type": "number"}}},
    },
    {
        "name": "search_models",
        "description": "Search Hugging Face Hub models",
        "inputSchema": {
            "type": "object",
            "properties": {
                "search": {"type": "string"},
                "task": {"type": "string"},
                "language": {"type": "string"},
                "limit": {"type": "number"},
            },
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "downloads": {"type": "number"},
                            "likes": {"type": "number"},
                            "updated": {"type": "string"},
                        },
                    },
                }
            },
        },
    },
    {
        "name": "get_metrics",
        "description": "Daily metrics over a date range",
        "inputSchema": {"type": "object", "properties": {"metric": {"type": "string"}, "days": {"type": "number"}}},
        "outputSchema": {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "day": {"type": "string"},
                            "value": {"type": "number"},
                            "source": {"type": "string"},
                        },
                    },
                },
                "total": {"type": "number"},
            },
        },
    },
]


def api_key() -> str:
    for name in ("RECORD_API_KEY", "GMI_API_KEY"):
        if os.environ.get(name):
            return os.environ[name]
    env = Path.home() / "Downloads" / "hackathon-hq" / ".env"
    for line in env.read_text().splitlines() if env.exists() else []:
        if line.startswith("GMI_API_KEY="):
            return line.split("=", 1)[1].strip().strip("'\"")
    sys.exit("no API key: set RECORD_API_KEY or GMI_API_KEY")


def stream_answer(
    base: str, key: str, model: str, system: str, user: str, timeout: int = 240
) -> tuple[str, list[str], list[int]]:
    body = json.dumps(
        {
            "model": model,
            "stream": True,
            "temperature": 0.4,
            "max_tokens": 6000,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
    ).encode()
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "openui-gradio-recorder/0.1",
            "Accept": "text/event-stream",
        },
    )
    chunks: list[str] = []
    times: list[int] = []
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                event = json.loads(data)
            except ValueError:
                continue
            for choice in event.get("choices") or []:
                piece = (choice.get("delta") or {}).get("content")
                if piece:
                    chunks.append(piece)
                    times.append(round((time.monotonic() - t0) * 1000))
    return "".join(chunks), chunks, times


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "tests" / "corpus" / "answers.jsonl"))
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--base-url", default=os.environ.get("RECORD_BASE_URL", "https://api.gmi-serving.com/v1"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    key = api_key()
    standard = json.loads((DATA / "standard.spec.json").read_text())
    standard_opts = json.loads((DATA / "standard.options.json").read_text())
    chat = json.loads((DATA / "chat.spec.json").read_text())
    chat_opts = json.loads((DATA / "chat.options.json").read_text())
    jobs = []
    for i, user in enumerate(REQUESTS):
        lib, opts, name = (chat, chat_opts, "chat") if i % 4 == 3 else (standard, standard_opts, "standard")
        jobs.append((f"r{i:03d}", name, generate_system_prompt(lib, opts), user, False))
    tool_prompt = generate_system_prompt(standard, {**standard_opts, "tools": TOOLS})
    for i, user in enumerate(TOOL_REQUESTS):
        jobs.append((f"t{i:03d}", "standard", tool_prompt, user, True))
    if a.limit:
        jobs = jobs[: a.limit]
    out = Path(a.out)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            rec = json.loads(line)
            done.add((rec["id"], rec["model"]))
    work = [(j, m) for m in a.model for j in jobs if (j[0], m) not in done]
    print(f"{len(work)} answers to record ({len(done)} already in {out.name})", flush=True)

    def run(item: tuple[tuple[str, str, str, str, bool], str]) -> dict | None:
        (jid, lib_name, system, user, tools), model = item
        try:
            text, chunks, times = stream_answer(a.base_url, key, model, system, user)
        except Exception as e:  # recorded as a failure line on stderr, the batch goes on
            print(f"  {jid} {model}: failed {type(e).__name__}: {str(e)[:120]}", file=sys.stderr, flush=True)
            return None
        return {
            "id": jid,
            "model": model,
            "library": lib_name,
            "tools": tools,
            "user": user,
            "text": text,
            "chunks": chunks,
            "ms": times,
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool, out.open("a", encoding="utf-8") as f:
        for rec in pool.map(run, work):
            if rec is None:
                continue
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(
                f"  {rec['id']} {rec['model']}: {len(rec['text'])} chars, {len(rec['chunks'])} chunks, "
                f"{rec['ms'][-1] if rec['ms'] else 0} ms",
                flush=True,
            )


if __name__ == "__main__":
    main()
