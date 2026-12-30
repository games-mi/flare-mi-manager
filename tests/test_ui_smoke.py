import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from flare_manager.core.paths import GamePaths, build_mod_stack
from flare_manager.storage.database import CatalogDatabase
from flare_manager.ui.main_window import MainWindow

FIXTURES = Path(__file__).parent / "fixtures"
MINI_STACK = FIXTURES / "mini_stack"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_main_window_tabs_and_data(app, tmp_path):
    paths = GamePaths(
        mods_dir=MINI_STACK / "mods",
        user_data_dir=FIXTURES,  # fixtures/saves/empyrean/...
        user_config_dir=MINI_STACK / "config/flare",
    )
    stack = build_mod_stack(paths)
    db_path = tmp_path / "catalog.db"
    db = CatalogDatabase(db_path)
    db.import_game(stack)
    db.close()

    window = MainWindow(db_path, game_paths=paths, stack=stack)
    try:
        assert window.tabs.count() == 7
        # Items tab populated from the fixture DB.
        assert window.items_tab.table.rowCount() == 2
        for row in range(window.items_tab.table.rowCount()):
            if window.items_tab.table.item(row, 0).data(Qt.ItemDataRole.UserRole) == 1:
                window.items_tab.table.selectRow(row)
                break
        app.processEvents()
        assert "Меч" in window.items_tab.detail.toPlainText()
        # Locations graph built.
        assert "maps/test.txt" in window.locations_tab.nodes
        # Maps tab renders tiles for the fixture map.
        window.maps_tab.map_table.selectRow(0)
        app.processEvents()
        assert window.maps_tab.canvas.tiles
        assert window.maps_tab.canvas.events  # intermap/chest/NPC points
        # Heroes tab reads the fixture hero and resolves the generated item.
        heroes = window.heroes_tab
        assert heroes.hero_list.count() == 1
        assert "Рівень: 3" in heroes.hero_summary.toPlainText()
        carried_names = {
            heroes.carried_table.item(r, 0).text()
            for r in range(heroes.carried_table.rowCount())
        }
        assert any("Меч" in name for name in carried_names)
        # Shared stash includes the generated item resolved via its base item.
        stash_names = {
            heroes.stash_table.item(r, 0).text() for r in range(heroes.stash_table.rowCount())
        }
        assert any("згенерований" in name for name in stash_names)
        # Quests tab shows steps and marks the hero's current step.
        quests = window.quests_tab
        assert quests.quest_list.count() == 1
        quests.hero_combo.setCurrentIndex(1)
        app.processEvents()
        assert "▸ Крок 1" in quests.detail.toPlainText()
        # Notes tab: create + edit through the widget API.
        note_id = window.notes_tab.create_note("Моя нотатка")
        window.notes_tab.title_edit.setText("Перейменована")
        window.notes_tab.body_edit.setPlainText("Текст нотатки")
        app.processEvents()
        assert window.notes_tab._current_id == note_id
        rows = window.conn.execute(
            "SELECT title, body FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
        assert rows["title"] == "Перейменована"
        assert rows["body"] == "Текст нотатки"
        # Enemies tab: fixture enemy listed, detail + loot aggregated.
        enemies = window.enemies_tab
        assert enemies.table.rowCount() == 1
        app.processEvents()
        assert "Test Goblin" in enemies.detail.toPlainText()
        # loot/test_loot.txt (currency + item 1 + section item 2) + direct 1 + quest 2.
        assert enemies.loot_table.rowCount() == 5
        # Boss filter hides the non-boss fixture enemy.
        enemies.boss_combo.setCurrentIndex(enemies.boss_combo.findData("boss"))
        app.processEvents()
        assert enemies.table.rowCount() == 0
        enemies.boss_combo.setCurrentIndex(0)
        app.processEvents()
        assert enemies.table.rowCount() == 1
        # Global search navigates enemies to the Enemies tab.
        window.open_search_result(("enemy", "enemies/test_enemy.txt", "Test Goblin", ""))
        app.processEvents()
        assert window.tabs.currentWidget() is window.enemies_tab
        assert "Test Goblin" in window.enemies_tab.detail.toPlainText()
        # Global search finds the sword by Ukrainian name and navigates to it.
        from flare_manager.storage import queries

        found = queries.search_global(window.conn, "Меч", "uk")
        assert ("item", "1") in {(kind, key) for kind, key, _d, _s in found}
        window.open_search_result(("item", "1", "Меч", "unique"))
        app.processEvents()
        assert window.tabs.currentWidget() is window.items_tab
        assert "Меч" in window.items_tab.detail.toPlainText()
    finally:
        window.close()
