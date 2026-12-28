"""Discovery of the Flare installation and user data across platforms.

Linux Mint (Flatpak and native) is the primary target; Windows/macOS
candidates are included so the same code works there. Any path can be
overridden manually in settings.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from flare_manager.core.flare_format import read_flare_text
from flare_manager.core.mod_stack import ModLayer, ModStack


@dataclass(frozen=True)
class GamePaths:
    mods_dir: Path
    user_data_dir: Path  # Flare user dir (contains saves/)
    user_config_dir: Path  # contains mods.txt
    label: str = ""

    @property
    def mods_txt(self) -> Path:
        return self.user_config_dir / "mods.txt"

    @property
    def saves_dir(self) -> Path:
        return self.user_data_dir / "saves"


def _home() -> Path:
    return Path.home()


def candidate_game_paths() -> list[GamePaths]:
    candidates: list[GamePaths] = []
    if sys.platform.startswith("linux"):
        flatpak = _home() / ".var/app/org.flarerpg.Flare"
        candidates.append(
            GamePaths(
                mods_dir=Path(
                    "/var/lib/flatpak/app/org.flarerpg.Flare/current/active"
                    "/files/share/games/flare/mods"
                ),
                user_data_dir=flatpak / "data/flare",
                user_config_dir=flatpak / "config/flare",
                label="Linux (Flatpak)",
            )
        )
        for mods_dir in (
            Path("/usr/share/games/flare/mods"),
            Path("/usr/local/share/games/flare/mods"),
        ):
            candidates.append(
                GamePaths(
                    mods_dir=mods_dir,
                    user_data_dir=_home() / ".local/share/flare",
                    user_config_dir=_home() / ".config/flare",
                    label="Linux (native)",
                )
            )
    elif sys.platform == "win32":
        appdata = Path(os.environ.get("APPDATA", _home() / "AppData/Roaming"))
        candidates.append(
            GamePaths(
                mods_dir=Path(os.environ.get("ProgramFiles", "C:/Program Files"))
                / "Flare/share/games/flare/mods",
                user_data_dir=appdata / "flare",
                user_config_dir=appdata / "flare",
                label="Windows",
            )
        )
    elif sys.platform == "darwin":
        app_support = _home() / "Library/Application Support/flare"
        candidates.append(
            GamePaths(
                mods_dir=Path("/Applications/Flare.app/Contents/Resources/share/games/flare/mods"),
                user_data_dir=app_support,
                user_config_dir=app_support,
                label="macOS",
            )
        )
    return candidates


def find_game_paths(
    manual_mods_dir: Path | None = None,
    manual_user_data_dir: Path | None = None,
    manual_user_config_dir: Path | None = None,
) -> GamePaths:
    if (
        manual_mods_dir is not None
        or manual_user_data_dir is not None
        or manual_user_config_dir is not None
    ):
        base = next(
            (c for c in candidate_game_paths() if c.mods_dir.is_dir()),
            candidate_game_paths()[0] if candidate_game_paths() else None,
        )
        return GamePaths(
            mods_dir=Path(manual_mods_dir) if manual_mods_dir else (base.mods_dir if base else _home()),
            user_data_dir=(
                Path(manual_user_data_dir) if manual_user_data_dir else (base.user_data_dir if base else _home())
            ),
            user_config_dir=(
                Path(manual_user_config_dir)
                if manual_user_config_dir
                else (base.user_config_dir if base else _home())
            ),
            label="manual override",
        )
    for candidate in candidate_game_paths():
        if candidate.mods_dir.is_dir():
            return candidate
    raise FileNotFoundError(
        "Flare mods directory not found in any known location; "
        "set it manually in settings."
    )


def load_mod_names(mods_txt: Path) -> list[str]:
    if not mods_txt.is_file():
        return []
    names: list[str] = []
    for raw in read_flare_text(mods_txt).splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            names.append(line)
    return names


def build_mod_stack(paths: GamePaths) -> ModStack:
    """Stack low->high: engine 'default' fallback, then mods.txt order."""
    names = load_mod_names(paths.mods_txt)
    if not names:
        names = [n for n in ("fantasycore", "empyrean_campaign") if (paths.mods_dir / n).is_dir()]

    layers: list[ModLayer] = []
    seen: set[str] = set()
    default_root = paths.mods_dir / "default"
    if default_root.is_dir():
        layers.append(ModLayer("default", default_root))
        seen.add("default")
    for name in names:
        if name in seen:
            continue
        root = paths.mods_dir / name
        if root.is_dir():
            layers.append(ModLayer(name, root))
            seen.add(name)
    stack = ModStack(layers)
    stack.validate_requires()
    return stack
