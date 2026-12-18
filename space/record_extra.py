# SPDX-License-Identifier: MIT
"""Record a live answer from the OpenUI Gateway, with its chunks and timing, as a Space replay.

    python space/record_extra.py space-hn "What is Hacker News talking about right now? ..."

Uses THESYS_API_KEY and MONID_API_KEY from the repo's .env. The tools run for real while the model
writes (Monid discover and inspect are free; a run costs a fraction of a cent). Writes one line to
space/extra_replays.jsonl, replacing an earlier recording with the same id.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "examples")]
for line in (ROOT / ".env").read_text().splitlines():
    name, _, value = line.partition("=")
    if name in ("THESYS_API_KEY", "MONID_API_KEY"):
        os.environ[name] = value.strip()
os.environ.pop("OPENAI_API_KEY", None)

from hub_models import TOOL_SPECS, TOOLS  # noqa: E402

import openui_gradio as og  # noqa: E402
from openui_gradio.client import Config, OpenAIStream  # noqa: E402
from openui_gradio.monid import Monid  # noqa: E402


def main() -> None:
    record_id, question = sys.argv[1], sys.argv[2]
    monid = Monid.from_env(max_price_usd=0.01, budget_usd=0.05)
    tools, specs = {**TOOLS, **monid.tools()}, [*TOOL_SPECS, *monid.specs()]
    system = og.standard_library().system_prompt(tools=specs)
    config = Config.from_env()
    chunks: list[str] = []
    ms: list[int] = []
    start = time.monotonic()
    for piece in OpenAIStream(config).stream(
        [{"role": "system", "content": system}, {"role": "user", "content": question}], tools, specs
    ):
        chunks.append(piece)
        ms.append(round((time.monotonic() - start) * 1000))
    record = {
        "id": record_id,
        "model": config.model,
        "library": "standard",
        "tools": True,
        "user": question,
        "text": "".join(chunks),
        "chunks": chunks,
        "ms": ms,
    }
    path = ROOT / "space" / "extra_replays.jsonl"
    kept = [line for line in (path.read_text().splitlines() if path.exists() else []) if line.strip()]
    kept = [line for line in kept if json.loads(line)["id"] != record_id] + [json.dumps(record, ensure_ascii=False)]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    size = f"{len(record['text'])} characters in {len(chunks)} chunks, {ms[-1] / 1000:.1f} s"
    print(f"recorded {size}; Monid ${monid.spent_usd:.5f}")


if __name__ == "__main__":
    main()
