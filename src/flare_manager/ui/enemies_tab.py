"""Enemies tab: filterable enemy table + combat/loot/spawn detail pane."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flare_manager.core.models import HeroSave
from flare_manager.core.save_reader import find_heroes
from flare_manager.storage import queries
from flare_manager.storage.settings import AppSettings

CAMPAIGN = "empyrean"  # same campaign saves dir as QuestsTab/HeroesTab

_STAT_LABELS = {
    "hp": "HP",
    "accuracy": "Точність",
    "avoidance": "Ухилення",
    "poise": "Стійкість",
    "absorb_min": "Поглинання мін.",
    "absorb_max": "Поглинання макс.",
    "dmg_melee_min": "Шкода melee мін.",
    "dmg_melee_max": "Шкода melee макс.",
    "dmg_ranged_min": "Шкода ranged мін.",
    "dmg_ranged_max": "Шкода ranged макс.",
    "dmg_ment_min": "Шкода ment мін.",
    "dmg_ment_max": "Шкода ment макс.",
    "ice_resist": "Опір льоду",
    "fire_resist": "Опір вогню",
    "lightning_resist": "Опір блискавці",
    "dark_resist": "Опір темряві",
}

_SCALAR_LABELS = (
    ("speed", "Швидкість"),
    ("cooldown", "Кулдаун атаки"),
    ("turn_delay", "Затримка повороту"),
    ("melee_range", "Дальність melee"),
    ("threat_range", "Дальність виявлення"),
    ("chance_pursue", "Шанс переслідування"),
    ("chance_flee", "Шанс втечі"),
    ("xp_scaling", "Масштаб XP"),
    ("loot_count", "Предметів з луту за раз"),
)


def _short_source(path: str) -> str:
    marker = "/mods/"
    index = path.find(marker)
    return path[index + 1 :] if index >= 0 else path


def _stat_label(key: str) -> str:
    label = _STAT_LABELS.get(key, key)
    return label if label == key else f"{label} ({key})"


def _stats_dict(fields: dict) -> dict[str, str]:
    """``stat=key,value`` entries as an ordered dict (last value wins)."""
    stats: dict[str, str] = {}
    for raw in fields.get("stat", []):
        key, _, value = raw.partition(",")
        stats[key.strip()] = value.strip()
    return stats


def _last(fields: dict, key: str) -> str | None:
    values = fields.get(key)
    return values[-1] if values else None


class EnemiesTab(QWidget):
    # Navigation requests for MainWindow: open a map / an item in their tabs.
    open_map = Signal(str)
    open_item = Signal(int)

    def __init__(
        self,
        conn: sqlite3.Connection,
        saves_dir: Path | None = None,
        lang: str = "uk",
        settings_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.conn = conn
        self.saves_dir = Path(saves_dir) if saves_dir else None
        self.lang = lang
        self.settings_path = Path(settings_path) if settings_path else None
        self.heroes: list[HeroSave] = self._load_heroes()
        # Persisted-control state (settings.json); filled by _restore_state().
        self._restoring = False
        self._selected_rel: str | None = None
        self._current_spawn_maps: list[str] = []
        self._build_ui()
        self.refresh()

    # -- heroes -------------------------------------------------------------------
    def _load_heroes(self) -> list[HeroSave]:
        campaign_dir = self.saves_dir / CAMPAIGN if self.saves_dir else None
        return find_heroes(campaign_dir) if campaign_dir else []

    def _selected_hero(self) -> HeroSave | None:
        slot = self.hero_combo.currentData()
        return next((h for h in self.heroes if h.slot == slot), None)

    @staticmethod
    def _is_boss(entry: dict) -> bool:
        return bool(entry.get("defeat_status"))

    @staticmethod
    def _hero_defeated(entry: dict, hero: HeroSave | None) -> bool:
        status = entry.get("defeat_status")
        return bool(status) and hero is not None and status in hero.campaign_statuses

    # -- persisted control state (settings.json) ----------------------------------
    # Mirrors ItemsTab: search/filters/sort controls, hero, selected enemy,
    # the main splitter and the table column widths.
    def _restore_state(self) -> None:
        if self.settings_path is None:
            return
        settings = AppSettings.load(self.settings_path)
        self._selected_rel = settings.enemies_selected_rel
        self._restoring = True
        try:
            if settings.enemies_search_text:
                self.search_edit.blockSignals(True)
                self.search_edit.setText(settings.enemies_search_text)
                self.search_edit.blockSignals(False)
            for combo, value in (
                (self.category_combo, settings.enemies_category),
                (self.rarity_combo, settings.enemies_rarity),
                (self.boss_combo, settings.enemies_boss_mode),
                (self.defeated_combo, settings.enemies_defeated_mode),
                (self.sort_combo, settings.enemies_sort),
            ):
                if value is None:
                    continue
                index = combo.findData(value)
                if index >= 0:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(index)
                    combo.blockSignals(False)
            if settings.enemies_hero_slot is not None:
                index = self.hero_combo.findData(settings.enemies_hero_slot)
                if index >= 0:
                    self.hero_combo.blockSignals(True)
                    self.hero_combo.setCurrentIndex(index)
                    self.hero_combo.blockSignals(False)
            for spin, value in (
                (self.level_min_spin, settings.enemies_level_min),
                (self.level_max_spin, settings.enemies_level_max),
            ):
                if value is None:
                    continue
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)
            sizes = settings.enemies_splitter_sizes
            if sizes and len(sizes) == 2 and all(v > 0 for v in sizes):
                self.splitter.setSizes([int(v) for v in sizes])
            widths = settings.enemies_column_widths
            if widths and len(widths) == self.table.columnCount() and all(
                v > 0 for v in widths
            ):
                for column, width in enumerate(widths):
                    self.table.setColumnWidth(column, int(width))
        finally:
            self._restoring = False
        self._sync_defeated_combo()

    def save_state(self) -> None:
        """Flush persisted state now (MainWindow calls this on close)."""
        self._save_state()

    def _save_state(self, *_args: object) -> None:
        if self.settings_path is None or self._restoring:
            return
        selected_rel = self._table_selected_rel()
        if selected_rel is not None:
            self._selected_rel = selected_rel
        try:
            settings = AppSettings.load(self.settings_path)
            settings.enemies_search_text = self.search_edit.text() or None
            settings.enemies_category = self.category_combo.currentData()
            settings.enemies_rarity = self.rarity_combo.currentData()
            settings.enemies_boss_mode = self.boss_combo.currentData() or "all"
            settings.enemies_defeated_mode = self.defeated_combo.currentData() or "all"
            settings.enemies_hero_slot = self.hero_combo.currentData()
            settings.enemies_level_min = self.level_min_spin.value()
            settings.enemies_level_max = self.level_max_spin.value()
            settings.enemies_sort = self.sort_combo.currentData() or "name"
            settings.enemies_selected_rel = self._selected_rel
            sizes = self.splitter.sizes()
            if len(sizes) == 2 and all(v > 0 for v in sizes):
                settings.enemies_splitter_sizes = [int(v) for v in sizes]
            widths = [
                self.table.columnWidth(column)
                for column in range(self.table.columnCount())
            ]
            if widths and all(v > 0 for v in widths):
                settings.enemies_column_widths = widths
            settings.save(self.settings_path)
        except OSError:
            pass  # persisted UI state is a nicety; never break the UI over it

    def _table_selected_rel(self) -> str | None:
        selected = self.table.selectedItems()
        if not selected:
            return None
        value = selected[0].data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, str) and value else None

    def _on_column_resized(self, logical_index: int, *_args: object) -> None:
        # Columns 0 and 5 are stretch-to-fill: they resize with the window
        # and have no meaningful persisted width.
        if logical_index in (0, 5):
            return
        self._save_state()

    # -- combos ---------------------------------------------------------------------
    def _rebuild_combo(self, combo: QComboBox, items: list[tuple[str, object]]) -> None:
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for label, value in items:
            combo.addItem(label, value)
        for index in range(combo.count()):
            if combo.itemData(index) == current:
                combo.setCurrentIndex(index)
                break
        combo.blockSignals(False)

    def _rebuild_filter_combos(self) -> None:
        self._rebuild_combo(
            self.category_combo,
            [("Категорія: усі", None)]
            + [
                (f"{category} ({count})", category)
                for category, count in queries.list_enemy_categories(self.conn)
            ],
        )
        self._rebuild_combo(
            self.rarity_combo,
            [("Рідкість: усі", None)]
            + [(f"Рідкість: {rarity}", rarity) for rarity in queries.list_enemy_rarities(self.conn)]
            + [("Рідкість: не вказана", queries.ENEMY_NO_RARITY)],
        )

    def _rebuild_hero_combo(self) -> None:
        self._rebuild_combo(
            self.hero_combo,
            [("Герой: усі (без статусу босів)", None)]
            + [
                (f"Герой: {hero.name} (слот {hero.slot})", hero.slot)
                for hero in self.heroes
            ],
        )
        self._sync_defeated_combo()

    def _sync_defeated_combo(self) -> None:
        # Boss-kill tracking only makes sense against a concrete hero.
        self.defeated_combo.setEnabled(self.hero_combo.currentData() is not None)

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.refresh()

    def refresh_all(self) -> None:
        self.heroes = self._load_heroes()
        self._rebuild_hero_combo()
        self._rebuild_filter_combos()
        self.refresh()

    # -- UI construction --------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        filters = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Пошук за назвою, категорією або файлом…")
        self.search_edit.textChanged.connect(self.refresh)
        self.search_edit.textChanged.connect(self._save_state)

        self.category_combo = QComboBox()
        self.category_combo.currentIndexChanged.connect(self.refresh)
        self.category_combo.currentIndexChanged.connect(self._save_state)

        self.rarity_combo = QComboBox()
        self.rarity_combo.currentIndexChanged.connect(self.refresh)
        self.rarity_combo.currentIndexChanged.connect(self._save_state)

        self.boss_combo = QComboBox()
        self.boss_combo.addItem("Боси: усі", "all")
        self.boss_combo.addItem("Боси: тільки боси", "boss")
        self.boss_combo.addItem("Боси: тільки звичайні", "nonboss")
        self.boss_combo.currentIndexChanged.connect(self.refresh)
        self.boss_combo.currentIndexChanged.connect(self._save_state)

        self.level_min_spin = QSpinBox()
        self.level_min_spin.setRange(0, 99)
        self.level_min_spin.setPrefix("Рівень ≥ ")
        self.level_min_spin.valueChanged.connect(self.refresh)
        self.level_min_spin.valueChanged.connect(self._save_state)
        self.level_max_spin = QSpinBox()
        self.level_max_spin.setRange(0, 99)
        self.level_max_spin.setValue(99)
        self.level_max_spin.setPrefix("≤ ")
        self.level_max_spin.valueChanged.connect(self.refresh)
        self.level_max_spin.valueChanged.connect(self._save_state)

        self.sort_combo = QComboBox()
        for label, key in (
            ("Назва", "name"), ("Рівень", "level"), ("XP", "xp"), ("HP", "hp")
        ):
            self.sort_combo.addItem(f"Сорт.: {label}", key)
        self.sort_combo.currentIndexChanged.connect(self.refresh)
        self.sort_combo.currentIndexChanged.connect(self._save_state)

        reset_button = QPushButton("Скинути")
        reset_button.clicked.connect(self._reset_filters)

        filters.addWidget(self.search_edit, 2)
        filters.addWidget(self.category_combo)
        filters.addWidget(self.rarity_combo)
        filters.addWidget(self.boss_combo)
        filters.addWidget(self.level_min_spin)
        filters.addWidget(self.level_max_spin)
        filters.addWidget(self.sort_combo)
        filters.addWidget(reset_button)
        root.addLayout(filters)

        second_row = QHBoxLayout()
        self.hero_combo = QComboBox()
        self.hero_combo.currentIndexChanged.connect(self.refresh)
        self.hero_combo.currentIndexChanged.connect(self._on_hero_changed)
        self.hero_combo.currentIndexChanged.connect(self._save_state)
        second_row.addWidget(self.hero_combo)

        self.defeated_combo = QComboBox()
        self.defeated_combo.addItem("Боси героя: усі", "all")
        self.defeated_combo.addItem("Боси героя: переможені", "defeated")
        self.defeated_combo.addItem("Боси героя: ще живі", "alive")
        self.defeated_combo.setToolTip(
            "Фільтр за статусом поразки босів у обраного героя (потрібен герой вище)"
        )
        self.defeated_combo.currentIndexChanged.connect(self.refresh)
        self.defeated_combo.currentIndexChanged.connect(self._save_state)
        second_row.addWidget(self.defeated_combo)

        self.count_label = QLabel()
        second_row.addWidget(self.count_label)
        second_row.addStretch(1)

        self.map_button = QPushButton("Показати на мапі")
        self.map_button.setToolTip("Відкрити першу карту, де зустрічається цей ворог, у вкладці «Мапи»")
        self.map_button.clicked.connect(self._open_first_spawn_map)
        second_row.addWidget(self.map_button)
        root.addLayout(second_row)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter = self.splitter

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Назва", "Рів.", "XP", "HP", "Рідкість", "Категорії", "Бос"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            5, QHeaderView.ResizeMode.Stretch
        )
        self.table.itemSelectionChanged.connect(self._show_selected)
        self.table.itemSelectionChanged.connect(self._save_state)
        splitter.addWidget(self.table)

        right_splitter = QSplitter(Qt.Orientation.Vertical)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        right_splitter.addWidget(self.detail)

        loot_panel = QWidget()
        loot_layout = QVBoxLayout(loot_panel)
        loot_layout.setContentsMargins(0, 0, 0, 0)
        loot_layout.addWidget(
            QLabel("Лут ворога (подвійний клік по предмету — відкрити у «Предметах»):")
        )
        self.loot_table = QTableWidget(0, 5)
        self.loot_table.setHorizontalHeaderLabels(
            ["Предмет", "Рів.", "Шанс", "Кільк.", "Джерело"]
        )
        self.loot_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.loot_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.loot_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.loot_table.itemDoubleClicked.connect(self._on_loot_double_clicked)
        loot_layout.addWidget(self.loot_table, 1)
        right_splitter.addWidget(loot_panel)
        right_splitter.setSizes([430, 230])
        splitter.addWidget(right_splitter)
        splitter.setSizes([720, 520])
        root.addWidget(splitter, 1)

        self._rebuild_hero_combo()
        self._rebuild_filter_combos()
        self._restore_state()
        self.splitter.splitterMoved.connect(self._save_state)
        self.table.horizontalHeader().sectionResized.connect(self._on_column_resized)

    def _on_hero_changed(self, *_args: object) -> None:
        self._sync_defeated_combo()

    def _open_first_spawn_map(self) -> None:
        if self._current_spawn_maps:
            self.open_map.emit(self._current_spawn_maps[0])

    def _on_loot_double_clicked(self, item: QTableWidgetItem) -> None:
        value = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            self.open_item.emit(value)

    # -- filtering / selection ---------------------------------------------------------
    def select_enemy(self, rel_path: str) -> None:
        self._selected_rel = rel_path
        self._reset_filters()
        for row_index in range(self.table.rowCount()):
            cell = self.table.item(row_index, 0)
            if cell is not None and cell.data(Qt.ItemDataRole.UserRole) == rel_path:
                self.table.selectRow(row_index)
                break

    def _reset_filters(self) -> None:
        # Block nothing: each reset control refreshes; harmless at this size.
        self.search_edit.clear()
        self.category_combo.setCurrentIndex(0)
        self.rarity_combo.setCurrentIndex(0)
        self.boss_combo.setCurrentIndex(0)
        self.defeated_combo.setCurrentIndex(0)
        self.hero_combo.setCurrentIndex(0)
        self.level_min_spin.setValue(0)
        self.level_max_spin.setValue(99)
        self.refresh()

    def refresh(self) -> None:
        hero = self._selected_hero()
        rows = queries.filter_enemies(
            self.conn,
            search=self.search_edit.text(),
            category=self.category_combo.currentData(),
            rarity=self.rarity_combo.currentData(),
            boss_mode=self.boss_combo.currentData() or "all",
            level_min=self.level_min_spin.value() or None,
            level_max=self.level_max_spin.value() if self.level_max_spin.value() < 99 else None,
            sort=self.sort_combo.currentData() or "name",
        )
        boss_total = sum(1 for row in rows if self._is_boss(row))
        defeated_total = sum(1 for row in rows if self._hero_defeated(row, hero))

        defeated_mode = self.defeated_combo.currentData() or "all"
        if hero is not None and defeated_mode != "all":
            want_defeated = defeated_mode == "defeated"
            rows = [
                row
                for row in rows
                if self._is_boss(row) and self._hero_defeated(row, hero) == want_defeated
            ]

        self.table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            categories = ", ".join(
                c.strip() for c in (row["categories"] or "").split(",") if c.strip()
            )
            if not self._is_boss(row):
                boss_text = ""
            elif hero is None:
                boss_text = "☠ бос"
            elif self._hero_defeated(row, hero):
                boss_text = "☠ переможено"
            else:
                boss_text = "☠ не переможено"
            values = [
                queries.localized(self.conn, row["name"], self.lang) or row["rel_path"],
                "" if row["level"] is None else str(row["level"]),
                "" if row["xp"] is None else str(row["xp"]),
                "" if row["hp"] is None else str(row["hp"]),
                row["rarity"] or "—",
                categories,
                boss_text,
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, row["rel_path"])
                self.table.setItem(row_index, col, cell)
        count_text = f"Знайдено ворогів: {len(rows)}"
        if boss_total:
            count_text += f" (босів: {boss_total})"
        if hero is not None and boss_total:
            count_text += f" • переможено героєм {hero.name}: {defeated_total}/{boss_total}"
        self.count_label.setText(count_text)
        if rows:
            target = 0
            if self._selected_rel is not None:
                for row_index, row in enumerate(rows):
                    if row["rel_path"] == self._selected_rel:
                        target = row_index
                        break
            self.table.selectRow(target)
            cell = self.table.item(target, 0)
            if cell is not None:
                self.table.scrollToItem(cell)
            self._show_selected()
        else:
            self._selected_rel = None
            self._current_spawn_maps = []
            self.map_button.setEnabled(False)
            self.detail.clear()
            self.loot_table.setRowCount(0)

    # -- detail pane ---------------------------------------------------------------------
    def _show_selected(self) -> None:
        rel = self._table_selected_rel()
        if rel is None:
            return
        self._selected_rel = rel
        row = self.conn.execute("SELECT * FROM enemies WHERE rel_path = ?", (rel,)).fetchone()
        if row is None:
            return
        fields = json.loads(row["fields_json"] or "{}")
        hero = self._selected_hero()
        name = queries.localized(self.conn, row["name"], self.lang) or rel
        categories = [c.strip() for c in (row["categories"] or "").split(",") if c.strip()]
        hp = queries.enemy_hp(fields)
        lines = [
            f"{name}  ({rel})",
            (
                f"Рівень: {row['level'] if row['level'] is not None else '—'}"
                f"   XP: {row['xp'] if row['xp'] is not None else '—'}"
                f"   HP: {hp if hp is not None else '—'}"
                f"   Рідкість: {row['rarity'] or 'не вказана'}"
            ),
            f"Категорії: {', '.join(categories) or '—'}",
        ]

        if row["defeat_status"]:
            lines.append(f"\nБос. Статус поразки: {row['defeat_status']}")
            if self.heroes:
                defeated_by = [
                    h.name for h in self.heroes if row["defeat_status"] in h.campaign_statuses
                ]
                lines.append(
                    f"  Переможено героями: {', '.join(defeated_by) if defeated_by else 'жодним'}"
                )
            if hero is not None:
                done = row["defeat_status"] in hero.campaign_statuses
                lines.append(
                    f"  Герой {hero.name}: {'переможено ☠' if done else 'ще не переможено'}"
                )

        stats = _stats_dict(fields)
        if stats:
            lines.append("\nБойові характеристики:")
            for key, value in stats.items():
                lines.append(f"  {_stat_label(key)}: {value}")
        scalar_lines = [
            f"  {label}: {_last(fields, key)}"
            for key, label in _SCALAR_LABELS
            if _last(fields, key) is not None
        ]
        if scalar_lines:
            lines.append("\nПараметри:")
            lines.extend(scalar_lines)
        flags = [
            f"{key}={_last(fields, key)}"
            for key in ("humanoid", "flying", "lifeform", "combat_style")
            if _last(fields, key) is not None
        ]
        if flags:
            lines.append(f"Особливості: {', '.join(flags)}")

        powers: list[str] = []
        seen_powers: set[str] = set()
        for raw in fields.get("power", []):
            if raw in seen_powers:
                continue
            seen_powers.add(raw)
            parts = [p.strip() for p in raw.split(",")]
            if len(parts) >= 2:
                weight = f" ×{parts[2]}" if len(parts) >= 3 and parts[2] else ""
                powers.append(f"{parts[0]} #{parts[1]}{weight}")
            else:
                powers.append(raw)
        lines.append(
            f"\nАтаки (power): {', '.join(powers) if powers else '—'}"
        )
        passive = _last(fields, "passive_powers")
        if passive is not None:
            lines.append(f"Пасивні сили (passive_powers): {passive}")
        per_level = fields.get("stat_per_level", [])
        if per_level:
            lines.append("\nЗростання за рівень (stat_per_level):")
            for raw in per_level:
                key, _, value = raw.partition(",")
                lines.append(f"  {_stat_label(key.strip())}: +{value.strip()}")

        spawns = queries.enemy_spawns(self.conn, rel)
        self._current_spawn_maps = [spawn["map_rel"] for spawn in spawns]
        self.map_button.setEnabled(bool(spawns))
        lines.append("\nДе зустрічається (за категоріями на мапах):")
        if not spawns:
            lines.append("  (спавнів за категоріями не знайдено — можливо, ставиться подією квесту)")
        else:
            for spawn in spawns[:30]:
                title = queries.localized(self.conn, spawn["title"], self.lang) or spawn["map_rel"]
                spawn_level = spawn["spawn_level"] if spawn["spawn_level"] is not None else "—"
                lines.append(
                    f"  {title} ({spawn['map_rel']}) — рів. спавну {spawn_level},"
                    f" точок: {spawn['points']}, ворогів ≈ {spawn['total']}"
                )
            if len(spawns) > 30:
                lines.append("  …")

        loot = queries.enemy_loot(self.conn, rel)
        lines.append("\nЛут:")
        if not loot["tables"] and not loot["direct"] and not loot["quest"]:
            lines.append("  (луту не вказано)")
        for loot_rel, entries in loot["tables"]:
            lines.append(f"  [{loot_rel}] — позицій: {len(entries)} (таблиця луту нижче)")
        for entry in loot["direct"]:
            lines.append(f"  Прямий дроп: {self._loot_entry_name(entry)}")
        for entry in loot["quest"]:
            lines.append(
                f"  Квест-дроп: {self._loot_entry_name(entry)}"
                f" — коли виконано '{entry['condition']}', видає статус '{entry['set_status']}'"
            )

        related_statuses = {entry["condition"] for entry in loot["quest"]}
        related_statuses.update(entry["set_status"] for entry in loot["quest"])
        if row["defeat_status"]:
            related_statuses.add(row["defeat_status"])
        related_quests = queries.quests_for_statuses(self.conn, related_statuses)
        if related_quests:
            lines.append("\nПов'язані квести:")
            for quest_rel, quest_name in related_quests[:10]:
                lines.append(
                    f"  {queries.localized(self.conn, quest_name, self.lang) or quest_rel}"
                    f" ({quest_rel})"
                )

        if row["source_file"]:
            lines.append(f"\nВизначення: {_short_source(row['source_file'])}")
        self.detail.setPlainText("\n".join(lines))
        self._fill_loot_table(loot)

    def _loot_entry_name(self, entry: dict) -> str:
        if entry["item_id"] is None:
            return "Золото"
        name = queries.localized(self.conn, entry["name"], self.lang) if entry["name"] else ""
        return name or f"Предмет {entry['item_id']}"

    def _fill_loot_table(self, loot: dict) -> None:
        entries: list[dict] = []
        for _loot_rel, table_entries in loot["tables"]:
            entries.extend(table_entries)
        entries.extend(loot["direct"])
        entries.extend(loot["quest"])
        self.loot_table.setRowCount(len(entries))
        for row_index, entry in enumerate(entries):
            if entry["source"] == "direct":
                source = "прямий дроп"
            elif entry["source"] == "quest":
                source = f"квест: {entry['condition']} → {entry['set_status']}"
            else:
                source = entry["source"]
            chance_text = "—" if entry["chance"] is None else f"{entry['chance']}%"
            count_text = entry["count_text"] or "—"
            if entry["requires_level"]:
                count_text += f" (рів. героя {entry['requires_level']})"
            level_text = "" if entry["level"] is None else str(entry["level"])
            values = [
                self._loot_entry_name(entry),
                level_text,
                chance_text,
                count_text,
                source,
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                cell.setData(Qt.ItemDataRole.UserRole, entry["item_id"])
                self.loot_table.setItem(row_index, col, cell)
