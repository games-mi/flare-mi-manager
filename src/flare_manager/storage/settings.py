"""App settings (game paths, Maps/Items tab state), stored next to the DB."""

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


def _notes_sort_or_none(value: object) -> str | None:
    return value if value in ("title_asc", "title_desc", "added") else None


def _int_list_allowing_empty(value: object) -> list[int] | None:
    # Unlike _int_list, an empty list is meaningful (e.g. nothing expanded).
    if isinstance(value, list) and all(
        isinstance(v, int) and not isinstance(v, bool) for v in value
    ):
        return [int(v) for v in value]
    return None


def _str_list_allowing_empty(value: object) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    return None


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


def _bounded_float_or_none(value: object, lo: float, hi: float) -> float | None:
    number = _float_or_none(value)
    return number if number is not None and lo <= number <= hi else None


def _choice_or_none(value: object, choices: tuple[str, ...]) -> str | None:
    return value if isinstance(value, str) and value in choices else None


def _bool_dict(value: object, keys: tuple[str, ...]) -> dict[str, bool] | None:
    if not isinstance(value, dict):
        return None
    result = {
        key: bool(value[key])
        for key in keys
        if isinstance(value.get(key), bool)
    }
    return result or None


def _editor_view(value: object) -> dict[str, int]:
    """Sanitize a single editor view: {scroll, cursor} ({} when absent)."""
    if not isinstance(value, dict):
        return {}
    scroll = _int_or_none(value.get("scroll"), 0, 100_000_000)
    cursor = _int_or_none(value.get("cursor"), 0, 100_000_000)
    if scroll is None or cursor is None:
        return {}
    return {"scroll": scroll, "cursor": cursor}


def _editor_view_dict(value: object) -> dict[str, dict[str, int]]:
    """Sanitize per-note editor views: {note_id: {scroll, cursor}}."""
    if not isinstance(value, dict):
        return {}
    result: dict[str, dict[str, int]] = {}
    for note_id, entry in value.items():
        if not isinstance(note_id, str) or not note_id or not isinstance(entry, dict):
            continue
        scroll = _int_or_none(entry.get("scroll"), 0, 100_000_000)
        cursor = _int_or_none(entry.get("cursor"), 0, 100_000_000)
        if scroll is not None and cursor is not None:
            result[note_id] = {"scroll": scroll, "cursor": cursor}
    return result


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


LOCATIONS_LAYOUT_VERSION = 1


def _layout_positions_dict(value: object) -> dict[str, tuple[float, float]]:
    """Sanitize Locations graph offsets: {rel_path: [dx, dy]}."""
    if not isinstance(value, dict):
        return {}
    result: dict[str, tuple[float, float]] = {}
    for rel, entry in value.items():
        if not isinstance(rel, str) or not rel:
            continue
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            continue
        dx = _float_or_none(entry[0])
        dy = _float_or_none(entry[1])
        if dx is None or dy is None or abs(dx) > 1_000_000 or abs(dy) > 1_000_000:
            continue
        result[rel] = (round(dx, 1), round(dy, 1))
    return result


def load_locations_layout(path: Path) -> dict[str, tuple[float, float]]:
    """Read portable Locations offsets ({rel_path: (dx, dy)}); {} if absent/bad."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != LOCATIONS_LAYOUT_VERSION:
        return {}
    return _layout_positions_dict(data.get("positions"))


def save_locations_layout(
    path: Path, positions: dict[str, tuple[float, float]]
) -> None:
    """Atomically write Locations offsets as portable JSON (sorted keys)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": LOCATIONS_LAYOUT_VERSION,
        "positions": {
            rel: [round(dx, 1), round(dy, 1)]
            for rel, (dx, dy) in sorted(positions.items())
        },
    }
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(path)


ITEMS_QUEST_MODES = ("all", "quest", "nonquest")
ITEMS_SORT_KEYS = ("name", "level", "price", "id")

UI_LANGUAGES = ("uk", "en")

ENEMIES_BOSS_MODES = ("all", "boss", "nonboss")
ENEMIES_DEFEATED_MODES = ("all", "defeated", "alive")
ENEMIES_SORT_KEYS = ("name", "level", "xp", "hp")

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
    # Notes tree sibling order: "title_asc" (default), "title_desc", "added"
    # (creation order in the DB / index order for file notes).
    notes_sort: str | None = None
    # Notes tab layout/state, kept per storage mode because DB ids and file
    # ids live in different namespaces. Editor tabs: the pinned "current"
    # tab plus extra tabs opened per note; active_tab is None for the pinned
    # tab, otherwise the note id of the active extra tab. Editor views map
    # tab/note id -> scroll/cursor (current_view is for the pinned tab).
    notes_splitter_sizes: list[int] | None = None
    notes_db_expanded_ids: list[int] | None = None
    notes_db_selected_id: int | None = None
    notes_db_open_tabs: list[int] | None = None
    notes_db_active_tab: int | None = None
    notes_db_current_view: dict[str, int] = field(default_factory=dict)
    notes_db_tab_views: dict[str, dict[str, int]] = field(default_factory=dict)
    notes_file_expanded_ids: list[str] | None = None
    notes_file_selected_id: str | None = None
    notes_file_open_tabs: list[str] | None = None
    notes_file_active_tab: str | None = None
    notes_file_current_view: dict[str, int] = field(default_factory=dict)
    notes_file_tab_views: dict[str, dict[str, int]] = field(default_factory=dict)
    # Main window tab shown on startup (index into the tab widget).
    active_tab_index: int | None = None
    # Language of in-game names shown in the UI ("uk" default, or "en").
    ui_language: str | None = None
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
    # Locations tab: splitter sizes (graph|detail, detail|map), the selected
    # location, and per-location canvas views on the bottom map pane.
    locations_splitter_sizes: list[int] | None = None
    locations_detail_splitter_sizes: list[int] | None = None
    locations_selected_rel: str | None = None
    locations_views: dict[str, dict[str, float]] = field(default_factory=dict)
    # Items tab controls: search/filters/sort, selection and layout.
    # Quality/bonus_stat None means "all" (combo index 0), bonus_min None
    # means 0 (any bonus value).
    items_search_text: str | None = None
    items_quality: str | None = None
    items_unique_only: bool | None = None
    items_quest_mode: str | None = None
    items_bonus_stat: str | None = None
    items_bonus_min: float | None = None
    items_level_min: int | None = None
    items_level_max: int | None = None
    items_sort: str | None = None
    items_selected_id: int | None = None
    items_splitter_sizes: list[int] | None = None
    items_column_widths: list[int] | None = None
    # Enemies tab controls: search/filters/sort, hero whose boss kills are
    # tracked, selection and layout. Category/rarity None means "all";
    # rarity "__none__" means enemies without a rarity.
    enemies_search_text: str | None = None
    enemies_category: str | None = None
    enemies_rarity: str | None = None
    enemies_boss_mode: str | None = None
    enemies_defeated_mode: str | None = None
    enemies_hero_slot: int | None = None
    enemies_level_min: int | None = None
    enemies_level_max: int | None = None
    enemies_sort: str | None = None
    enemies_selected_rel: str | None = None
    enemies_splitter_sizes: list[int] | None = None
    enemies_column_widths: list[int] | None = None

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
            notes_sort=_notes_sort_or_none(data.get("notes_sort")),
            notes_splitter_sizes=_int_list(data.get("notes_splitter_sizes")),
            notes_db_expanded_ids=_int_list_allowing_empty(
                data.get("notes_db_expanded_ids")
            ),
            notes_db_selected_id=_int_or_none(
                data.get("notes_db_selected_id"), 1, 1000000000
            ),
            notes_db_open_tabs=_int_list_allowing_empty(data.get("notes_db_open_tabs")),
            notes_db_active_tab=_int_or_none(
                data.get("notes_db_active_tab"), 1, 1000000000
            ),
            notes_db_current_view=_editor_view(data.get("notes_db_current_view")),
            notes_db_tab_views=_editor_view_dict(data.get("notes_db_tab_views")),
            notes_file_expanded_ids=_str_list_allowing_empty(
                data.get("notes_file_expanded_ids")
            ),
            notes_file_selected_id=_str_or_none(data.get("notes_file_selected_id")),
            notes_file_open_tabs=_str_list_allowing_empty(
                data.get("notes_file_open_tabs")
            ),
            notes_file_active_tab=_str_or_none(data.get("notes_file_active_tab")),
            notes_file_current_view=_editor_view(data.get("notes_file_current_view")),
            notes_file_tab_views=_editor_view_dict(data.get("notes_file_tab_views")),
            # Upper bound is generous; MainWindow range-checks against its tabs.
            active_tab_index=_int_or_none(data.get("active_tab_index"), 0, 1000000),
            ui_language=_choice_or_none(data.get("ui_language"), UI_LANGUAGES),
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
            locations_splitter_sizes=_int_list(data.get("locations_splitter_sizes")),
            locations_detail_splitter_sizes=_int_list(
                data.get("locations_detail_splitter_sizes")
            ),
            locations_selected_rel=_str_or_none(data.get("locations_selected_rel")),
            locations_views=_view_dict(data.get("locations_views")),
            items_search_text=_str_or_none(data.get("items_search_text")),
            items_quality=_str_or_none(data.get("items_quality")),
            items_unique_only=_bool_or_none(data.get("items_unique_only")),
            items_quest_mode=_choice_or_none(
                data.get("items_quest_mode"), ITEMS_QUEST_MODES
            ),
            items_bonus_stat=_str_or_none(data.get("items_bonus_stat")),
            items_bonus_min=_bounded_float_or_none(
                data.get("items_bonus_min"), 0, 100000
            ),
            items_level_min=_int_or_none(data.get("items_level_min"), 0, 99),
            items_level_max=_int_or_none(data.get("items_level_max"), 0, 99),
            items_sort=_choice_or_none(data.get("items_sort"), ITEMS_SORT_KEYS),
            items_selected_id=_int_or_none(
                data.get("items_selected_id"), 1, 1000000000
            ),
            items_splitter_sizes=_int_list(data.get("items_splitter_sizes")),
            items_column_widths=_int_list(data.get("items_column_widths")),
            enemies_search_text=_str_or_none(data.get("enemies_search_text")),
            enemies_category=_str_or_none(data.get("enemies_category")),
            enemies_rarity=_str_or_none(data.get("enemies_rarity")),
            enemies_boss_mode=_choice_or_none(
                data.get("enemies_boss_mode"), ENEMIES_BOSS_MODES
            ),
            enemies_defeated_mode=_choice_or_none(
                data.get("enemies_defeated_mode"), ENEMIES_DEFEATED_MODES
            ),
            enemies_hero_slot=_int_or_none(
                data.get("enemies_hero_slot"), 1, 1000000000
            ),
            enemies_level_min=_int_or_none(data.get("enemies_level_min"), 0, 99),
            enemies_level_max=_int_or_none(data.get("enemies_level_max"), 0, 99),
            enemies_sort=_choice_or_none(data.get("enemies_sort"), ENEMIES_SORT_KEYS),
            enemies_selected_rel=_str_or_none(data.get("enemies_selected_rel")),
            enemies_splitter_sizes=_int_list(data.get("enemies_splitter_sizes")),
            enemies_column_widths=_int_list(data.get("enemies_column_widths")),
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
            "notes_sort": self.notes_sort,
            "notes_splitter_sizes": self.notes_splitter_sizes,
            "notes_db_expanded_ids": self.notes_db_expanded_ids,
            "notes_db_selected_id": self.notes_db_selected_id,
            "notes_db_open_tabs": self.notes_db_open_tabs,
            "notes_db_active_tab": self.notes_db_active_tab,
            "notes_db_current_view": self.notes_db_current_view,
            "notes_db_tab_views": self.notes_db_tab_views,
            "notes_file_expanded_ids": self.notes_file_expanded_ids,
            "notes_file_selected_id": self.notes_file_selected_id,
            "notes_file_open_tabs": self.notes_file_open_tabs,
            "notes_file_active_tab": self.notes_file_active_tab,
            "notes_file_current_view": self.notes_file_current_view,
            "notes_file_tab_views": self.notes_file_tab_views,
            "active_tab_index": self.active_tab_index,
            "ui_language": self.ui_language,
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
            "locations_splitter_sizes": self.locations_splitter_sizes,
            "locations_detail_splitter_sizes": self.locations_detail_splitter_sizes,
            "locations_selected_rel": self.locations_selected_rel,
            "locations_views": self.locations_views,
            "items_search_text": self.items_search_text,
            "items_quality": self.items_quality,
            "items_unique_only": self.items_unique_only,
            "items_quest_mode": self.items_quest_mode,
            "items_bonus_stat": self.items_bonus_stat,
            "items_bonus_min": self.items_bonus_min,
            "items_level_min": self.items_level_min,
            "items_level_max": self.items_level_max,
            "items_sort": self.items_sort,
            "items_selected_id": self.items_selected_id,
            "items_splitter_sizes": self.items_splitter_sizes,
            "items_column_widths": self.items_column_widths,
            "enemies_search_text": self.enemies_search_text,
            "enemies_category": self.enemies_category,
            "enemies_rarity": self.enemies_rarity,
            "enemies_boss_mode": self.enemies_boss_mode,
            "enemies_defeated_mode": self.enemies_defeated_mode,
            "enemies_hero_slot": self.enemies_hero_slot,
            "enemies_level_min": self.enemies_level_min,
            "enemies_level_max": self.enemies_level_max,
            "enemies_sort": self.enemies_sort,
            "enemies_selected_rel": self.enemies_selected_rel,
            "enemies_splitter_sizes": self.enemies_splitter_sizes,
            "enemies_column_widths": self.enemies_column_widths,
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def default_settings_path(db_path: Path) -> Path:
    return Path(db_path).parent / "settings.json"


def default_layout_path(db_path: Path) -> Path:
    """Portable Locations graph layout, kept apart from settings.json
    (which also holds machine-specific game paths)."""
    return Path(db_path).parent / "locations_layout.json"
