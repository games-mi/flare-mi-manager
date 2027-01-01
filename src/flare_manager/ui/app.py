"""GUI entry point: discover game, open catalog DB, show main window."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from flare_manager.core.paths import build_mod_stack, find_game_paths
from flare_manager.storage.settings import AppSettings, default_settings_path
from flare_manager.ui.app_icon import app_icon
from flare_manager.ui.main_window import MainWindow


def run_gui(db_path: Path, mods_dir: Path | None = None) -> int:
    app = QApplication(sys.argv)
    # Match the freedesktop entry (packaging/flare-mi-manager.desktop) so the
    # window manager (Linux Mint/Cinnamon panel) shows the app icon/name.
    app.setApplicationName("flare-mi-manager")
    app.setDesktopFileName("flare-mi-manager")
    app.setWindowIcon(app_icon())
    game_paths = None
    stack = None
    settings_path = default_settings_path(db_path)
    try:
        if mods_dir is None:
            saved = AppSettings.load(settings_path)
            game_paths = find_game_paths(
                manual_mods_dir=Path(saved.mods_dir) if saved.mods_dir else None,
                manual_user_data_dir=Path(saved.user_data_dir) if saved.user_data_dir else None,
                manual_user_config_dir=(
                    Path(saved.user_config_dir) if saved.user_config_dir else None
                ),
            )
        else:
            game_paths = find_game_paths(manual_mods_dir=mods_dir)
        stack = build_mod_stack(game_paths)
    except Exception as exc:  # noqa: BLE001 - boundary: window still opens on the catalog
        print(f"Warning: game not discovered ({exc}); map rendering disabled.", file=sys.stderr)
    window = MainWindow(db_path, game_paths=game_paths, stack=stack, settings_path=settings_path)
    window.show()
    return app.exec()
