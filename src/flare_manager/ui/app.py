"""GUI entry point: discover game, open catalog DB, show main window."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from flare_manager.core.paths import build_mod_stack, find_game_paths
from flare_manager.ui.main_window import MainWindow


def run_gui(db_path: Path, mods_dir: Path | None = None) -> int:
    app = QApplication(sys.argv)
    game_paths = None
    stack = None
    try:
        game_paths = find_game_paths(manual_mods_dir=mods_dir)
        stack = build_mod_stack(game_paths)
    except Exception as exc:  # noqa: BLE001 - boundary: window still opens on the catalog
        print(f"Warning: game not discovered ({exc}); map rendering disabled.", file=sys.stderr)
    window = MainWindow(db_path, game_paths=game_paths, stack=stack)
    window.show()
    return app.exec()
