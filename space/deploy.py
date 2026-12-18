# SPDX-License-Identifier: MIT
"""Upload space/dist to the Hugging Face Space and wait until it runs.

    python space/build.py && python space/deploy.py

The Space repo is created PRIVATE if it does not exist, and the script stops before uploading if the Space
is public unless ``--public-ok`` is given. THESYS_API_KEY and MONID_API_KEY are read from the repo's .env
and stored as Space secrets; they are never printed.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[1]
REPO = "zkasuran/openui-gradio"
DONE = ("RUNNING", "BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "NO_APP_FILE")
SECRETS = {"THESYS_API_KEY": "OpenUI Gateway key", "MONID_API_KEY": "Monid key for live data tools"}


def main() -> None:
    api = HfApi()
    api.create_repo(REPO, repo_type="space", space_sdk="gradio", private=True, exist_ok=True)
    if not api.space_info(REPO).private and "--public-ok" not in sys.argv[1:]:
        sys.exit("the Space is public: pass --public-ok to update it")
    env = ROOT / ".env"
    values = {}
    for line in env.read_text().splitlines() if env.exists() else []:
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip().strip("'\"")
    for name, description in SECRETS.items():
        if values.get(name):
            api.add_space_secret(REPO, name, values[name], description=description)
    api.add_space_variable(REPO, "OPENUI_MODEL", "google/gemini-3.6-flash-free")
    api.add_space_variable(REPO, "OPENUI_DAILY_LIMIT", "40")
    api.upload_folder(
        folder_path=str(ROOT / "space" / "dist"),
        repo_id=REPO,
        repo_type="space",
        commit_message="Update the Space",
        delete_patterns=["*.whl", "openui_gradio/**"],
    )
    last = None
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline and last not in DONE:
        stage = api.get_space_runtime(REPO).stage
        if stage != last:
            print(time.strftime("%H:%M:%S"), stage, flush=True)
            last = stage
        time.sleep(10)
    sys.exit(0 if last == "RUNNING" else 1)


if __name__ == "__main__":
    main()
