"""File-based user notes, for syncing between machines via git (e.g. GitHub).

Layout inside the user-chosen directory:

- ``index.json`` -- the tree structure: one entry per note with its stable
  ``id``, ``title``, ``parent_id``, ``file`` name and optional link
  (``linked_kind``/``linked_key``), in display order.
- one ``.md`` file per note (named ``<slug>-<short-id>.md``), holding the
  note body verbatim.

``list_file_notes`` re-reads both from disk: entries whose file was removed
externally are dropped, and loose ``.md``/``.txt`` files without an index
entry are adopted as new root notes, so a plain ``git pull`` followed by a
refresh in the UI is all that is needed to pick up changes from another
machine.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

INDEX_NAME = "index.json"
NOTE_SUFFIXES = (".md", ".txt")
_INDEX_VERSION = 1


@dataclass
class FileNote:
    id: str
    title: str
    body: str = ""
    parent_id: str | None = None
    linked_kind: str | None = None
    linked_key: str | None = None
    file_name: str = ""


def slugify(title: str) -> str:
    """Filesystem-friendly slug keeping unicode letters (e.g. Ukrainian)."""
    lowered = title.strip().lower()
    slug = re.sub(r"[^\w]+", "-", lowered, flags=re.UNICODE).strip("-_")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:60].strip("-_")


def _unique_file_name(root: Path, title: str) -> str:
    stem = slugify(title) or "note"
    while True:
        candidate = f"{stem}-{uuid.uuid4().hex[:8]}.md"
        if not (root / candidate).exists():
            return candidate


def _read_index(root: Path) -> list[dict]:
    """Raw index entries; a missing index is an empty store, not an error."""
    path = root / INDEX_NAME
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Не вдалося прочитати {path.name}: {exc}") from exc
    entries = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def _write_index(root: Path, notes: list[FileNote]) -> None:
    """Persist tree metadata only; note bodies live in their own files."""
    payload = {
        "version": _INDEX_VERSION,
        "notes": [
            {
                "id": note.id,
                "title": note.title,
                "parent_id": note.parent_id,
                "file": note.file_name,
                "linked_kind": note.linked_kind,
                "linked_key": note.linked_key,
            }
            for note in notes
        ],
    }
    tmp_path = root / (INDEX_NAME + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp_path.replace(root / INDEX_NAME)


def ensure_store(root: Path) -> Path:
    """Create the notes directory and an empty index if they do not exist."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if not (root / INDEX_NAME).is_file():
        _write_index(root, [])
    return root


def _meta_from_entry(entry: dict) -> FileNote | None:
    note_id = entry.get("id")
    file_name = entry.get("file")
    if not isinstance(note_id, str) or not note_id:
        return None
    if not isinstance(file_name, str) or not file_name or Path(file_name).name != file_name:
        return None
    parent_id = entry.get("parent_id")
    return FileNote(
        id=note_id,
        title=str(entry.get("title") or "Без назви"),
        parent_id=parent_id if isinstance(parent_id, str) and parent_id else None,
        linked_kind=entry.get("linked_kind") or None,
        linked_key=entry.get("linked_key") or None,
        file_name=file_name,
    )


def _adopt_orphans(root: Path, notes: list[FileNote]) -> list[FileNote]:
    """Adopt loose .md/.txt files that have no index entry as root notes."""
    known_files = {note.file_name for note in notes}
    known_ids = {note.id for note in notes}
    for path in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or path.suffix.lower() not in NOTE_SUFFIXES:
            continue
        if path.name in known_files:
            continue
        note_id = uuid.uuid4().hex
        while note_id in known_ids:
            note_id = uuid.uuid4().hex
        title = path.stem
        try:
            first_lines = path.read_text(encoding="utf-8").splitlines()[:20]
        except OSError:
            first_lines = []
        for line in first_lines:
            if line.strip():
                if line.lstrip().startswith("#"):
                    title = line.lstrip("# ").strip() or title
                break
        known_ids.add(note_id)
        known_files.add(path.name)
        notes.append(FileNote(id=note_id, title=title, file_name=path.name))
    return notes


def list_file_notes(root: Path) -> list[FileNote]:
    """Re-read the index and the note files from disk (the Refresh path).

    Entries whose file is gone are dropped; a parent_id pointing at a
    missing note is reset to root so a hand-edited index cannot hide notes.
    """
    root = ensure_store(root)
    notes: list[FileNote] = []
    seen_ids: set[str] = set()
    for entry in _read_index(root):
        meta = _meta_from_entry(entry)
        if meta is None or meta.id in seen_ids:
            continue
        if not (root / meta.file_name).is_file():
            continue  # deleted externally (e.g. removed in git) -> drop
        seen_ids.add(meta.id)
        notes.append(meta)
    notes = _adopt_orphans(root, notes)
    ids = {note.id for note in notes}
    for note in notes:
        if note.parent_id is not None and note.parent_id not in ids:
            note.parent_id = None
        try:
            note.body = (root / note.file_name).read_text(encoding="utf-8")
        except OSError:
            note.body = ""
    return notes


def create_file_note(
    root: Path,
    title: str,
    body: str = "",
    parent_id: str | None = None,
    linked_kind: str | None = None,
    linked_key: str | None = None,
) -> FileNote:
    root = ensure_store(root)
    notes = list_file_notes(root)
    note = FileNote(
        id=uuid.uuid4().hex,
        title=title,
        body=body,
        parent_id=parent_id,
        linked_kind=linked_kind,
        linked_key=linked_key,
        file_name=_unique_file_name(root, title),
    )
    (root / note.file_name).write_text(body, encoding="utf-8")
    notes.append(note)
    _write_index(root, notes)
    return note


def update_file_note(
    root: Path,
    note_id: str,
    *,
    title: str | None = None,
    body: str | None = None,
) -> None:
    root = Path(root)
    notes = list_file_notes(root)
    note = next((n for n in notes if n.id == note_id), None)
    if note is None:
        raise KeyError(f"Файлову нотатку не знайдено: {note_id}")
    if body is not None and body != note.body:
        (root / note.file_name).write_text(body, encoding="utf-8")
        note.body = body
    if title is not None and title != note.title:
        note.title = title
        _write_index(root, notes)


def delete_file_note(root: Path, note_id: str) -> None:
    """Delete a note, its descendants, their index entries and .md files."""
    root = Path(root)
    notes = list_file_notes(root)
    children: dict[str | None, list[FileNote]] = {}
    for note in notes:
        children.setdefault(note.parent_id, []).append(note)
    doomed: set[str] = set()

    def collect(current_id: str) -> None:
        if current_id in doomed:
            return
        doomed.add(current_id)
        for child in children.get(current_id, []):
            collect(child.id)

    collect(note_id)
    remaining = [n for n in notes if n.id not in doomed]
    for note in notes:
        if note.id in doomed:
            try:
                (root / note.file_name).unlink()
            except OSError:
                pass
    _write_index(root, remaining)
