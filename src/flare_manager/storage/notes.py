"""User notes repository (hierarchical, stored in the catalog DB)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass
class Note:
    id: int
    title: str
    body: str = ""
    parent_id: int | None = None
    linked_kind: str | None = None
    linked_key: str | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def list_notes(conn: sqlite3.Connection) -> list[Note]:
    rows = conn.execute(
        "SELECT id, parent_id, title, body, linked_kind, linked_key FROM notes"
        " ORDER BY COALESCE(parent_id, 0), title COLLATE NOCASE, id"
    ).fetchall()
    return [
        Note(
            id=r["id"],
            title=r["title"],
            body=r["body"],
            parent_id=r["parent_id"],
            linked_kind=r["linked_kind"],
            linked_key=r["linked_key"],
        )
        for r in rows
    ]


def create_note(
    conn: sqlite3.Connection,
    title: str,
    body: str = "",
    parent_id: int | None = None,
    linked_kind: str | None = None,
    linked_key: str | None = None,
) -> int:
    now = _now()
    cur = conn.execute(
        "INSERT INTO notes(parent_id, title, body, linked_kind, linked_key, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (parent_id, title, body, linked_kind, linked_key, now, now),
    )
    conn.commit()
    return int(cur.lastrowid)


def update_note(
    conn: sqlite3.Connection,
    note_id: int,
    *,
    title: str | None = None,
    body: str | None = None,
) -> None:
    if title is not None:
        conn.execute("UPDATE notes SET title = ? WHERE id = ?", (title, note_id))
    if body is not None:
        conn.execute("UPDATE notes SET body = ? WHERE id = ?", (body, note_id))
    conn.execute("UPDATE notes SET updated_at = ? WHERE id = ?", (_now(), note_id))
    conn.commit()


def delete_note(conn: sqlite3.Connection, note_id: int) -> None:
    conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    conn.commit()
