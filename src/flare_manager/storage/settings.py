"""App settings (game paths, maps splitter sizes), stored next to the catalog DB."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


def _int_list(value: object) -> list[int] | None:
    if isinstance(value, list) and value and all(
        isinstance(v, int) and not isinstance(v, bool) for v in value
    ):
        return [int(v) for v in value]
    return None


@dataclass
class AppSettings:
    mods_dir: str | None = None
    user_data_dir: str | None = None
    user_config_dir: str | None = None
    # Maps tab splitter sizes: [panel, canvas] and [maps, info scroll].
    maps_splitter_sizes: list[int] | None = None
    maps_sections_splitter_sizes: list[int] | None = None

    @classmethod
    def load(cls, path: Path) -> AppSettings:
        path = Path(path)
        if not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls(
            mods_dir=data.get("mods_dir") or None,
            user_data_dir=data.get("user_data_dir") or None,
            user_config_dir=data.get("user_config_dir") or None,
            maps_splitter_sizes=_int_list(data.get("maps_splitter_sizes")),
            maps_sections_splitter_sizes=_int_list(
                data.get("maps_sections_splitter_sizes")
            ),
        )

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mods_dir": self.mods_dir,
            "user_data_dir": self.user_data_dir,
            "user_config_dir": self.user_config_dir,
            "maps_splitter_sizes": self.maps_splitter_sizes,
            "maps_sections_splitter_sizes": self.maps_sections_splitter_sizes,
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def default_settings_path(db_path: Path) -> Path:
    return Path(db_path).parent / "settings.json"
