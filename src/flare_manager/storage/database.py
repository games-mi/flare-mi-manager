"""SQLite storage: imported catalog cache + user-owned tables.

Game data is fully re-importable (derived tables are wiped on each import);
user data (notes, map layout) lives in separate tables and is preserved.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from flare_manager.core.catalog import (
    load_enemies,
    load_items,
    load_loot_tables,
    load_maps,
    load_npcs,
    load_quests,
)
from flare_manager.core.mod_stack import ModStack
from flare_manager.core.po import parse_po_file

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS translations (
    lang TEXT NOT NULL, msgid TEXT NOT NULL, msgstr TEXT NOT NULL,
    PRIMARY KEY (lang, msgid)
);

CREATE TABLE IF NOT EXISTS items (
    item_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    quality TEXT, level INTEGER, price INTEGER, price_sell INTEGER,
    icon INTEGER, flavor TEXT, equip_flags TEXT,
    is_quest INTEGER NOT NULL DEFAULT 0,
    source_file TEXT, fields_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_items_quality ON items(quality);
CREATE INDEX IF NOT EXISTS idx_items_name ON items(name);

CREATE TABLE IF NOT EXISTS item_bonuses (
    item_id INTEGER NOT NULL, stat TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (item_id, stat, value)
);
CREATE INDEX IF NOT EXISTS idx_bonuses_stat ON item_bonuses(stat);

CREATE TABLE IF NOT EXISTS maps (
    rel_path TEXT PRIMARY KEY, title TEXT, width INTEGER, height INTEGER,
    source_file TEXT
);

CREATE TABLE IF NOT EXISTS map_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    map_rel TEXT NOT NULL, tooltip TEXT, event_type TEXT,
    location_json TEXT, activate TEXT,
    intermap_rel TEXT, intermap_pos_json TEXT, loot_rel TEXT,
    requires_status_json TEXT, fields_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_map ON map_events(map_rel);
CREATE INDEX IF NOT EXISTS idx_events_intermap ON map_events(intermap_rel);

CREATE TABLE IF NOT EXISTS map_enemy_spawns (
    map_rel TEXT NOT NULL, category TEXT, level INTEGER,
    location_json TEXT, fields_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS map_npcs (
    map_rel TEXT NOT NULL, filename TEXT, location_json TEXT
);

CREATE TABLE IF NOT EXISTS enemies (
    rel_path TEXT PRIMARY KEY, name TEXT, level INTEGER,
    categories TEXT, xp INTEGER, rarity TEXT, loot_tables TEXT,
    defeat_status TEXT, source_file TEXT, fields_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS npcs (
    rel_path TEXT PRIMARY KEY, name TEXT, vendor INTEGER NOT NULL DEFAULT 0,
    constant_stock_json TEXT, random_stock TEXT, source_file TEXT,
    fields_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS loot_entries (
    loot_rel TEXT NOT NULL, item_id INTEGER, chance INTEGER,
    min_count INTEGER, max_count INTEGER, requires_level TEXT, raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_loot_item ON loot_entries(item_id);

CREATE TABLE IF NOT EXISTS quests (
    rel_path TEXT PRIMARY KEY, name TEXT, complete_status TEXT
);

CREATE TABLE IF NOT EXISTS quest_steps (
    quest_rel TEXT NOT NULL, step_index INTEGER NOT NULL, text TEXT,
    requires_status_json TEXT, requires_not_status_json TEXT,
    PRIMARY KEY (quest_rel, step_index)
);

-- Derived reverse index: where an item can be obtained.
CREATE TABLE IF NOT EXISTS item_sources (
    item_id INTEGER NOT NULL, source_type TEXT NOT NULL, source_ref TEXT NOT NULL,
    detail TEXT,
    PRIMARY KEY (item_id, source_type, source_ref, detail)
);
CREATE INDEX IF NOT EXISTS idx_sources_item ON item_sources(item_id);

-- User-owned data (preserved across re-imports).
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER REFERENCES notes(id) ON DELETE CASCADE,
    title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
    linked_kind TEXT, linked_key TEXT,
    created_at TEXT, updated_at TEXT
);

CREATE TABLE IF NOT EXISTS map_layout (
    map_rel TEXT PRIMARY KEY, x REAL NOT NULL, y REAL NOT NULL
);
"""

DERIVED_TABLES = [
    "translations", "items", "item_bonuses", "maps", "map_events",
    "map_enemy_spawns", "map_npcs", "enemies", "npcs", "loot_entries",
    "quests", "quest_steps", "item_sources",
]


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False)


class CatalogDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        columns = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(loot_entries)")
        }
        if "requires_level" not in columns:
            self.conn.execute("ALTER TABLE loot_entries ADD COLUMN requires_level TEXT")
        enemy_columns = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(enemies)")
        }
        if "loot_tables" not in enemy_columns and "loot_rel" in enemy_columns:
            self.conn.execute("ALTER TABLE enemies RENAME COLUMN loot_rel TO loot_tables")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def _set_meta(self, cur: sqlite3.Cursor, key: str, value: str) -> None:
        cur.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def import_game(self, stack: ModStack) -> dict[str, int]:
        """Replace all derived data with a fresh import from the mod stack."""
        items = load_items(stack)
        maps = load_maps(stack)
        enemies = load_enemies(stack)
        npcs = load_npcs(stack)
        loot_tables = load_loot_tables(stack)
        quests = load_quests(stack)

        cur = self.conn.cursor()
        with self.conn:  # transaction
            for table in DERIVED_TABLES:
                cur.execute(f"DELETE FROM {table}")

            # Translations (EN source msgids + UK)
            for lang in ("en", "uk"):
                resolved = stack.resolve(f"languages/data.{lang}.po")
                if resolved is None:
                    continue
                rows = [
                    (lang, msgid, msgstr)
                    for msgid, msgstr in parse_po_file(resolved.path).items()
                ]
                cur.executemany(
                    "INSERT OR IGNORE INTO translations(lang, msgid, msgstr) VALUES (?, ?, ?)",
                    rows,
                )

            for item in items:
                is_quest = 1 if (item.source_file or "").endswith("categories/quest.txt") else 0
                cur.execute(
                    "INSERT INTO items(item_id, name, quality, level, price, price_sell,"
                    " icon, flavor, equip_flags, is_quest, source_file, fields_json)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        item.item_id, item.name, item.quality, item.level, item.price,
                        item.price_sell, item.icon, item.flavor,
                        ",".join(item.equip_flags), is_quest, item.source_file,
                        _json(item.fields),
                    ),
                )
                cur.executemany(
                    "INSERT OR IGNORE INTO item_bonuses(item_id, stat, value) VALUES (?, ?, ?)",
                    [(item.item_id, stat, value) for stat, value in item.bonuses],
                )

            for game_map in maps:
                cur.execute(
                    "INSERT INTO maps(rel_path, title, width, height, source_file)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (game_map.rel_path, game_map.title, game_map.width,
                     game_map.height, game_map.source_file),
                )
                for event in game_map.events:
                    cur.execute(
                        "INSERT INTO map_events(map_rel, tooltip, event_type, location_json,"
                        " activate, intermap_rel, intermap_pos_json, loot_rel,"
                        " requires_status_json, fields_json)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            event.map_rel, event.tooltip, event.event_type,
                            _json(list(event.location)), event.activate,
                            event.intermap_rel, _json(list(event.intermap_pos)),
                            event.loot_rel, _json(event.requires_status),
                            _json(event.fields),
                        ),
                    )
                for fields in game_map.enemy_fields:
                    level_raw = (fields.get("level") or [None])[0]
                    cur.execute(
                        "INSERT INTO map_enemy_spawns(map_rel, category, level,"
                        " location_json, fields_json) VALUES (?, ?, ?, ?, ?)",
                        (
                            game_map.rel_path,
                            (fields.get("category") or [None])[0],
                            int(level_raw) if level_raw and str(level_raw).lstrip("-").isdigit() else None,
                            _json(fields.get("location")),
                            _json(fields),
                        ),
                    )
                for fields in game_map.npc_fields:
                    cur.execute(
                        "INSERT INTO map_npcs(map_rel, filename, location_json) VALUES (?, ?, ?)",
                        (
                            game_map.rel_path,
                            (fields.get("filename") or [None])[0],
                            _json(fields.get("location")),
                        ),
                    )

            for enemy in enemies:
                cur.execute(
                    "INSERT INTO enemies(rel_path, name, level, categories, xp, rarity,"
                    " loot_tables, defeat_status, source_file, fields_json)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        enemy.rel_path, enemy.name, enemy.level,
                        ",".join(enemy.categories), enemy.xp, enemy.rarity,
                        ",".join(enemy.loot_tables), enemy.defeat_status,
                        enemy.source_file, _json(enemy.fields),
                    ),
                )

            for npc in npcs:
                cur.execute(
                    "INSERT INTO npcs(rel_path, name, vendor, constant_stock_json,"
                    " random_stock, source_file, fields_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        npc.rel_path, npc.name, 1 if npc.vendor else 0,
                        _json(npc.constant_stock), npc.random_stock, npc.source_file,
                        _json(npc.fields),
                    ),
                )

            for table in loot_tables:
                cur.executemany(
                    "INSERT INTO loot_entries(loot_rel, item_id, chance, min_count,"
                    " max_count, requires_level, raw) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            table.rel_path, e.item_id, e.chance, e.min_count,
                            e.max_count, e.requires_level, e.raw,
                        )
                        for e in table.entries
                    ],
                )

            for quest in quests:
                cur.execute(
                    "INSERT INTO quests(rel_path, name, complete_status) VALUES (?, ?, ?)",
                    (quest.rel_path, quest.name, quest.complete_status),
                )
                cur.executemany(
                    "INSERT INTO quest_steps(quest_rel, step_index, text,"
                    " requires_status_json, requires_not_status_json) VALUES (?, ?, ?, ?, ?)",
                    [
                        (quest.rel_path, s.index, s.text, _json(s.requires_status),
                         _json(s.requires_not_status))
                        for s in quest.steps
                    ],
                )

            self._build_item_sources(cur, enemies, npcs, maps)

            signature = "+".join(stack.names)
            self._set_meta(cur, "stack", signature)
            self._set_meta(cur, "imported_at", datetime.now(UTC).isoformat(timespec="seconds"))

        return self.counts()

    def _build_item_sources(self, cur: sqlite3.Cursor, enemies, npcs, maps) -> None:
        sources: list[tuple[int, str, str, str | None]] = []

        def add_from_loot(
            loot_rel: str | None, source_type: str, source_ref: str, detail: str | None = None
        ) -> None:
            if not loot_rel:
                return
            for (item_id,) in cur.execute(
                "SELECT DISTINCT item_id FROM loot_entries WHERE loot_rel = ? AND item_id IS NOT NULL",
                (loot_rel,),
            ):
                sources.append((item_id, source_type, source_ref, detail or loot_rel))

        for enemy in enemies:
            for loot_rel in enemy.loot_tables:
                add_from_loot(loot_rel, "enemy", enemy.rel_path)
            for entry in enemy.inline_loot:
                if entry.item_id is not None:
                    sources.append((entry.item_id, "enemy", enemy.rel_path, "direct_loot"))
            for item_id in enemy.quest_loot_items:
                sources.append((item_id, "quest_drop", enemy.rel_path, "quest_loot"))
        for npc in npcs:
            for item_id, _qty in npc.constant_stock:
                sources.append((item_id, "vendor", npc.rel_path, "constant_stock"))
            add_from_loot(npc.random_stock, "vendor", npc.rel_path)
            for item_id in npc.dialog_reward_items:
                sources.append((item_id, "quest_reward", npc.rel_path, "dialog_reward"))
        for game_map in maps:
            for event in game_map.events:
                if event.loot_rel:
                    add_from_loot(
                        event.loot_rel,
                        "chest",
                        game_map.rel_path,
                        event.tooltip or event.loot_rel,
                    )

        cur.executemany(
            "INSERT OR IGNORE INTO item_sources(item_id, source_type, source_ref, detail)"
            " VALUES (?, ?, ?, ?)",
            sources,
        )

    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for table in DERIVED_TABLES:
            result[table] = self.conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
        return result
