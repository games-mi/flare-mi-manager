"""Catalog and save-file models (dataclasses, like Java records/POJOs)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ItemDef:
    item_id: int
    name: str
    quality: str | None = None
    level: int | None = None
    price: int | None = None
    price_sell: int | None = None
    icon: int | None = None
    flavor: str | None = None
    equip_flags: list[str] = field(default_factory=list)
    requires_stat: list[tuple[str, str]] = field(default_factory=list)
    bonuses: list[tuple[str, str]] = field(default_factory=list)
    fields: dict[str, list[str]] = field(default_factory=dict)
    source_file: str | None = None  # actual file (provenance via mod stack)

    def get(self, key: str, default: str | None = None) -> str | None:
        values = self.fields.get(key.lower())
        return values[-1] if values else default

    def get_all(self, key: str) -> list[str]:
        return list(self.fields.get(key.lower(), []))


@dataclass
class ExtendedItem:
    """Dynamically generated item stored in saves/<campaign>/extended_items.txt.

    ``id`` is ``<extended_id>,<base_item_id>``; bonuses use scaling
    expressions (``base:..``, ``item_level:..``), kept raw for now.
    """

    extended_id: int
    base_item_id: int
    level: int | None = None
    quality: str | None = None
    fields: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class MapEvent:
    map_rel: str
    tooltip: str | None = None
    event_type: str | None = None
    location: tuple[int, ...] = ()
    activate: str | None = None
    intermap_rel: str | None = None
    intermap_pos: tuple[int, ...] = ()
    loot_rel: str | None = None
    requires_status: list[str] = field(default_factory=list)
    requires_not_status: list[str] = field(default_factory=list)
    set_status: list[str] = field(default_factory=list)
    fields: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class MapInfo:
    rel_path: str
    title: str | None = None
    width: int | None = None
    height: int | None = None
    events: list[MapEvent] = field(default_factory=list)
    enemy_fields: list[dict[str, list[str]]] = field(default_factory=list)
    npc_fields: list[dict[str, list[str]]] = field(default_factory=list)
    source_file: str | None = None


@dataclass
class EnemyDef:
    rel_path: str
    name: str = ""
    level: int | None = None
    categories: list[str] = field(default_factory=list)
    xp: int | None = None
    rarity: str | None = None
    loot_tables: list[str] = field(default_factory=list)  # loot=....txt references
    inline_loot: list[LootEntry] = field(default_factory=list)  # loot=<item_id>,...
    quest_loot_items: list[int] = field(default_factory=list)  # quest_loot=cond,set,item
    defeat_status: str | None = None
    fields: dict[str, list[str]] = field(default_factory=dict)
    source_file: str | None = None


@dataclass
class NpcDef:
    rel_path: str
    name: str = ""
    vendor: bool = False
    constant_stock: list[tuple[int, int]] = field(default_factory=list)
    random_stock: str | None = None
    dialog_reward_items: list[int] = field(default_factory=list)
    fields: dict[str, list[str]] = field(default_factory=dict)
    source_file: str | None = None


@dataclass
class LootEntry:
    item_id: int | None  # None = currency
    chance: int | None = None
    min_count: int | None = None
    max_count: int | None = None
    requires_level: str | None = None  # raw "min,max" from [loot] section tables
    raw: str = ""


@dataclass
class LootTable:
    rel_path: str
    entries: list[LootEntry] = field(default_factory=list)


@dataclass
class QuestStep:
    index: int
    text: str = ""
    requires_status: list[str] = field(default_factory=list)
    requires_not_status: list[str] = field(default_factory=list)


@dataclass
class QuestDef:
    rel_path: str
    name: str = ""
    complete_status: str | None = None
    steps: list[QuestStep] = field(default_factory=list)


@dataclass
class InventorySlot:
    index: int
    item_id: int
    quantity: int


@dataclass
class HeroSave:
    slot: int
    name: str
    hero_class: str | None = None
    xp: int | None = None
    permadeath: bool = False
    time_played: int | None = None
    portrait: str | None = None
    spawn_map: str | None = None
    spawn_pos: tuple[int, ...] = ()
    equipped: list[InventorySlot] = field(default_factory=list)
    carried: list[InventorySlot] = field(default_factory=list)
    campaign_statuses: frozenset[str] = frozenset()
    powers: list[int] = field(default_factory=list)
    avatar_path: str | None = None


@dataclass
class StashSave:
    quantities: list[int] = field(default_factory=list)
    item_ids: list[int] = field(default_factory=list)
    path: str | None = None

    def slots(self) -> list[InventorySlot]:
        size = max(len(self.quantities), len(self.item_ids))
        result: list[InventorySlot] = []
        for i in range(size):
            qty = self.quantities[i] if i < len(self.quantities) else 0
            item = self.item_ids[i] if i < len(self.item_ids) else 0
            result.append(InventorySlot(index=i, item_id=item, quantity=qty))
        return result
