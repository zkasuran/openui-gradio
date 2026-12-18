# SPDX-License-Identifier: MIT
"""The Python prompt generator against golden prompts from the reference ``generateSystemPrompt``.

tests/reference/export-library.mjs writes tests/reference/golden/prompts.json with
@openuidev/lang-core 1.3.1: three libraries times eight option sets. Each must match byte for byte.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openui_gradio.lang.prompt import generate_system_prompt

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = json.loads((ROOT / "tests" / "reference" / "golden" / "prompts.json").read_text(encoding="utf-8"))
DATA = ROOT / "src" / "openui_gradio" / "libraries" / "data"


def _library(name: str) -> tuple[dict, dict]:
    if name == "fixtures":
        return json.loads((ROOT / "tests" / "fixtures" / "openui-1.0" / "library.json").read_text()), {}
    spec = json.loads((DATA / f"{name}.spec.json").read_text())
    options = json.loads((DATA / f"{name}.options.json").read_text())
    return spec, options


@pytest.mark.parametrize("case", GOLDEN, ids=[f"{c['library']}-{'+'.join(c['options']) or 'defaults'}" for c in GOLDEN])
def test_prompt_matches_reference(case: dict) -> None:
    spec, options = _library(case["library"])
    got = generate_system_prompt(spec, {**options, **case["options"]})
    if got != case["prompt"]:
        for i, (a, b) in enumerate(zip(got, case["prompt"], strict=False)):
            if a != b:
                pytest.fail(
                    f"first difference at {i}: got {got[i - 80 : i + 80]!r}, want {case['prompt'][i - 80 : i + 80]!r}"
                )
        pytest.fail(f"length differs: got {len(got)}, want {len(case['prompt'])}")


def test_golden_set_is_complete() -> None:
    assert len(GOLDEN) == 24
