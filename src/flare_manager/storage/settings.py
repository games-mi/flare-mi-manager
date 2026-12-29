"""App settings (game paths, Maps tab state), stored next to the catalog DB."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path


def _int_list(value: object) -> list[int] | None:
    if isinstance(value, list) and value and all(
        isinstance(v, int) and not isinstance(v, bool) for v in value
    ):
        return [int(v) for v in value]
    return None


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _notes_storage_or_none(value: object) -> str | None:
    return value if value in ("db", "file") else None


def _int_or_none(value: object, lo: int, hi: int) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and lo <= value <= hi:
        return int(value)
    return None


def _bool_or_none(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _float_or_none(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            return number
    return None


def _bool_dict(value: object, keys: tuple[str, ...]) -> dict[str, bool] | None:
    if not isinstance(value, dict):
        return None
    result = {
        key: bool(value[key])
        for key in keys
        if isinstance(value.get(key), bool)
    }
    return result or None


def _view_dict(value: object) -> dict[str, dict[str, float]]:
    """Sanitize per-map canvas views: {rel_path: {scale/offset_x/offset_y/angle}}."""
    if not isinstance(value, dict):
        return {}
    result: dict[str, dict[str, float]] = {}
    for rel, entry in value.items():
        if not isinstance(rel, str) or not rel or not isinstance(entry, dict):
            continue
        view: dict[str, float] = {}
        for key in ("scale", "offset_x", "offset_y", "angle"):
            number = _float_or_none(entry.get(key))
            if number is None:
                break
            view[key] = number
        if len(view) == 4 and view["scale"] > 0:
            result[rel] = view
    return result


# Filter checkbox keys persisted for the Maps tab (see MapsTab._filter_checks).
MAPS_FILTER_KEYS = (
    "collision",
    "enemies",
    "zones",
    "loot",
    "transitions",
    "npcs",
    "events",
)


@dataclass
class AppSettings:
    mods_dir: str | None = None
    user_data_dir: str | None = None
    user_config_dir: str | None = None
    # Notes tab storage: "db" (catalog SQLite, default) or "file" (.md files
    # in notes_dir, for syncing via git); notes_dir is only used in file mode.
    notes_storage: str | None = None
    notes_dir: str | None = None
    # Main window tab shown on startup (index into the tab widget).
    active_tab_index: int | None = None
    # Main window geometry on startup (normal, i.e. unmaximized, rectangle).
    main_window_x: int | None = None
    main_window_y: int | None = None
    main_window_width: int | None = None
    main_window_height: int | None = None
    main_window_maximized: bool | None = None
    # Maps tab splitter sizes: [panel, canvas] and [maps, info scroll].
    maps_splitter_sizes: list[int] | None = None
    maps_sections_splitter_sizes: list[int] | None = None
    # Maps tab controls: list search/selection/sort, filters, canvas view.
    maps_search_text: str | None = None
    maps_selected_rel: str | None = None
    maps_sort_column: int | None = None
    maps_sort_order: int | None = None  # 0 = ascending, 1 = descending
    maps_file_column_width: int | None = None
    maps_filters: dict[str, bool] | None = None
    maps_angle: float | None = None
    maps_panel_visible: bool | None = None
    # Per-map canvas views (zoom/pan/angle), keyed by map rel_path.
    maps_views: dict[str, dict[str, float]] = field(default_factory=dict)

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
            notes_storage=_notes_storage_or_none(data.get("notes_storage")),
            notes_dir=_str_or_none(data.get("notes_dir")),
            # Upper bound is generous; MainWindow range-checks against its tabs.
            active_tab_index=_int_or_none(data.get("active_tab_index"), 0, 1000000),
            main_window_x=_int_or_none(data.get("main_window_x"), -100000, 100000),
            main_window_y=_int_or_none(data.get("main_window_y"), -100000, 100000),
            main_window_width=_int_or_none(
                data.get("main_window_width"), 1, 100000
            ),
            main_window_height=_int_or_none(
                data.get("main_window_height"), 1, 100000
            ),
            main_window_maximized=_bool_or_none(
                data.get("main_window_maximized")
            ),
            maps_splitter_sizes=_int_list(data.get("maps_splitter_sizes")),
            maps_sections_splitter_sizes=_int_list(
                data.get("maps_sections_splitter_sizes")
            ),
            maps_search_text=_str_or_none(data.get("maps_search_text")),
            maps_selected_rel=_str_or_none(data.get("maps_selected_rel")),
            maps_sort_column=_int_or_none(data.get("maps_sort_column"), 0, 2),
            maps_sort_order=_int_or_none(data.get("maps_sort_order"), 0, 1),
            maps_file_column_width=_int_or_none(
                data.get("maps_file_column_width"), 1, 100000
            ),
            maps_filters=_bool_dict(data.get("maps_filters"), MAPS_FILTER_KEYS),
            maps_angle=_float_or_none(data.get("maps_angle")),
            maps_panel_visible=_bool_or_none(data.get("maps_panel_visible")),
            maps_views=_view_dict(data.get("maps_views")),
        )

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mods_dir": self.mods_dir,
            "user_data_dir": self.user_data_dir,
            "user_config_dir": self.user_config_dir,
            "notes_storage": self.notes_storage,
            "notes_dir": self.notes_dir,
            "active_tab_index": self.active_tab_index,
            "main_window_x": self.main_window_x,
            "main_window_y": self.main_window_y,
            "main_window_width": self.main_window_width,
            "main_window_height": self.main_window_height,
            "main_window_maximized": self.main_window_maximized,
            "maps_splitter_sizes": self.maps_splitter_sizes,
            "maps_sections_splitter_sizes": self.maps_sections_splitter_sizes,
            "maps_search_text": self.maps_search_text,
            "maps_selected_rel": self.maps_selected_rel,
            "maps_sort_column": self.maps_sort_column,
            "maps_sort_order": self.maps_sort_order,
            "maps_file_column_width": self.maps_file_column_width,
            "maps_filters": self.maps_filters,
            "maps_angle": self.maps_angle,
            "maps_panel_visible": self.maps_panel_visible,
            "maps_views": self.maps_views,
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def default_settings_path(db_path: Path) -> Path:
    return Path(db_path).parent / "settings.json"
