# SPDX-License-Identifier: MIT
"""Live web data from Monid: ask about Hacker News, GitHub or Reddit and the answer is an interface
filled with the real data, with a line under it that lists each paid call and its cost.

    THESYS_API_KEY=... MONID_API_KEY=... python examples/monid_live.py

While it writes, the model searches Monid's catalog and reads an endpoint's input and price (both free),
then writes ``Query("monid_run", ...)``: switching a feed or a filter reruns the live call with no model
call. Endpoints that send, post or buy are refused; a call costs at most $0.005 here and a UTC day at
most $0.05.
"""

import openui_gradio as og
from openui_gradio.monid import Monid

if __name__ == "__main__":
    monid = Monid.from_env(max_price_usd=0.005, budget_usd=0.05)
    og.Chat(
        tools=monid.tools(),
        tool_specs=monid.specs(),
        examples=[
            "What is Hacker News talking about right now? Let me switch between the top, new and best feeds.",
            "Which Python repositories about generative UI have the most stars on GitHub?",
        ],
    ).launch(css=og.CSS)
