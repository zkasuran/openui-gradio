# SPDX-License-Identifier: MIT
"""The smallest app: ask for anything, and the answer streams in as native Gradio components.

    THESYS_API_KEY=... python examples/hello.py

Any OpenAI-compatible endpoint works too: set OPENAI_API_KEY, OPENAI_BASE_URL and OPENUI_MODEL.
"""

import openui_gradio as og

if __name__ == "__main__":
    og.Chat(examples=["Plan a three day trip to Kyoto", "A loan calculator"]).launch(css=og.CSS)
