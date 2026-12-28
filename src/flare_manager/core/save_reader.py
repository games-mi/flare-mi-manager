"""Read-only reader for Flare save files (avatar.txt / stash.txt)."""

from __future__ import annotations

from pathlib import Path

from flare_manager.core.flare_format import parse_file
from flare_manager.core.models import ExtendedItem, HeroSave, InventorySlot, StashSave


def _ints(value: str | None) -> list[int]:
    if not value:
        return []
    result: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if part:
            try:
                result.append(int(float(part)))
            except ValueError:
                result.append(0)
    return result


def _slots(ids: list[int], quantities: list[int]) -> list[InventorySlot]:
    size = max(len(ids), len(quantities))
    slots: list[InventorySlot] = []
    for i in range(size):
        item_id = ids[i] if i < len(ids) else 0
        qty = quantities[i] if i < len(quantities) else 0
        slots.append(InventorySlot(index=i, item_id=item_id, quantity=qty))
    return slots


def parse_avatar(path: Path, slot: int) -> HeroSave:
    parsed = parse_file(Path(path))
    pre = parsed.preamble
    if pre is None:
        raise ValueError(f"No key/value data in avatar file: {path}")

    spawn_raw = pre.get("spawn", "") or ""
    spawn_parts = [p.strip() for p in spawn_raw.split(",")]
    spawn_map = spawn_parts[0] if spawn_parts and spawn_parts[0] else None
    spawn_pos = tuple(_ints(",".join(spawn_parts[1:]))) if len(spawn_parts) > 1 else ()

    option_parts = [p.strip() for p in (pre.get("option", "") or "").split(",")]
    portrait = option_parts[2] if len(option_parts) > 2 else None

    statuses = frozenset(
        s.strip() for s in (pre.get("campaign", "") or "").split(",") if s.strip()
    )

    return HeroSave(
        slot=slot,
        name=pre.get("name", "") or "",
        hero_class=pre.get("class"),
        xp=pre.get_int("xp"),
        permadeath=(pre.get("permadeath") == "1"),
        time_played=pre.get_int("time_played"),
        portrait=portrait,
        spawn_map=spawn_map,
        spawn_pos=spawn_pos,
        equipped=_slots(_ints(pre.get("equipped")), _ints(pre.get("equipped_quantity"))),
        carried=_slots(_ints(pre.get("carried")), _ints(pre.get("carried_quantity"))),
        campaign_statuses=statuses,
        powers=_ints(pre.get("powers")),
        avatar_path=str(path),
    )


def parse_stash(path: Path) -> StashSave:
    parsed = parse_file(Path(path))
    pre = parsed.preamble
    if pre is None:
        return StashSave(path=str(path))
    return StashSave(
        quantities=_ints(pre.get("quantity")),
        item_ids=_ints(pre.get("item")),
        path=str(path),
    )


def parse_extended_items(path: Path) -> dict[int, ExtendedItem]:
    """Generated items (ids above the mod's static range) from a campaign dir."""
    path = Path(path)
    if not path.is_file():
        return {}
    result: dict[int, ExtendedItem] = {}
    for section in parse_file(path).sections_named("item"):
        id_parts = _ints(section.get("id"))
        if len(id_parts) < 2:
            continue
        fields: dict[str, list[str]] = {}
        for entry in section.entries:
            fields.setdefault(entry.key.lower(), []).append(entry.value)
        result[id_parts[0]] = ExtendedItem(
            extended_id=id_parts[0],
            base_item_id=id_parts[1],
            level=section.get_int("level"),
            quality=section.get("quality"),
            fields=fields,
        )
    return result


def parse_xp_table(path: Path) -> list[tuple[int, int]]:
    """engine/xp_table.txt: ``level=<level>,<cumulative_xp_required>`` lines."""
    path = Path(path)
    if not path.is_file():
        return []
    thresholds: list[tuple[int, int]] = []
    for section in parse_file(path).sections:
        for entry in section.entries:
            if entry.key != "level":
                continue
            parts = [p.strip() for p in entry.value.split(",")]
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                thresholds.append((int(parts[0]), int(parts[1])))
    return sorted(thresholds)


def level_for_xp(xp: int | None, thresholds: list[tuple[int, int]]) -> int | None:
    if xp is None or not thresholds:
        return None
    level = thresholds[0][0]
    for lvl, required in thresholds:
        if xp >= required:
            level = lvl
    return level


def find_heroes(campaign_saves_dir: Path) -> list[HeroSave]:
    """campaign_saves_dir: saves/<campaign>/ containing numbered slot dirs."""
    base = Path(campaign_saves_dir)
    heroes: list[HeroSave] = []
    if not base.is_dir():
        return heroes
    for child in sorted(base.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or not child.name.isdigit():
            continue
        avatar = child / "avatar.txt"
        if avatar.is_file():
            heroes.append(parse_avatar(avatar, slot=int(child.name)))
    return heroes
