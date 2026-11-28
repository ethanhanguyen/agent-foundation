"""Minimal JSONC (JSON with comments) reader for crew/mcp config files.

String-aware: `//` inside JSON strings (e.g. "https://example.com") is never
treated as a comment.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _strip_comments(text: str) -> str:
    out: list[str] = []
    in_string = False
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":  # line comment: skip to end of line
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if nxt == "*":  # block comment: skip to */
                end = text.find("*/", i + 2)
                if end == -1:
                    raise ValueError("Unterminated /* comment in JSONC")
                i = end + 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_commas(text: str) -> str:
    # Remove a comma that is directly followed (ignoring whitespace/newlines)
    # by a closing brace or bracket — only possible outside strings now.
    out: list[str] = []
    in_string = False
    escaped = False
    for idx, ch in enumerate(text):
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            continue
        if ch == ",":
            rest = text[idx + 1 :].lstrip(" \t\r\n")
            if rest and rest[0] in "}]":
                continue  # drop trailing comma
        out.append(ch)
    return "".join(out)


def loads(text: str) -> Any:
    cleaned = _strip_trailing_commas(_strip_comments(text))
    return json.loads(cleaned)


def load(path: str | Path) -> Any:
    return loads(Path(path).read_text(encoding="utf-8"))