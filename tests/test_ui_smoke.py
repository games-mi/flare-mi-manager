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
        user_data_dir=FIXTURES / "saves",
        user_config_dir=MINI_STACK / "config/flare",
    )
    stack = build_mod_stack(paths)
    db_path = tmp_path / "catalog.db"
    db = CatalogDatabase(db_path)
    db.import_game(stack)
    db.close()

    window = MainWindow(db_path, game_paths=paths, stack=stack)
    try:
        assert window.tabs.count() == 3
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
        window.maps_tab.map_list.setCurrentRow(0)
        app.processEvents()
        assert window.maps_tab.canvas.tiles
        assert window.maps_tab.canvas.events  # intermap/chest/NPC points
    finally:
        window.close()
