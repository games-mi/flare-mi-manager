"""Command-line entry point (read-only import into the local catalog DB)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from flare_manager import __version__
from flare_manager.core.paths import build_mod_stack, find_game_paths
from flare_manager.storage.database import CatalogDatabase


def _user_data_root() -> Path:
    if sys.platform.startswith("linux"):
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) if xdg else Path.home() / ".local/share"
        return base / "flare-mi-manager"
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
        return Path(local) / "flare-mi-manager"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/flare-mi-manager"
    return Path.home() / ".local/share/flare-mi-manager"


def default_db_path() -> Path:
    env = os.environ.get("FLARE_MANAGER_DB")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        # Packaged (PyInstaller/AppImage): writable per-user data dir,
        # independent of the current working directory.
        return _user_data_root() / "flare_manager.db"
    # Dev (uv run from the repo): project-local data/flare_manager.db.
    # src/flare_manager/cli.py -> project root is two parents above src/
    project_root = Path(__file__).resolve().parents[2]
    return project_root / "data" / "flare_manager.db"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flare-mi-manager")
    parser.add_argument(
        "--version", action="version",
        version=f"flare-mi-manager {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    import_cmd = subparsers.add_parser("import", help="Import game data into the catalog DB")
    import_cmd.add_argument("--db", type=Path, default=default_db_path())
    import_cmd.add_argument("--mods-dir", type=Path, default=None)

    stats_cmd = subparsers.add_parser("stats", help="Show catalog DB counts")
    stats_cmd.add_argument("--db", type=Path, default=default_db_path())

    gui_cmd = subparsers.add_parser("gui", help="Launch the desktop UI")
    gui_cmd.add_argument("--db", type=Path, default=default_db_path())
    gui_cmd.add_argument("--mods-dir", type=Path, default=None)

    args = parser.parse_args(argv)

    if args.command == "gui":
        from flare_manager.ui.app import run_gui

        return run_gui(args.db, mods_dir=args.mods_dir)

    if args.command == "import":
        paths = find_game_paths(manual_mods_dir=args.mods_dir)
        stack = build_mod_stack(paths)
        print(f"Game: {paths.label} ({paths.mods_dir})")
        print(f"Mod stack: {' -> '.join(stack.names)}")
        db = CatalogDatabase(args.db)
        try:
            counts = db.import_game(stack)
        finally:
            db.close()
        print(f"Database: {args.db}")
        for table, count in counts.items():
            print(f"  {table}: {count}")
        return 0

    if args.command == "stats":
        db = CatalogDatabase(args.db)
        try:
            print(f"Stack: {db.get_meta('stack')}")
            print(f"Imported at: {db.get_meta('imported_at')}")
            for table, count in db.counts().items():
                print(f"  {table}: {count}")
        finally:
            db.close()
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
