# SPDX-License-Identifier: MIT
"""A chat over live Hugging Face Hub data: the model writes the interface, a Python tool fills it.

The model answers with a ``Query("search_models", ...)``. The renderer calls ``search_models`` when
the answer has finished streaming, and calls it again whenever an input the query reads changes, so
filters and sliders update the table without another model call.

    THESYS_API_KEY=... python examples/hub_models.py
"""

from __future__ import annotations

import math
from typing import Any

from huggingface_hub import HfApi

import openui_gradio as og

SEARCH_MODELS: dict[str, Any] = {
    "name": "search_models",
    "description": "Search Hugging Face Hub models, most downloaded first",
    "inputSchema": {
        "type": "object",
        "properties": {
            "search": {"type": "string"},
            "task": {"type": "string", "description": "a pipeline tag such as automatic-speech-recognition"},
            "language": {"type": "string", "description": "an ISO 639-1 code such as hi"},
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
}


def _word(value: Any) -> str | None:
    """A model-written argument: a short string or nothing."""
    return (value.strip()[:80] or None) if isinstance(value, str) else None


def search_models(args: dict[str, Any]) -> dict[str, Any]:
    limit = args.get("limit")
    limit = max(1, min(int(limit), 50)) if isinstance(limit, (int, float)) and math.isfinite(limit) else 20
    models = HfApi().list_models(
        search=_word(args.get("search")),
        pipeline_tag=_word(args.get("task")),
        filter=_word(args.get("language")),
        sort="downloads",
        limit=limit,
        expand=["downloads", "likes", "lastModified"],
    )
    rows = [
        {
            "id": m.id,
            "downloads": m.downloads or 0,
            "likes": m.likes or 0,
            "updated": m.last_modified.date().isoformat() if m.last_modified else "",
        }
        for m in models
    ]
    return {"rows": rows}


TOOLS = {"search_models": search_models}
TOOL_SPECS = [SEARCH_MODELS]

if __name__ == "__main__":
    og.Chat(
        tools=TOOLS,
        tool_specs=TOOL_SPECS,
        examples=["Which open Hindi speech recognition model should I try?"],
    ).launch(css=og.CSS)
