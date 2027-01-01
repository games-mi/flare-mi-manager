"""Application icon lookup: bundled PNG first, freedesktop theme fallback.

Used for the main-window/taskbar icon (Linux Mint/Cinnamon shows it in the
panel) and for dialogs. Bundled candidates cover the dev checkout
(``assets/`` at the project root), PyInstaller/AppImage builds
(``sys._MEIPASS``), and the AppDir layout (icon next to the executable).
"""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtGui import QIcon

_ICON_NAME = "flare-mi-manager"
_ICON_FILENAME = "flare-mi-manager.png"


def app_icon_path() -> Path | None:
    """Return the bundled app-icon PNG path, if one is found."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        root = Path(meipass)
        candidates += [root / "assets" / _ICON_FILENAME, root / _ICON_FILENAME]
    # Dev checkout: src/flare_manager/ui/app_icon.py -> project root is
    # three parents above this file's directory (ui -> flare_manager -> src).
    here = Path(__file__).resolve()
    candidates.append(here.parents[3] / "assets" / _ICON_FILENAME)
    exe_dir = Path(sys.executable).resolve().parent
    candidates += [
        exe_dir / _ICON_FILENAME,
        exe_dir.parent / _ICON_FILENAME,  # AppImage: icon at the AppDir root
        exe_dir.parent / "assets" / _ICON_FILENAME,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    """Return the application icon (bundled file, else icon-theme lookup)."""
    path = app_icon_path()
    if path is not None:
        icon = QIcon(str(path))
        if not icon.isNull():
            return icon
    themed = QIcon.fromTheme(_ICON_NAME)
    if not themed.isNull():
        return themed
    return QIcon.fromTheme("applications-games")
