"""Parser for Flare's INI-like text format.

Format traits (verified against empyrean_campaign):
- ``[section]`` headers, ``key=value`` lines, repeated keys allowed.
- Keys before the first section form the unnamed (preamble) section.
- ``INCLUDE path`` directives are textual inclusion, resolved through the
  mod stack VFS when provided.
- Map tile layers use a ``data=`` key followed by raw CSV rows on the
  following lines; such lines (no ``=``) become continuations of the entry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

_SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*$")
_INCLUDE_RE = re.compile(r"^INCLUDE\s+(.+?)\s*$", re.IGNORECASE)


class FlareParseError(ValueError):
    """Raised when a Flare data file cannot be parsed."""


class IncludeResolver(Protocol):
    """Anything that can resolve an INCLUDE path (e.g. ModStack)."""

    def resolve_path(self, rel_path: str) -> Path | None: ...


@dataclass
class Entry:
    key: str
    value: str
    extra: list[str] = field(default_factory=list)  # continuation lines (map data)


@dataclass
class Section:
    name: str | None  # None = preamble before the first [section]
    entries: list[Entry] = field(default_factory=list)
    source: str | None = None

    def get_all(self, key: str) -> list[str]:
        key = key.lower()
        return [e.value for e in self.entries if e.key.lower() == key]

    def get(self, key: str, default: str | None = None) -> str | None:
        """Last value wins (the engine applies assignments sequentially)."""
        values = self.get_all(key)
        return values[-1] if values else default

    def get_int(self, key: str, default: int | None = None) -> int | None:
        raw = self.get(key)
        if raw is None:
            return default
        try:
            return int(float(raw))
        except ValueError:
            return default

    def has(self, key: str) -> bool:
        return bool(self.get_all(key))


@dataclass
class ParsedFile:
    sections: list[Section]
    source: str | None = None

    def sections_named(self, name: str) -> list[Section]:
        return [s for s in self.sections if s.name == name]

    @property
    def preamble(self) -> Section | None:
        for section in self.sections:
            if section.name is None:
                return section
        return None


def read_flare_text(path: Path) -> str:
    """Flare data is UTF-8; fall back to cp1251 for older/community mods."""
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251")


def _expand_lines(
    lines: list[tuple[str, str]],
    resolver: IncludeResolver | None,
    fallback_dir: Path | None,
    stack: tuple[str, ...],
) -> list[tuple[str, str]]:
    expanded: list[tuple[str, str]] = []
    for text, source in lines:
        match = _INCLUDE_RE.match(text.strip())
        if not match:
            expanded.append((text, source))
            continue
        rel = match.group(1).strip().strip('"')
        resolved: Path | None = resolver.resolve_path(rel) if resolver else None
        if resolved is None and fallback_dir is not None:
            candidate = fallback_dir / rel
            resolved = candidate if candidate.is_file() else None
        if resolved is None:
            raise FlareParseError(f"INCLUDE not found: {rel!r} (from {source})")
        key = str(resolved.resolve())
        if key in stack:
            chain = " -> ".join(stack + (key,))
            raise FlareParseError(f"INCLUDE cycle: {chain}")
        included = read_flare_text(resolved).splitlines()
        expanded.extend(
            _expand_lines(
                [(line, key) for line in included],
                resolver,
                resolved.parent,
                stack + (key,),
            )
        )
    return expanded


def parse_lines(
    lines: list[tuple[str, str]],
    resolver: IncludeResolver | None = None,
    fallback_dir: Path | None = None,
) -> ParsedFile:
    expanded = _expand_lines(lines, resolver, fallback_dir, ())
    sections: list[Section] = []
    current: Section | None = None

    def ensure_current(source: str) -> Section:
        nonlocal current
        if current is None:
            current = Section(name=None, source=source)
            sections.append(current)
        return current

    for raw, source in expanded:
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith(("#", ";")):
            continue
        section_match = _SECTION_RE.match(stripped)
        if section_match:
            current = Section(name=section_match.group(1).strip(), source=source)
            sections.append(current)
            continue
        if "=" in stripped:
            key, _, value = stripped.partition("=")
            ensure_current(source).entries.append(Entry(key.strip(), value.strip()))
            continue
        # Continuation line (e.g. a tile-layer data row): attach to previous entry.
        if current is not None and current.entries:
            current.entries[-1].extra.append(stripped)
    return ParsedFile(sections=sections, source=lines[0][1] if lines else None)


def parse_text(
    text: str,
    source: str | None = None,
    resolver: IncludeResolver | None = None,
) -> ParsedFile:
    src = source or "<text>"
    return parse_lines([(line, src) for line in text.splitlines()], resolver=resolver)


def parse_file(path: Path, resolver: IncludeResolver | None = None) -> ParsedFile:
    path = Path(path)
    text = read_flare_text(path)
    lines = [(line, str(path.resolve())) for line in text.splitlines()]
    # Seed the include stack with this file so a file including itself is a cycle.
    return _parse_with_seed(lines, resolver, path)


def _parse_with_seed(
    lines: list[tuple[str, str]],
    resolver: IncludeResolver | None,
    path: Path,
) -> ParsedFile:
    expanded = _expand_lines(lines, resolver, path.parent, (str(path.resolve()),))
    # Reuse parse_lines logic on already-expanded lines by monkey-free path:
    # parse_lines would re-expand (no INCLUDE lines remain), so it is safe.
    return parse_lines(expanded, resolver=None)
