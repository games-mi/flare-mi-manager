from pathlib import Path

from flare_manager.core.paths import GamePaths, build_mod_stack
from flare_manager.storage.database import CatalogDatabase

FIXTURES = Path(__file__).parent / "fixtures" / "mini_stack"


def test_import_into_sqlite(tmp_path):
    paths = GamePaths(
        mods_dir=FIXTURES / "mods",
        user_data_dir=FIXTURES / "data",
        user_config_dir=FIXTURES / "config/flare",
    )
    stack = build_mod_stack(paths)
    db = CatalogDatabase(tmp_path / "catalog.db")
    try:
        counts = db.import_game(stack)
        assert counts["items"] == 2
        assert counts["maps"] == 1
        assert counts["enemies"] == 1
        assert counts["npcs"] == 1
        assert counts["quests"] == 1
        assert counts["quest_steps"] == 2
        assert counts["map_npcs"] == 1

        # Normalized bonus filter data (campaign override sword).
        rows = db.conn.execute(
            "SELECT stat, value FROM item_bonuses WHERE item_id = 1 ORDER BY stat"
        ).fetchall()
        assert ("dmg_melee_min", "99") in [(r["stat"], r["value"]) for r in rows]

        # Reverse loot index: sword drops from the test enemy and the trader.
        sources = {
            (r["source_type"], r["source_ref"])
            for r in db.conn.execute(
                "SELECT source_type, source_ref FROM item_sources WHERE item_id = 1"
            )
        }
        assert sources == {
            ("enemy", "enemies/test_enemy.txt"),
            ("vendor", "npcs/test_trader.txt"),
        }

        # Gem: constant stock + dialog reward from the trader.
        gem_sources = {
            (r["source_type"], r["detail"])
            for r in db.conn.execute(
                "SELECT source_type, detail FROM item_sources WHERE item_id = 2"
            )
        }
        assert ("vendor", "constant_stock") in gem_sources
        assert ("quest_reward", "dialog_reward") in gem_sources
        assert ("quest_drop", "quest_loot") in gem_sources

        # Section-format [loot] entry with a level requirement.
        loot_row = db.conn.execute(
            "SELECT requires_level FROM loot_entries WHERE item_id = 2 AND chance = 7"
        ).fetchone()
        assert loot_row["requires_level"] == "3,5"

        # Graph edge from the map event.
        edge = db.conn.execute(
            "SELECT intermap_rel FROM map_events WHERE tooltip = 'Other Place'"
        ).fetchone()
        assert edge["intermap_rel"] == "maps/other.txt"

        # Ukrainian translation imported.
        tr = db.conn.execute(
            "SELECT msgstr FROM translations WHERE lang = 'uk' AND msgid = 'Sword'"
        ).fetchone()
        assert tr["msgstr"] == "Меч"

        # Re-import preserves user-owned tables.
        db.conn.execute("INSERT INTO notes(title, body) VALUES ('keep me', 'x')")
        db.conn.commit()
        db.import_game(stack)
        note = db.conn.execute("SELECT title FROM notes").fetchone()
        assert note["title"] == "keep me"
    finally:
        db.close()
