"""Heroes & Stash tab (read-only): live save data with item filters."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flare_manager.core.models import ExtendedItem, HeroSave, InventorySlot
from flare_manager.core.save_reader import (
    find_heroes,
    level_for_xp,
    parse_extended_items,
    parse_stash,
    parse_xp_table,
)
from flare_manager.storage import queries

CAMPAIGN = "empyrean"


def _format_time(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    return f"{seconds // 3600} год {(seconds % 3600) // 60} хв"


class ItemResolver:
    """Item id -> display info, resolving generated (extended) items."""

    def __init__(self, conn: sqlite3.Connection, extended: dict[int, ExtendedItem], lang: str):
        self.conn = conn
        self.extended = extended
        self.lang = lang

    def base_id(self, item_id: int) -> int:
        ext = self.extended.get(item_id)
        return ext.base_item_id if ext else item_id

    def row(self, item_id: int) -> sqlite3.Row | None:
        return queries.item_by_id(self.conn, self.base_id(item_id))

    def name(self, item_id: int) -> str:
        row = self.row(item_id)
        base = queries.localized(self.conn, row["name"], self.lang) if row else f"ID {item_id}"
        if item_id in self.extended:
            return f"{base} (згенерований)"
        return base

    def quality(self, item_id: int) -> str:
        ext = self.extended.get(item_id)
        if ext and ext.quality:
            return ext.quality
        row = self.row(item_id)
        return (row["quality"] or "") if row else ""

    def level(self, item_id: int) -> int | None:
        ext = self.extended.get(item_id)
        if ext and ext.level is not None:
            return ext.level
        row = self.row(item_id)
        return row["level"] if row else None

    def bonus_summary(self, item_id: int) -> str:
        bonuses = queries.item_bonuses(self.conn, self.base_id(item_id))
        return ", ".join(f"{b['stat']} {b['value']}" for b in bonuses[:3])

    def matches_filter(self, item_id: int, *, bonus_stat, bonus_min, quality, unique_only, quest_mode) -> bool:
        row = self.row(item_id)
        if row is None:
            return False
        if quality and (row["quality"] or "") != quality:
            return False
        if unique_only and not (row["quality"] == "unique" and not row["is_quest"]):
            return False
        if quest_mode == "quest" and not row["is_quest"]:
            return False
        if quest_mode == "nonquest" and row["is_quest"]:
            return False
        if bonus_stat:
            values = queries.bonus_values(self.conn, self.base_id(item_id)).get(bonus_stat, [])
            if not values or (bonus_min is not None and max(values) < bonus_min):
                return False
        return True


def _make_table(parent: QWidget) -> QTableWidget:
    table = QTableWidget(0, 6, parent)
    table.setHorizontalHeaderLabels(["Предмет", "ID", "К-сть", "Якість", "Рів.", "Бонуси"])
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    table.setColumnWidth(1, 56)
    table.setColumnWidth(2, 48)
    table.setColumnWidth(3, 104)
    table.setColumnWidth(4, 40)
    table.setColumnWidth(5, 170)
    return table


class HeroesTab(QWidget):
    def __init__(
        self,
        conn: sqlite3.Connection,
        saves_dir: Path | None,
        stack=None,
        lang: str = "uk",
        icon_provider=None,
    ) -> None:
        super().__init__()
        self.conn = conn
        self.saves_dir = Path(saves_dir) if saves_dir else None
        self.lang = lang
        self.icon_provider = icon_provider
        self.heroes: list[HeroSave] = []
        self.extended: dict[int, ExtendedItem] = {}
        self.xp_thresholds: list[tuple[int, int]] = []
        if stack is not None:
            resolved = stack.resolve("engine/xp_table.txt")
            if resolved is not None:
                self.xp_thresholds = parse_xp_table(resolved.path)
        self._build_ui()
        self.refresh_all()

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.refresh_all()

    # -- layout ----------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        filters = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Пошук предмета…")
        self.search_edit.textChanged.connect(self._refill_tables)
        self.quality_combo = QComboBox()
        self.quality_combo.addItem("Якість: усі", None)
        for quality in queries.list_qualities(self.conn):
            self.quality_combo.addItem(f"Якість: {quality}", quality)
        self.quality_combo.currentIndexChanged.connect(self._refill_tables)
        self.unique_check = QCheckBox("Тільки унікальні (не квестові)")
        self.unique_check.toggled.connect(self._refill_tables)
        self.quest_combo = QComboBox()
        self.quest_combo.addItem("Квестові: усі", "all")
        self.quest_combo.addItem("Квестові: тільки", "quest")
        self.quest_combo.addItem("Квестові: без", "nonquest")
        self.quest_combo.currentIndexChanged.connect(self._refill_tables)
        self.bonus_combo = QComboBox()
        self.bonus_combo.addItem("Бонус: усі", None)
        for stat, count in queries.list_bonus_stats(self.conn):
            self.bonus_combo.addItem(f"{stat} ({count})", stat)
        self.bonus_combo.currentIndexChanged.connect(self._refill_tables)
        self.bonus_min_spin = QDoubleSpinBox()
        self.bonus_min_spin.setRange(0, 100000)
        self.bonus_min_spin.setPrefix("≥ ")
        self.bonus_min_spin.valueChanged.connect(self._refill_tables)
        refresh_button = QPushButton("Оновити із сейвів")
        refresh_button.clicked.connect(self.refresh_all)

        for widget in (
            self.search_edit, self.quality_combo, self.unique_check,
            self.quest_combo, self.bonus_combo, self.bonus_min_spin, refresh_button,
        ):
            filters.addWidget(widget)
        root.addLayout(filters)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Герої (слоти сейвів):"))
        self.hero_list = QListWidget()
        self.hero_list.currentRowChanged.connect(self._on_hero_changed)
        left_layout.addWidget(self.hero_list, 1)
        splitter.addWidget(left)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        self.hero_summary = QPlainTextEdit()
        self.hero_summary.setReadOnly(True)
        self.hero_summary.setMaximumHeight(150)
        middle_layout.addWidget(self.hero_summary)
        middle_layout.addWidget(QLabel("Спорядження:"))
        self.equipped_table = _make_table(middle)
        self.equipped_table.itemSelectionChanged.connect(self._show_item_detail)
        middle_layout.addWidget(self.equipped_table, 1)
        middle_layout.addWidget(QLabel("Інвентар (Carried):"))
        self.carried_table = _make_table(middle)
        self.carried_table.itemSelectionChanged.connect(self._show_item_detail)
        middle_layout.addWidget(self.carried_table, 1)
        splitter.addWidget(middle)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.stash_combo = QComboBox()
        self.stash_combo.currentIndexChanged.connect(self._refill_tables)
        right_layout.addWidget(QLabel("Скриня:"))
        right_layout.addWidget(self.stash_combo)
        self.stash_table = _make_table(right)
        self.stash_table.setColumnWidth(1, 52)
        self.stash_table.setColumnWidth(2, 44)
        self.stash_table.setColumnWidth(3, 82)
        self.stash_table.setColumnWidth(4, 36)
        self.stash_table.setColumnWidth(5, 112)
        self.stash_table.itemSelectionChanged.connect(self._show_item_detail)
        right_layout.addWidget(self.stash_table, 1)
        self.item_detail = QPlainTextEdit()
        self.item_detail.setReadOnly(True)
        self.item_detail.setMaximumHeight(180)
        right_layout.addWidget(self.item_detail)
        splitter.addWidget(right)

        splitter.setSizes([230, 640, 520])
        root.addWidget(splitter, 1)

    # -- data ------------------------------------------------------------
    def _campaign_dir(self) -> Path | None:
        if self.saves_dir is None:
            return None
        return self.saves_dir / CAMPAIGN

    def refresh_all(self) -> None:
        campaign_dir = self._campaign_dir()
        self.heroes = find_heroes(campaign_dir) if campaign_dir else []
        self.extended = (
            parse_extended_items(campaign_dir / "extended_items.txt") if campaign_dir else {}
        )
        self.resolver = ItemResolver(self.conn, self.extended, self.lang)

        current_slot = self._selected_slot()
        self.hero_list.clear()
        for hero in self.heroes:
            level = level_for_xp(hero.xp, self.xp_thresholds)
            label = f"{hero.slot}. {hero.name}"
            if level is not None:
                label += f" — рів. {level}"
            if hero.permadeath:
                label += " [HC]"
            self.hero_list.addItem(label)
        if self.heroes:
            index = next((i for i, h in enumerate(self.heroes) if h.slot == current_slot), 0)
            self.hero_list.setCurrentRow(index)

        self._rebuild_stash_combo()
        self._refill_tables()

    def _rebuild_stash_combo(self) -> None:
        campaign_dir = self._campaign_dir()
        current = self.stash_combo.currentData()
        self.stash_combo.clear()
        if campaign_dir is not None and (campaign_dir / "stash.txt").is_file():
            self.stash_combo.addItem("Спільна скриня", str(campaign_dir / "stash.txt"))
        for hero in self.heroes:
            private = campaign_dir / str(hero.slot) / "stash_HC.txt" if campaign_dir else None
            if private is not None and private.is_file():
                self.stash_combo.addItem(f"Приватна скриня: {hero.name}", str(private))
        for i in range(self.stash_combo.count()):
            if self.stash_combo.itemData(i) == current:
                self.stash_combo.setCurrentIndex(i)
                break

    def _selected_slot(self) -> int | None:
        row = self.hero_list.currentRow()
        if 0 <= row < len(self.heroes):
            return self.heroes[row].slot
        return None

    def _selected_hero(self) -> HeroSave | None:
        slot = self._selected_slot()
        return next((h for h in self.heroes if h.slot == slot), None)

    def _on_hero_changed(self) -> None:
        self._refill_tables()

    # -- tables ----------------------------------------------------------
    def _passes_filters(self, resolver: ItemResolver, item_id: int) -> bool:
        search = self.search_edit.text().strip().lower()
        if search:
            haystack = f"{resolver.name(item_id).lower()} {item_id}"
            if search not in haystack:
                return False
        return resolver.matches_filter(
            item_id,
            bonus_stat=self.bonus_combo.currentData(),
            bonus_min=self.bonus_min_spin.value() or None,
            quality=self.quality_combo.currentData(),
            unique_only=self.unique_check.isChecked(),
            quest_mode=self.quest_combo.currentData() or "all",
        )

    def _fill_table(self, table: QTableWidget, slots: list[InventorySlot]) -> int:
        resolver = self.resolver
        visible = [
            s for s in slots
            if s.item_id > 0 and s.quantity > 0 and self._passes_filters(resolver, s.item_id)
        ]
        table.setRowCount(len(visible))
        for row_index, slot in enumerate(visible):
            level = resolver.level(slot.item_id)
            values = [
                resolver.name(slot.item_id),
                str(slot.item_id),
                str(slot.quantity),
                resolver.quality(slot.item_id),
                "" if level is None else str(level),
                resolver.bonus_summary(slot.item_id),
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, slot.item_id)
                if col == 0 and self.icon_provider is not None:
                    base_row = resolver.row(slot.item_id)
                    icon = self.icon_provider.icon_for(base_row["icon"] if base_row else None)
                    if icon is not None:
                        cell.setIcon(icon)
                table.setItem(row_index, col, cell)
        return len(visible)

    def _refill_tables(self) -> None:
        hero = self._selected_hero()
        if hero is not None:
            self._fill_table(self.equipped_table, hero.equipped)
            self._fill_table(self.carried_table, hero.carried)
            self._update_summary(hero)
        else:
            self.equipped_table.setRowCount(0)
            self.carried_table.setRowCount(0)
            self.hero_summary.setPlainText("Героїв у сейвах не знайдено.")

        stash_path = self.stash_combo.currentData()
        if stash_path and Path(stash_path).is_file():
            self._fill_table(self.stash_table, parse_stash(Path(stash_path)).slots())
            if self.stash_table.rowCount():
                self.stash_table.selectRow(0)
        else:
            self.stash_table.setRowCount(0)

    def _update_summary(self, hero: HeroSave) -> None:
        level = level_for_xp(hero.xp, self.xp_thresholds)
        map_title = hero.spawn_map or "—"
        if hero.spawn_map:
            row = self.conn.execute(
                "SELECT title FROM maps WHERE rel_path = ?", (hero.spawn_map,)
            ).fetchone()
            if row and row["title"]:
                map_title = f"{queries.localized(self.conn, row['title'], self.lang)} ({hero.spawn_map})"
        waypoints = [
            wp for wp in queries.hyperspace_waypoints(self.conn)
            if any(s in hero.campaign_statuses for s in json.loads(wp["requires_status_json"] or "[]"))
        ]
        lines = [
            f"{hero.name}  (слот {hero.slot})",
            f"Клас: {hero.hero_class or '—'}   Рівень: {level if level is not None else '—'}"
            f"   XP: {hero.xp if hero.xp is not None else '—'}"
            f"   Час гри: {_format_time(hero.time_played)}"
            + ("   [permadeath]" if hero.permadeath else ""),
            f"Зараз на карті: {map_title} {hero.spawn_pos}",
            f"Відкрито вейпоїнтів гіперпростору: {len(waypoints)}"
            + (f" ({', '.join(wp['tooltip'] or '' for wp in waypoints)})" if waypoints else ""),
            f"Сил (powers): {len(hero.powers)}   Статусів кампанії: {len(hero.campaign_statuses)}",
        ]
        self.hero_summary.setPlainText("\n".join(lines))

    def _show_item_detail(self) -> None:
        sender_table = self.sender()  # type: ignore[attr-defined]
        if sender_table is None:
            return
        selected = sender_table.selectedItems()
        if not selected:
            return
        item_id = selected[0].data(Qt.ItemDataRole.UserRole)
        if not isinstance(item_id, int):
            return
        row = self.resolver.row(item_id)
        lines = [f"{self.resolver.name(item_id)}  (ID {item_id})"]
        if row is not None:
            lines.append(
                f"Якість: {self.resolver.quality(item_id) or '—'}"
                f"   Рівень: {self.resolver.level(item_id) if self.resolver.level(item_id) is not None else '—'}"
                f"   Ціна: {row['price'] if row['price'] is not None else '—'}"
                + ("   Квестовий" if row["is_quest"] else "")
            )
            if row["equip_flags"]:
                lines.append(f"Слоти: {row['equip_flags']}")
            flavor = queries.localized(self.conn, row["flavor"], self.lang) if row["flavor"] else ""
            if flavor:
                lines.append(flavor)
            fields = json.loads(row["fields_json"] or "{}")
            requires = fields.get("requires_stat", [])
            if requires:
                lines.append("Вимоги: " + "; ".join(requires))
        ext = self.extended.get(item_id)
        if ext is not None:
            lines.append(
                f"Згенерований предмет: базова основа ID {ext.base_item_id}, "
                f"рівень {ext.level}, якість {ext.quality} (бонуси масштабуються за рівнем)."
            )
        bonuses = queries.item_bonuses(self.conn, self.resolver.base_id(item_id))
        if bonuses:
            lines.append("Бонуси (основа): " + ", ".join(f"{b['stat']} {b['value']}" for b in bonuses))
        sources = queries.item_sources(self.conn, self.resolver.base_id(item_id))
        if sources:
            lines.append("Де знайти базову основу у грі:" if ext is not None else "Де знайти у грі:")
            seen: set[tuple[str, str]] = set()
            for source in sources[:12]:
                key = (source["source_type"], source["source_ref"])
                if key in seen:
                    continue
                seen.add(key)
                lines.append(f"  [{source['source_type']}] {source['source_ref']}")
        self.item_detail.setPlainText("\n".join(lines))
