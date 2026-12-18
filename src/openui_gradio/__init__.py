# SPDX-License-Identifier: MIT
"""openui-gradio: OpenUI Lang rendered as native Gradio components while the answer streams.

``openui_gradio.lang`` is the pure-Python language core and imports nothing else. The Gradio
renderer (``Render``, ``Chat``) loads on first use, so the core works without Gradio installed.
"""

from __future__ import annotations

from typing import Any

__version__ = "0.1.1"

_LAZY = {
    "Chat": "openui_gradio.gradio.chat",
    "ChatApp": "openui_gradio.gradio.chat",
    "Render": "openui_gradio.gradio.render",
    "RenderState": "openui_gradio.gradio.render",
    "CSS": "openui_gradio.gradio.style",
    "COMPONENTS": "openui_gradio.gradio.draw",
    "standard_library": "openui_gradio.libraries",
    "chat_library": "openui_gradio.libraries",
    "OpenAIStream": "openui_gradio.client",
    "Config": "openui_gradio.client",
    "Library": "openui_gradio.lang",
    "Runtime": "openui_gradio.lang",
    "Monid": "openui_gradio.monid",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module 'openui_gradio' has no attribute {name!r}")
    import importlib

    return getattr(importlib.import_module(module), name)


__all__ = [
    "COMPONENTS",
    "CSS",
    "Chat",
    "ChatApp",
    "Config",
    "Library",
    "Monid",
    "OpenAIStream",
    "Render",
    "RenderState",
    "Runtime",
    "__version__",
    "chat_library",
    "standard_library",
]
