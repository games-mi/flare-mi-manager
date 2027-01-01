"""Read queries over the imported catalog DB (used by the UI)."""

from __future__ import annotations

import json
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


HYPERSPACE_REL = "maps/hyperspace.txt"


def map_node_summaries(conn: sqlite3.Connection, lang: str) -> dict[str, dict]:
    """Per-map facts shown on Locations graph nodes.

    Returns ``{map_rel: {"levels": [int], "has_spawns": bool,
    "bosses": [(name, level)], "npcs": [(name, [role])],
    "has_hyperspace_portal": bool}}`` for every map in the catalog.

    Bosses are enemies with a ``defeat_status`` whose category spawns on the
    map (same rule as :func:`map_detail`). NPC roles come from catalog data:
    ``торговець`` when the NPC is a vendor, ``квест`` when a dialog reward
    makes it a quest_reward source. A location counts as having a hyperspace
    portal when an intermap event links it with the hyperspace map in either
    direction (the map's own portal event, or a waypoint event from
    hyperspace to the map).
    """
    summaries: dict[str, dict] = {
        row["rel_path"]: {
            "levels": [],
            "has_spawns": False,
            "bosses": [],
            "npcs": [],
            "has_hyperspace_portal": False,
        }
        for row in conn.execute("SELECT rel_path FROM maps")
    }

    def summary(rel: str) -> dict:
        return summaries.setdefault(
            rel,
            {
                "levels": [],
                "has_spawns": False,
                "bosses": [],
                "npcs": [],
                "has_hyperspace_portal": False,
            },
        )

    spawn_categories: dict[str, set[str]] = {}
    for row in conn.execute("SELECT map_rel, category, level FROM map_enemy_spawns"):
        entry = summary(row["map_rel"])
        entry["has_spawns"] = True
        if row["level"] is not None and row["level"] not in entry["levels"]:
            entry["levels"].append(row["level"])
        if row["category"]:
            spawn_categories.setdefault(row["map_rel"], set()).add(row["category"])
    for entry in summaries.values():
        entry["levels"].sort()

    bosses_by_category: dict[str, list[tuple[str, str, int | None]]] = {}
    for row in conn.execute(
        "SELECT rel_path, name, level, categories FROM enemies"
        " WHERE defeat_status IS NOT NULL AND defeat_status != ''"
    ):
        for category in (row["categories"] or "").split(","):
            category = category.strip()
            if category:
                bosses_by_category.setdefault(category, []).append(
                    (row["rel_path"], row["name"], row["level"])
                )
    for rel, categories in spawn_categories.items():
        seen: dict[str, tuple[str, int | None]] = {}
        for category in categories:
            for boss_rel, boss_name, boss_level in bosses_by_category.get(category, []):
                seen[boss_rel] = (localized(conn, boss_name, lang), boss_level)
        summaries[rel]["bosses"] = sorted(
            seen.values(), key=lambda b: (b[1] is None, b[1] or 0, b[0].lower())
        )

    quest_npcs = {
        row["source_ref"]
        for row in conn.execute(
            "SELECT DISTINCT source_ref FROM item_sources WHERE source_type = 'quest_reward'"
        )
    }
    seen_npcs: dict[str, set[str]] = {}
    for row in conn.execute(
        "SELECT mn.map_rel, mn.filename, n.name, n.vendor FROM map_npcs mn"
        " LEFT JOIN npcs n ON n.rel_path = mn.filename"
    ):
        if row["filename"] in seen_npcs.get(row["map_rel"], set()):
            continue
        seen_npcs.setdefault(row["map_rel"], set()).add(row["filename"])
        roles: list[str] = []
        if row["vendor"]:
            roles.append("торговець")
        if row["filename"] in quest_npcs:
            roles.append("квест")
        name = (
            localized(conn, row["name"], lang)
            or (row["filename"].rsplit("/", 1)[-1].removesuffix(".txt") if row["filename"] else "")
            or "NPC"
        )
        summary(row["map_rel"])["npcs"].append((name, roles))
    for entry in summaries.values():
        entry["npcs"].sort(key=lambda npc: npc[0].lower())

    for row in conn.execute(
        "SELECT map_rel, intermap_rel FROM map_events"
        " WHERE intermap_rel IS NOT NULL AND intermap_rel != ''"
    ):
        if row["intermap_rel"] == HYPERSPACE_REL:
            summary(row["map_rel"])["has_hyperspace_portal"] = True
        elif row["map_rel"] == HYPERSPACE_REL:
            summary(row["intermap_rel"])["has_hyperspace_portal"] = True

    return summaries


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


# -- Enemies tab ---------------------------------------------------------------
# ``rarity`` filter value for enemies that have no rarity in their file.
ENEMY_NO_RARITY = "__none__"


def enemy_hp(fields: dict) -> int | None:
    """HP from the enemy's ``stat=hp,N`` entries (last one wins)."""
    hp: int | None = None
    for raw in fields.get("stat", []):
        key, _, value = raw.partition(",")
        if key.strip() == "hp":
            try:
                hp = int(float(value))
            except ValueError:
                hp = None
    return hp


def list_enemy_categories(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for row in conn.execute("SELECT categories FROM enemies"):
        for category in (row["categories"] or "").split(","):
            category = category.strip()
            if category:
                counts[category] = counts.get(category, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def list_enemy_rarities(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT rarity FROM enemies"
        " WHERE rarity IS NOT NULL AND rarity != '' ORDER BY rarity"
    ).fetchall()
    return [r[0] for r in rows]


def filter_enemies(
    conn: sqlite3.Connection,
    *,
    search: str = "",
    category: str | None = None,
    rarity: str | None = None,
    boss_mode: str = "all",  # all | boss | nonboss
    level_min: int | None = None,
    level_max: int | None = None,
    sort: str = "name",
) -> list[dict]:
    """Filtered enemies as plain dicts (row columns + parsed ``hp``).

    ``rarity`` is None for all, ENEMY_NO_RARITY for "no rarity", or a value.
    """
    clauses: list[str] = []
    params: list = []
    if search.strip():
        term = search.strip()
        like = f"%{term}%"
        clauses.append(
            "(name LIKE ? OR rel_path LIKE ? OR categories LIKE ?"
            " OR EXISTS (SELECT 1 FROM translations t WHERE t.lang = 'uk'"
            "            AND t.msgid = enemies.name AND t.msgstr LIKE ?))"
        )
        params.extend([like, like, like, like])
    if category:
        # instr() instead of LIKE: categories contain '_' (a LIKE wildcard).
        clauses.append("instr(',' || COALESCE(categories, '') || ',', ',' || ? || ',') > 0")
        params.append(category)
    if rarity == ENEMY_NO_RARITY:
        clauses.append("(rarity IS NULL OR rarity = '')")
    elif rarity:
        clauses.append("rarity = ?")
        params.append(rarity)
    if boss_mode == "boss":
        clauses.append("defeat_status IS NOT NULL AND defeat_status != ''")
    elif boss_mode == "nonboss":
        clauses.append("(defeat_status IS NULL OR defeat_status = '')")
    if level_min is not None:
        clauses.append("level >= ?")
        params.append(level_min)
    if level_max is not None:
        clauses.append("level <= ?")
        params.append(level_max)

    sql = "SELECT * FROM enemies"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    rows: list[dict] = []
    for row in conn.execute(sql, params):
        entry = dict(row)
        entry["hp"] = enemy_hp(json.loads(entry.get("fields_json") or "{}"))
        rows.append(entry)

    def by_name(entry: dict) -> str:
        return (entry["name"] or "").lower()

    def by_number(key: str, descending: bool = False):
        if descending:  # toughest first; missing values always last
            return lambda entry: (entry[key] is None, -(entry[key] or 0), by_name(entry))
        return lambda entry: (entry[key] is None, entry[key] or 0, by_name(entry))

    sorters = {
        "name": by_name,
        "level": by_number("level"),
        "xp": by_number("xp", descending=True),
        "hp": by_number("hp", descending=True),
    }
    rows.sort(key=sorters.get(sort, by_name))
    return rows


def enemy_spawns(conn: sqlite3.Connection, enemy_rel: str) -> list[dict]:
    """Spawn groups matching the enemy's categories, per map and spawn level.

    Map enemy events only carry a category (the engine picks a matching
    enemy), so this is "where this enemy's kind can appear", not exact
    placements. Each result: map_rel, title, spawn_level, points, total.
    """
    row = conn.execute(
        "SELECT categories FROM enemies WHERE rel_path = ?", (enemy_rel,)
    ).fetchone()
    if row is None:
        return []
    categories = [c.strip() for c in (row["categories"] or "").split(",") if c.strip()]
    titles = {
        r["rel_path"]: r["title"]
        for r in conn.execute("SELECT rel_path, title FROM maps").fetchall()
    }
    groups: dict[tuple[str, int | None], dict] = {}
    for category in categories:
        for spawn in conn.execute(
            "SELECT map_rel, level, fields_json FROM map_enemy_spawns WHERE category = ?",
            (category,),
        ):
            fields = json.loads(spawn["fields_json"] or "{}")
            raw_number = (fields.get("number") or [None])[0]
            try:
                number = int(float(raw_number)) if raw_number is not None else 1
            except (TypeError, ValueError):
                number = 1
            key = (spawn["map_rel"], spawn["level"])
            group = groups.setdefault(
                key,
                {
                    "map_rel": spawn["map_rel"],
                    "title": titles.get(spawn["map_rel"]),
                    "spawn_level": spawn["level"],
                    "points": 0,
                    "total": 0,
                },
            )
            group["points"] += 1
            group["total"] += number
    return sorted(
        groups.values(),
        key=lambda g: (
            (g["title"] or g["map_rel"]).lower(),
            g["spawn_level"] is None,
            g["spawn_level"] or 0,
        ),
    )


def _loot_entry(
    conn: sqlite3.Connection,
    item_id: int | None,
    chance: int | None,
    min_count: int | None,
    max_count: int | None,
    requires_level: str | None = None,
    source: str = "",
) -> dict:
    item = None
    if item_id is not None:
        item = conn.execute(
            "SELECT name, quality, level FROM items WHERE item_id = ?", (item_id,)
        ).fetchone()
    if min_count is None and max_count is None:
        count_text = ""
    elif min_count is None or max_count is None or min_count == max_count:
        count_text = f"×{min_count if min_count is not None else max_count}"
    else:
        count_text = f"×{min_count}–{max_count}"
    return {
        "item_id": item_id,
        "name": item["name"] if item else None,
        "quality": item["quality"] if item else None,
        "level": item["level"] if item else None,
        "chance": chance,
        "count_text": count_text,
        "requires_level": requires_level,
        "source": source,
    }


def enemy_loot(conn: sqlite3.Connection, enemy_rel: str) -> dict:
    """All loot of an enemy grouped by origin.

    Returns {"tables": [(loot_rel, [entries])], "direct": [entries],
    "quest": [entries]}; entries carry the resolved item name/quality/level
    (None name for currency and unknown item ids). Quest entries add
    "condition"/"set_status" keys.
    """
    row = conn.execute(
        "SELECT loot_tables, fields_json FROM enemies WHERE rel_path = ?", (enemy_rel,)
    ).fetchone()
    result: dict = {"tables": [], "direct": [], "quest": []}
    if row is None:
        return result
    fields = json.loads(row["fields_json"] or "{}")

    for loot_rel in [t.strip() for t in (row["loot_tables"] or "").split(",") if t.strip()]:
        entries = [
            _loot_entry(
                conn, e["item_id"], e["chance"], e["min_count"], e["max_count"],
                e["requires_level"], loot_rel,
            )
            for e in conn.execute(
                "SELECT item_id, chance, min_count, max_count, requires_level"
                " FROM loot_entries WHERE loot_rel = ?", (loot_rel,),
            )
        ]
        entries.sort(key=lambda e: (-(e["chance"] or 0), e["name"] or ""))
        result["tables"].append((loot_rel, entries))

    for raw in fields.get("loot", []):
        if raw.endswith(".txt"):
            continue  # already covered via loot_tables above
        parts = [p.strip() for p in raw.split(",")]

        def as_int(index: int, _parts: list[str] = parts) -> int | None:
            if index >= len(_parts) or not _parts[index]:
                return None
            try:
                return int(float(_parts[index]))
            except ValueError:
                return None

        item_id = None if (not parts or parts[0] == "currency") else as_int(0)
        result["direct"].append(
            _loot_entry(conn, item_id, as_int(1), as_int(2), as_int(3), source="direct")
        )

    for raw in fields.get("quest_loot", []):
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) != 3:
            continue
        try:
            item_id = int(parts[2])
        except ValueError:
            continue
        entry = _loot_entry(conn, item_id, None, None, None, source="quest")
        entry["condition"] = parts[0]
        entry["set_status"] = parts[1]
        result["quest"].append(entry)
    return result


def quests_for_statuses(conn: sqlite3.Connection, statuses: set[str]) -> list[tuple[str, str]]:
    """Quests whose steps (or completion) involve any of the given statuses."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    if not statuses:
        return found
    for row in conn.execute(
        "SELECT q.rel_path, q.name, q.complete_status, s.requires_status_json"
        " FROM quests q LEFT JOIN quest_steps s ON s.quest_rel = q.rel_path"
        " ORDER BY q.rel_path, s.step_index"
    ):
        rel = row["rel_path"]
        if rel in seen:
            continue
        step_statuses = set(json.loads(row["requires_status_json"] or "[]"))
        if step_statuses & statuses or row["complete_status"] in statuses:
            seen.add(rel)
            found.append((rel, row["name"] or rel))
    return found
