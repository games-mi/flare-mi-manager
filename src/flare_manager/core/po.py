"""Minimal gettext .po reader: msgid -> msgstr (no external dependency)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from flare_manager.core.flare_format import read_flare_text

_KEYWORD_RE = re.compile(r'^(msgid_plural|msgid|msgstr)\s+(.*)$')
_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"', re.DOTALL)


def _unescape(parts: list[str]) -> str:
    joined = " ".join(parts)
    try:
        value = ast.literal_eval(joined)
    except (SyntaxError, ValueError):
        return "".join(ast.literal_eval(part) if part else "" for part in parts)
    return str(value)


def parse_po_text(text: str) -> dict[str, str]:
    translations: dict[str, str] = {}
    current_key: str | None = None
    current_parts: list[str] = []
    current_msgid: str | None = None

    def flush() -> None:
        nonlocal current_key, current_parts, current_msgid
        if current_key == "msgid":
            current_msgid = _unescape(current_parts)
        elif current_key == "msgstr" and current_msgid:
            translations[current_msgid] = _unescape(current_parts)
        current_key = None
        current_parts = []

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            flush()
            continue
        match = _KEYWORD_RE.match(line)
        if match:
            flush()
            current_key = match.group(1)
            current_parts = _STRING_RE.findall(match.group(2))
            continue
        if current_key is not None:
            current_parts.extend(_STRING_RE.findall(line))
    flush()
    translations.pop("", None)  # header entry
    return translations


def parse_po_file(path: Path) -> dict[str, str]:
    return parse_po_text(read_flare_text(Path(path)))
