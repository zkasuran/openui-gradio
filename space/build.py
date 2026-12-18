# SPDX-License-Identifier: MIT
"""Assemble the Hugging Face Space in space/dist: the app, the Hub tool, the replays and the wheel.

    python space/build.py            then upload space/dist to the Space repository

The replays are real recorded answers from tests/corpus/answers.jsonl, one per example prompt.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPACE = ROOT / "space"
OUT = SPACE / "dist"
# (prompt id, model) of the recorded answer each example replays
REPLAYS = [
    ("t010", "deepseek-ai/DeepSeek-V4-Flash"),
    ("r000", "google/gemini-3.7-flash"),
    ("r021", "google/gemini-3.7-flash"),
    ("r001", "google/gemini-3.7-flash"),
]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rows = {
        (r["id"], r["model"]): r
        for r in map(json.loads, (ROOT / "tests/corpus/answers.jsonl").read_text().splitlines())
    }
    with (OUT / "replays.jsonl").open("w", encoding="utf-8") as f:
        for key in REPLAYS:
            f.write(json.dumps(rows[key], ensure_ascii=False) + "\n")
    shutil.copy(SPACE / "app.py", OUT / "app.py")
    shutil.copy(SPACE / "README.md", OUT / "README.md")
    shutil.copy(ROOT / "examples" / "hub_models.py", OUT / "hub_models.py")
    command = [sys.executable, "-m", "build", "--wheel", "--outdir", str(OUT), str(ROOT)]
    subprocess.run(command, check=True, capture_output=True)  # noqa: S603 (this interpreter, fixed arguments)
    wheel = next(OUT.glob("openui_gradio-*.whl")).name
    (OUT / "requirements.txt").write_text(f"./{wheel}\nhuggingface_hub\n", encoding="utf-8")
    print(f"space/dist ready: app.py, hub_models.py, replays.jsonl ({len(REPLAYS)}), {wheel}")


if __name__ == "__main__":
    main()
