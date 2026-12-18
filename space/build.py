# SPDX-License-Identifier: MIT
"""Assemble the Hugging Face Space in space/dist: the app, the Hub tool, the replays and the package.

    python space/build.py               the package source goes in the Space (before the PyPI release)
    python space/build.py --from-pypi   requirements.txt installs openui-gradio from PyPI instead

The Space builder installs requirements.txt before it copies the app, so a bundled wheel cannot be
installed from there. The replays are real recorded answers: four from tests/corpus/answers.jsonl and
the ones space/record_extra.py recorded with live tools into space/extra_replays.jsonl.
"""

from __future__ import annotations

import json
import re
import shutil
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
    from_pypi = "--from-pypi" in sys.argv[1:]
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rows = {
        (r["id"], r["model"]): r
        for r in map(json.loads, (ROOT / "tests/corpus/answers.jsonl").read_text().splitlines())
    }
    extra = [json.loads(line) for line in (SPACE / "extra_replays.jsonl").read_text().splitlines() if line.strip()]
    with (OUT / "replays.jsonl").open("w", encoding="utf-8") as f:
        for record in [rows[key] for key in REPLAYS] + extra:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    shutil.copy(SPACE / "app.py", OUT / "app.py")
    shutil.copy(SPACE / "README.md", OUT / "README.md")
    shutil.copy(ROOT / "examples" / "hub_models.py", OUT / "hub_models.py")
    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/openui_gradio/__init__.py").read_text()).group(1)
    if from_pypi:
        requirements = f"openui-gradio=={version}\nhuggingface_hub\n"
        source = f"openui-gradio {version} from PyPI"
    else:
        shutil.copytree(
            ROOT / "src" / "openui_gradio", OUT / "openui_gradio", ignore=shutil.ignore_patterns("__pycache__")
        )
        requirements = "plotly>=5.20,<7\nhuggingface_hub\n"  # gradio comes with the Space SDK
        source = f"openui_gradio {version} source"
    (OUT / "requirements.txt").write_text(requirements, encoding="utf-8")
    print(f"space/dist ready: app.py, hub_models.py, replays.jsonl ({len(REPLAYS) + len(extra)}), {source}")


if __name__ == "__main__":
    main()
