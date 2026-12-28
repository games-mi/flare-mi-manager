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
  Next: Heroes & Stash tab, Quests tab, Notes tab (phase 5).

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
