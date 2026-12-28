"""Extractors: turn Flare data files (via ModStack) into catalog models."""

from __future__ import annotations

from pathlib import Path

from flare_manager.core.flare_format import ParsedFile, Section, parse_file
from flare_manager.core.mod_stack import ModStack
from flare_manager.core.models import (
    EnemyDef,
    ItemDef,
    LootEntry,
    LootTable,
    MapEvent,
    MapInfo,
    NpcDef,
    QuestDef,
    QuestStep,
)


def _pairs(values: list[str]) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for raw in values:
        stat, _, amount = raw.partition(",")
        result.append((stat.strip(), amount.strip()))
    return result


def _fields(section: Section) -> dict[str, list[str]]:
    fields: dict[str, list[str]] = {}
    for entry in section.entries:
        fields.setdefault(entry.key.lower(), []).append(entry.value)
    return fields


def _ints(raw: str | None) -> tuple[int, ...]:
    if not raw:
        return ()
    result: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            try:
                result.append(int(float(part)))
            except ValueError:
                pass
    return tuple(result)


def parse_items(parsed: ParsedFile) -> list[ItemDef]:
    items: list[ItemDef] = []
    for section in parsed.sections_named("item"):
        item_id = section.get_int("id")
        if item_id is None:
            continue
        items.append(
            ItemDef(
                item_id=item_id,
                name=section.get("name", "") or "",
                quality=section.get("quality"),
                level=section.get_int("level"),
                price=section.get_int("price"),
                price_sell=section.get_int("price_sell"),
                icon=section.get_int("icon"),
                flavor=section.get("flavor"),
                equip_flags=[
                    f.strip() for f in (section.get("equip_flags", "") or "").split(",") if f.strip()
                ],
                requires_stat=_pairs(section.get_all("requires_stat")),
                bonuses=_pairs(section.get_all("bonus")),
                fields=_fields(section),
                source_file=section.source,
            )
        )
    return items


def load_items(stack: ModStack) -> list[ItemDef]:
    resolved = stack.resolve("items/items.txt")
    if resolved is None:
        return []
    return parse_items(parse_file(resolved.path, resolver=stack))


def _parse_intermap(section: Section) -> tuple[str | None, tuple[int, ...]]:
    raw = section.get("intermap")
    if not raw:
        return None, ()
    parts = [p.strip() for p in raw.split(",")]
    return (parts[0] or None), _ints(",".join(parts[1:]))


def _split_statuses(section: Section, key: str) -> list[str]:
    result: list[str] = []
    for raw in section.get_all(key):
        result.extend(s.strip() for s in raw.split(",") if s.strip())
    return result


def parse_map(parsed: ParsedFile, rel_path: str) -> MapInfo:
    info = MapInfo(rel_path=rel_path, source_file=parsed.source)
    headers = parsed.sections_named("header")
    if headers:
        header = headers[0]
        info.title = header.get("title")
        info.width = header.get_int("width")
        info.height = header.get_int("height")
    for section in parsed.sections_named("event"):
        intermap_rel, intermap_pos = _parse_intermap(section)
        info.events.append(
            MapEvent(
                map_rel=rel_path,
                tooltip=section.get("tooltip"),
                event_type=section.get("type"),
                location=_ints(section.get("location")),
                activate=section.get("activate"),
                intermap_rel=intermap_rel,
                intermap_pos=intermap_pos,
                loot_rel=section.get("loot"),
                requires_status=_split_statuses(section, "requires_status"),
                requires_not_status=_split_statuses(section, "requires_not_status"),
                set_status=_split_statuses(section, "set_status"),
                fields=_fields(section),
            )
        )
    for section in parsed.sections_named("enemy"):
        info.enemy_fields.append(_fields(section))
    for section in parsed.sections_named("npc"):
        info.npc_fields.append(_fields(section))
    return info


def load_maps(stack: ModStack) -> list[MapInfo]:
    maps: list[MapInfo] = []
    for resolved in stack.iter_files("maps"):
        # Only top-level map definitions; subdirs hold parallax/procgen data.
        if Path(resolved.rel_path).parent.as_posix() != "maps":
            continue
        if not resolved.rel_path.endswith(".txt"):
            continue
        maps.append(parse_map(parse_file(resolved.path, resolver=stack), resolved.rel_path))
    return maps


def _top_level(stack: ModStack, directory: str) -> list:
    return [
        resolved
        for resolved in stack.iter_files(directory)
        if Path(resolved.rel_path).parent.as_posix() == directory
        and resolved.rel_path.endswith(".txt")
    ]


def _preamble(parsed: ParsedFile) -> Section:
    return parsed.preamble or Section(name=None)


def load_enemies(stack: ModStack) -> list[EnemyDef]:
    enemies: list[EnemyDef] = []
    for resolved in _top_level(stack, "enemies"):
        pre = _preamble(parse_file(resolved.path, resolver=stack))
        loot_tables: list[str] = []
        inline_loot: list[LootEntry] = []
        for raw in pre.get_all("loot"):
            if raw.endswith(".txt"):
                loot_tables.append(raw)
            else:  # direct item drop, e.g. loot=93,1 (boss uniques)
                inline_loot.append(parse_loot_entry(raw))
        quest_loot_items: list[int] = []
        for raw in pre.get_all("quest_loot"):
            parts = [p.strip() for p in raw.split(",")]
            if len(parts) == 3 and parts[2].isdigit():
                quest_loot_items.append(int(parts[2]))
        enemies.append(
            EnemyDef(
                rel_path=resolved.rel_path,
                name=pre.get("name", "") or "",
                level=pre.get_int("level"),
                categories=[
                    c.strip()
                    for c in (pre.get("categories", "") or "").split(",")
                    if c.strip()
                ],
                xp=pre.get_int("xp"),
                rarity=pre.get("rarity"),
                loot_tables=loot_tables,
                inline_loot=inline_loot,
                quest_loot_items=quest_loot_items,
                defeat_status=pre.get("defeat_status"),
                fields=_fields(pre),
                source_file=str(resolved.path),
            )
        )
    return enemies


def _parse_constant_stock(raw: str | None) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part or ":" not in part:
            continue
        item_id, _, qty = part.partition(":")
        try:
            result.append((int(item_id), int(qty)))
        except ValueError:
            continue
    return result


def load_npcs(stack: ModStack) -> list[NpcDef]:
    npcs: list[NpcDef] = []
    for resolved in _top_level(stack, "npcs"):
        parsed = parse_file(resolved.path, resolver=stack)
        pre = _preamble(parsed)
        reward_items: list[int] = []
        for dialog in parsed.sections_named("dialog"):
            for raw in dialog.get_all("reward_item"):
                first = raw.split(",")[0].strip()
                if first.isdigit():
                    reward_items.append(int(first))
        npcs.append(
            NpcDef(
                rel_path=resolved.rel_path,
                name=pre.get("name", "") or "",
                vendor=(pre.get("vendor") == "true"),
                constant_stock=_parse_constant_stock(pre.get("constant_stock")),
                random_stock=pre.get("random_stock"),
                dialog_reward_items=reward_items,
                fields=_fields(pre),
                source_file=str(resolved.path),
            )
        )
    return npcs


def parse_loot_entry(raw: str) -> LootEntry:
    parts = [p.strip() for p in raw.split(",")]

    def as_int(index: int) -> int | None:
        if index >= len(parts) or not parts[index]:
            return None
        try:
            return int(float(parts[index]))
        except ValueError:
            return None

    item_id = None if (not parts or parts[0] == "currency") else as_int(0)
    return LootEntry(
        item_id=item_id,
        chance=as_int(1),
        min_count=as_int(2),
        max_count=as_int(3),
        raw=raw,
    )


def load_loot_tables(stack: ModStack) -> list[LootTable]:
    """Two Flare loot formats: ``loot=id,chance,min,max`` lines (preamble)
    and ``[loot]`` sections with id/chance/quantity/requires_level."""
    tables: list[LootTable] = []
    for resolved in _top_level(stack, "loot"):
        parsed = parse_file(resolved.path, resolver=stack)
        pre = _preamble(parsed)
        entries = [parse_loot_entry(v) for v in pre.get_all("loot")]
        for section in parsed.sections_named("loot"):
            quantity = section.get_int("quantity")
            entries.append(
                LootEntry(
                    item_id=section.get_int("id"),
                    chance=section.get_int("chance"),
                    min_count=quantity,
                    max_count=quantity,
                    requires_level=section.get("requires_level"),
                    raw=",".join(
                        f"{k}={v}"
                        for k, v in _fields(section).items()
                        for v in v
                    ),
                )
            )
        tables.append(LootTable(rel_path=resolved.rel_path, entries=entries))
    return tables


def load_quests(stack: ModStack) -> list[QuestDef]:
    quests: list[QuestDef] = []
    for resolved in _top_level(stack, "quests"):
        parsed = parse_file(resolved.path, resolver=stack)
        pre = _preamble(parsed)
        steps: list[QuestStep] = []
        for index, section in enumerate(parsed.sections_named("quest")):
            steps.append(
                QuestStep(
                    index=index,
                    text=section.get("quest_text", "") or "",
                    requires_status=_split_statuses(section, "requires_status"),
                    requires_not_status=_split_statuses(section, "requires_not_status"),
                )
            )
        quests.append(
            QuestDef(
                rel_path=resolved.rel_path,
                name=pre.get("name", "") or "",
                complete_status=pre.get("complete_status"),
                steps=steps,
            )
        )
    return quests
