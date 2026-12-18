# SPDX-License-Identifier: MIT
"""Stored messages: ``]]>openui:`` marker lines around a response (prompt.md, section 7)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode

MARKER = "]]>openui:"
_MARKER_LINE = re.compile(r"^\]\]>openui:([a-z]+)(?:\?([^\r\n]*))?\r?$")
_MID_CONTENT = re.compile(r"(?<!^)(?<!\n)\]\]>openui:content(?=\?|\r?\n|$)")


@dataclass
class StoredMessage:
    content: str
    context: Any = None
    ended: bool = False
    attributes: dict[str, str] = field(default_factory=dict)
    has_markers: bool = False


def _held_back(line: str) -> bool:
    """A last line that is, or may become, a marker while the response still streams."""
    return line.startswith(MARKER) or MARKER.startswith(line)


def parse_message(text: str, streaming: bool = False) -> StoredMessage:
    """Read a stored or streaming response: the last content section wins (prompt.md, 7.3)."""
    if MARKER not in text and not (streaming and text and _held_back(text.rsplit("\n", 1)[-1])):
        return StoredMessage(text)
    text = _MID_CONTENT.sub(lambda m: "\n" + m.group(0), text)
    lines = text.split("\n")
    if streaming and lines and _held_back(lines[-1]) and lines[-1] != "":
        lines = lines[:-1]
    sections: list[tuple[str, dict[str, str], list[str]]] = []
    before: list[str] = []
    for line in lines:
        m = _MARKER_LINE.match(line)
        if m:
            attrs = dict(parse_qsl(m.group(2) or "", keep_blank_values=True))
            sections.append((m.group(1), attrs, []))
            continue
        (sections[-1][2] if sections else before).append(line)
    last_content = max((i for i, s in enumerate(sections) if s[0] == "content"), default=-1)
    if last_content < 0:
        body = "\n".join(before)
        return StoredMessage(body, None, any(s[0] == "end" for s in sections), {}, bool(sections))
    kind, attrs, body_lines = sections[last_content]
    msg = StoredMessage("\n".join(body_lines), None, False, attrs, True)
    for kind, _attrs, lines in sections[last_content + 1 :]:
        if kind == "context":
            raw = "\n".join(lines).strip()
            try:
                msg.context = json.loads(raw) if raw else None
            except ValueError:
                msg.context = raw
        elif kind == "end":
            msg.ended = True
            if body:  # text after end stays with the section end interrupted
                msg.content += "\n" + "\n".join(body)
    return msg


def build_message(content: str, context: Any = None, ended: bool = True, library: str | None = None) -> str:
    """Write a stored message: content, optional context JSON, and the end line."""
    head = MARKER + "content" + (("?" + urlencode({"library": library})) if library else "")
    parts = [head, content]
    if context is not None:
        parts += [MARKER + "context", json.dumps(context, ensure_ascii=False, separators=(",", ":"))]
    if ended:
        parts.append(MARKER + "end")
    return "\n".join(parts)
