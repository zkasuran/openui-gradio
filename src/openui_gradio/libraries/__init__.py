# SPDX-License-Identifier: MIT
"""The official OpenUI component libraries, exported from @openuidev/react-ui 0.20.6.

``standard_library()`` is ``openuiLibrary`` (82 components, root ``Stack``) and ``chat_library()`` is
``openuiChatLibrary`` (84 components, root ``Card``), each with its official prompt options, so the
system prompt is the one the React renderer's backend sends. The specs are MIT-licensed by Thesys
(see NOTICE) and were exported with tests/reference/export-library.mjs.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..lang.library import Library

DATA = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=4)
def _load(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    spec = json.loads((DATA / f"{name}.spec.json").read_text(encoding="utf-8"))
    options = json.loads((DATA / f"{name}.options.json").read_text(encoding="utf-8"))
    return spec, options


def standard_library() -> Library:
    spec, options = _load("standard")
    return Library(spec=spec, options=dict(options))


def chat_library() -> Library:
    spec, options = _load("chat")
    return Library(spec=spec, options=dict(options))


__all__ = ["chat_library", "standard_library"]
