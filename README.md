# Flare MI Manager

Read-only desktop manager/browser for the Flare RPG (target stack:
`fantasycore` + `empyrean_campaign`). v1 never writes game save files;
hero/stash data is always read live from the game's save directory.

Stack: Python 3.12 + PySide6 + SQLite (import cache).

Status:
- Phase 1–2: scaffold, Flare format parser, mod-stack VFS layering
  (`default -> fantasycore -> empyrean_campaign` in mods.txt order),
  catalog extractors (items, maps/events, enemies, NPCs, loot tables in
  both formats, quests), EN/UA .po translations, save reader (heroes,
  stash, generated extended_items).
- Phase 3: SQLite importer + CLI. Remaining known gap: some quest items
  are granted by map-event scripts and have no derived source yet.
- Phase 4: PySide6 UI with three tabs — Items (filters incl. bonus-stat
  presets, detail with loot sources), Locations (map graph with hyperspace
  waypoint edges, live hero badges, per-location detail), Maps (schematic
  top-down rendering with event/enemy/NPC overlays, zoom/pan).
- Phase 5: Heroes & Stash tab (live save reading: hero level from XP table,
  location, unlocked waypoints; equipped/carried tables; shared + private
  stashes; generated extended_items resolved to their base items; item
  filters/presets), Quests tab (steps with statuses + per-hero progress),
  Notes tab (hierarchical user notes in the DB, preserved across imports).
- Phase 6 (polish/packaging): real item icons cropped from the game icon
  atlases (engine/icons.txt sets), global search (Ctrl+K across items,
  maps, enemies, NPCs, quests), game-path settings dialog (saved to
  `settings.json` next to the DB), PyInstaller + AppImage packaging
  (`scripts/build_appimage.sh`).

Run tests:

```sh
uv sync
uv run pytest
```

Import real game data into the local catalog DB (read-only on game files):

```sh
uv run flare-mi-manager import
uv run flare-mi-manager stats
```

Launch the UI (auto-imports on first run if the catalog is empty):

```sh
uv run flare-mi-manager gui
```

Build a portable Linux AppImage (PyInstaller onedir + appimagetool):

```sh
sh scripts/build_appimage.sh
# -> build/flare-mi-manager-x86_64.AppImage
```
