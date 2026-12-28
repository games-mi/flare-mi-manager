"""Read queries over the imported catalog DB (used by the UI)."""

from __future__ import annotations

import sqlite3


def localized(conn: sqlite3.Connection, msgid: str | None, lang: str) -> str:
    if not msgid:
        return ""
    if lang == "uk":
        row = conn.execute(
            "SELECT msgstr FROM translations WHERE lang = 'uk' AND msgid = ?",
            (msgid,),
        ).fetchone()
        if row and row[0]:
            return row[0]
    return msgid


def list_bonus_stats(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    rows = conn.execute(
        "SELECT stat, COUNT(DISTINCT item_id) AS n FROM item_bonuses"
        " GROUP BY stat ORDER BY n DESC, stat"
    ).fetchall()
    return [(r["stat"], r["n"]) for r in rows]


def list_qualities(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT quality FROM items WHERE quality IS NOT NULL ORDER BY quality"
    ).fetchall()
    return [r[0] for r in rows]


def filter_items(
    conn: sqlite3.Connection,
    *,
    search: str = "",
    quality: str | None = None,
    unique_only: bool = False,
    quest_mode: str = "all",  # all | quest | nonquest
    bonus_stat: str | None = None,
    bonus_min: float | None = None,
    level_min: int | None = None,
    level_max: int | None = None,
    sort: str = "name",
) -> list[sqlite3.Row]:
    clauses: list[str] = []
    params: list = []
    if search.strip():
        clauses.append("(name LIKE ? OR CAST(item_id AS TEXT) = ?)")
        term = search.strip()
        params.extend([f"%{term}%", term])
    if quality:
        clauses.append("quality = ?")
        params.append(quality)
    if unique_only:
        clauses.append("quality = 'unique' AND is_quest = 0")
    if quest_mode == "quest":
        clauses.append("is_quest = 1")
    elif quest_mode == "nonquest":
        clauses.append("is_quest = 0")
    if bonus_stat:
        if bonus_min is None:
            clauses.append(
                "EXISTS (SELECT 1 FROM item_bonuses b WHERE b.item_id = items.item_id"
                " AND b.stat = ?)"
            )
            params.append(bonus_stat)
        else:
            clauses.append(
                "EXISTS (SELECT 1 FROM item_bonuses b WHERE b.item_id = items.item_id"
                " AND b.stat = ? AND CAST(b.value AS REAL) >= ?)"
            )
            params.extend([bonus_stat, bonus_min])
    if level_min is not None:
        clauses.append("level >= ?")
        params.append(level_min)
    if level_max is not None:
        clauses.append("level <= ?")
        params.append(level_max)

    order = {
        "name": "name COLLATE NOCASE",
        "level": "level, name COLLATE NOCASE",
        "price": "price DESC, name COLLATE NOCASE",
        "id": "item_id",
    }.get(sort, "name COLLATE NOCASE")

    sql = "SELECT * FROM items"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += f" ORDER BY {order}"  # order is from a fixed whitelist above
    return conn.execute(sql, params).fetchall()


def item_bonuses(conn: sqlite3.Connection, item_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT stat, value FROM item_bonuses WHERE item_id = ? ORDER BY stat, value",
        (item_id,),
    ).fetchall()


def item_sources(conn: sqlite3.Connection, item_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT source_type, source_ref, detail FROM item_sources"
        " WHERE item_id = ? ORDER BY source_type, source_ref, detail",
        (item_id,),
    ).fetchall()


def list_maps(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM maps ORDER BY COALESCE(title, rel_path) COLLATE NOCASE"
    ).fetchall()


def map_edges(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT map_rel, intermap_rel, tooltip, requires_status_json FROM map_events"
        " WHERE intermap_rel IS NOT NULL AND intermap_rel != ''"
    ).fetchall()


def search_global(
    conn: sqlite3.Connection, term: str, lang: str, limit: int = 12
) -> list[tuple[str, str, str, str]]:
    """Cross-catalog search: items, maps, enemies, NPCs, quests.

    Returns (kind, key, display, detail) tuples.
    """
    term = term.strip()
    if not term:
        return []
    like = f"%{term}%"
    results: list[tuple[str, str, str, str]] = []

    item_rows = conn.execute(
        "SELECT item_id, name, quality FROM items"
        " WHERE name LIKE ? OR CAST(item_id AS TEXT) = ?"
        " OR EXISTS (SELECT 1 FROM translations t WHERE t.lang = 'uk'"
        "            AND t.msgid = items.name AND t.msgstr LIKE ?)"
        " ORDER BY name LIMIT ?",
        (like, term, like, limit),
    ).fetchall()
    for row in item_rows:
        results.append(
            ("item", str(row["item_id"]),
             localized(conn, row["name"], lang), row["quality"] or "")
        )

    for row in conn.execute(
        "SELECT rel_path, title FROM maps WHERE title LIKE ? OR rel_path LIKE ?"
        " ORDER BY rel_path LIMIT ?",
        (like, like, limit),
    ).fetchall():
        results.append(
            ("map", row["rel_path"],
             localized(conn, row["title"], lang) or row["rel_path"], row["rel_path"])
        )

    for row in conn.execute(
        "SELECT rel_path, name, level FROM enemies WHERE name LIKE ? ORDER BY name LIMIT ?",
        (like, limit),
    ).fetchall():
        results.append(
            ("enemy", row["rel_path"], localized(conn, row["name"], lang),
             f"рів. {row['level']}" if row["level"] is not None else "")
        )

    for row in conn.execute(
        "SELECT rel_path, name, vendor FROM npcs WHERE name LIKE ? ORDER BY name LIMIT ?",
        (like, limit),
    ).fetchall():
        results.append(
            ("npc", row["rel_path"], localized(conn, row["name"], lang),
             "торговець" if row["vendor"] else "")
        )

    for row in conn.execute(
        "SELECT rel_path, name FROM quests WHERE name LIKE ? ORDER BY rel_path LIMIT ?",
        (like, limit),
    ).fetchall():
        results.append(
            ("quest", row["rel_path"], localized(conn, row["name"], lang), row["rel_path"])
        )

    return results


def enemy_home_maps(conn: sqlite3.Connection, enemy_rel: str) -> list[str]:
    row = conn.execute(
        "SELECT categories FROM enemies WHERE rel_path = ?", (enemy_rel,)
    ).fetchone()
    if row is None:
        return []
    categories = [c.strip() for c in (row["categories"] or "").split(",") if c.strip()]
    maps: list[str] = []
    for category in categories:
        for map_row in conn.execute(
            "SELECT DISTINCT map_rel FROM map_enemy_spawns WHERE category = ?"
            " ORDER BY map_rel",
            (category,),
        ):
            if map_row["map_rel"] not in maps:
                maps.append(map_row["map_rel"])
    return maps


def npc_home_maps(conn: sqlite3.Connection, npc_rel: str) -> list[str]:
    return [
        r["map_rel"]
        for r in conn.execute(
            "SELECT DISTINCT map_rel FROM map_npcs WHERE filename = ? ORDER BY map_rel",
            (npc_rel,),
        )
    ]


def item_by_id(conn: sqlite3.Connection, item_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM items WHERE item_id = ?", (item_id,)).fetchone()


def bonus_values(conn: sqlite3.Connection, item_id: int) -> dict[str, list[float]]:
    result: dict[str, list[float]] = {}
    for row in item_bonuses(conn, item_id):
        try:
            result.setdefault(row["stat"], []).append(float(row["value"]))
        except ValueError:
            continue
    return result


def list_quests(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM quests ORDER BY rel_path COLLATE NOCASE"
    ).fetchall()


def quest_steps(conn: sqlite3.Connection, quest_rel: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM quest_steps WHERE quest_rel = ? ORDER BY step_index",
        (quest_rel,),
    ).fetchall()


def hyperspace_waypoints(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Waypoint portals: hyperspace events gated by emp_waypoint_* statuses."""
    rows = conn.execute(
        "SELECT tooltip, intermap_rel, requires_status_json FROM map_events"
        " WHERE map_rel = 'maps/hyperspace.txt' AND intermap_rel IS NOT NULL"
    ).fetchall()
    return [r for r in rows if "waypoint" in (r["requires_status_json"] or "")]


def map_layouts(conn: sqlite3.Connection) -> dict[str, tuple[float, float]]:
    rows = conn.execute("SELECT map_rel, x, y FROM map_layout").fetchall()
    return {r["map_rel"]: (r["x"], r["y"]) for r in rows}


def map_detail(conn: sqlite3.Connection, rel_path: str) -> dict:
    spawns = conn.execute(
        "SELECT category, level, COUNT(*) AS n FROM map_enemy_spawns"
        " WHERE map_rel = ? GROUP BY category, level ORDER BY category, level",
        (rel_path,),
    ).fetchall()
    enemies: list[sqlite3.Row] = []
    for spawn in spawns:
        category = spawn["category"]
        if not category:
            continue
        # Only bosses (defeat_status) among category matches; the full
        # category spawn summary is shown separately in the detail pane.
        rows = conn.execute(
            "SELECT name, level, rel_path FROM enemies"
            " WHERE defeat_status IS NOT NULL AND defeat_status != ''"
            " AND (',' || categories || ',') LIKE ? ORDER BY level, name LIMIT 20",
            (f"%,{category},%",),
        ).fetchall()
        enemies.extend(rows)

    npcs = conn.execute(
        "SELECT n.name, n.vendor, mn.filename FROM map_npcs mn"
        " JOIN npcs n ON n.rel_path = mn.filename WHERE mn.map_rel = ?",
        (rel_path,),
    ).fetchall()
    events = conn.execute(
        "SELECT tooltip, event_type, intermap_rel, loot_rel, requires_status_json"
        " FROM map_events WHERE map_rel = ? ORDER BY tooltip",
        (rel_path,),
    ).fetchall()
    outgoing = conn.execute(
        "SELECT tooltip, intermap_rel, requires_status_json FROM map_events"
        " WHERE map_rel = ? AND intermap_rel IS NOT NULL ORDER BY tooltip",
        (rel_path,),
    ).fetchall()
    return {
        "spawns": spawns,
        "enemies": enemies,
        "npcs": npcs,
        "events": events,
        "outgoing": outgoing,
    }
