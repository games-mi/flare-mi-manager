"""Items tab: filterable catalog table + detail pane with sources."""

from __future__ import annotations

import json
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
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

from flare_manager.storage import queries

_SOURCE_LABELS = {
    "enemy": "Ворог",
    "chest": "Скриня",
    "vendor": "Торговець",
    "quest_reward": "Нагорода NPC",
    "quest_drop": "Квест-дроп",
}


def _short_source(path: str) -> str:
    marker = "/mods/"
    index = path.find(marker)
    return path[index + 1 :] if index >= 0 else path


class ItemsTab(QWidget):
    def __init__(self, conn: sqlite3.Connection, lang: str = "uk", icon_provider=None) -> None:
        super().__init__()
        self.conn = conn
        self.lang = lang
        self.icon_provider = icon_provider
        self._build_ui()
        self.refresh()

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        filters = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Пошук за назвою або ID…")
        self.search_edit.textChanged.connect(self.refresh)

        self.quality_combo = QComboBox()
        self.quality_combo.addItem("Якість: усі", None)
        for quality in queries.list_qualities(self.conn):
            self.quality_combo.addItem(f"Якість: {quality}", quality)
        self.quality_combo.currentIndexChanged.connect(self.refresh)

        self.unique_check = QCheckBox("Тільки унікальні (не квестові)")
        self.unique_check.toggled.connect(self.refresh)

        self.quest_combo = QComboBox()
        self.quest_combo.addItem("Квестові: усі", "all")
        self.quest_combo.addItem("Квестові: тільки", "quest")
        self.quest_combo.addItem("Квестові: без", "nonquest")
        self.quest_combo.currentIndexChanged.connect(self.refresh)

        self.bonus_combo = QComboBox()
        self.bonus_combo.addItem("Бонус: усі", None)
        for stat, count in queries.list_bonus_stats(self.conn):
            self.bonus_combo.addItem(f"{stat} ({count})", stat)
        self.bonus_combo.currentIndexChanged.connect(self.refresh)

        self.bonus_min_spin = QDoubleSpinBox()
        self.bonus_min_spin.setRange(0, 100000)
        self.bonus_min_spin.setPrefix("≥ ")
        self.bonus_min_spin.setToolTip("Мінімальне значення бонуса (0 = будь-яке)")
        self.bonus_min_spin.valueChanged.connect(self.refresh)

        self.level_min_spin = QSpinBox()
        self.level_min_spin.setRange(0, 99)
        self.level_min_spin.setPrefix("Рівень ≥ ")
        self.level_min_spin.valueChanged.connect(self.refresh)
        self.level_max_spin = QSpinBox()
        self.level_max_spin.setRange(0, 99)
        self.level_max_spin.setValue(99)
        self.level_max_spin.setPrefix("≤ ")
        self.level_max_spin.valueChanged.connect(self.refresh)

        self.sort_combo = QComboBox()
        for label, key in (
            ("Назва", "name"), ("Рівень", "level"), ("Ціна", "price"), ("ID", "id")
        ):
            self.sort_combo.addItem(f"Сорт.: {label}", key)
        self.sort_combo.currentIndexChanged.connect(self.refresh)

        reset_button = QPushButton("Скинути")
        reset_button.clicked.connect(self._reset_filters)

        filters.addWidget(self.search_edit, 2)
        filters.addWidget(self.quality_combo)
        filters.addWidget(self.unique_check)
        filters.addWidget(self.quest_combo)
        filters.addWidget(self.bonus_combo)
        filters.addWidget(self.bonus_min_spin)
        filters.addWidget(self.level_min_spin)
        filters.addWidget(self.level_max_spin)
        filters.addWidget(self.sort_combo)
        filters.addWidget(reset_button)
        root.addLayout(filters)

        self.count_label = QLabel()
        root.addWidget(self.count_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Назва", "Якість", "Рів.", "Ціна", "Квест", "Бонуси"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            6, QHeaderView.ResizeMode.Stretch
        )
        self.table.itemSelectionChanged.connect(self._show_selected)
        splitter.addWidget(self.table)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        splitter.addWidget(self.detail)
        splitter.setSizes([760, 420])
        root.addWidget(splitter, 1)

    def select_item(self, item_id: int) -> None:
        self._reset_filters()
        self.search_edit.setText(str(item_id))
        for row_index in range(self.table.rowCount()):
            cell = self.table.item(row_index, 0)
            if cell is not None and cell.data(Qt.ItemDataRole.UserRole) == item_id:
                self.table.selectRow(row_index)
                break

    def _reset_filters(self) -> None:
        self.search_edit.clear()
        self.quality_combo.setCurrentIndex(0)
        self.unique_check.setChecked(False)
        self.quest_combo.setCurrentIndex(0)
        self.bonus_combo.setCurrentIndex(0)
        self.bonus_min_spin.setValue(0)
        self.level_min_spin.setValue(0)
        self.level_max_spin.setValue(99)
        self.refresh()

    def refresh(self) -> None:
        rows = queries.filter_items(
            self.conn,
            search=self.search_edit.text(),
            quality=self.quality_combo.currentData(),
            unique_only=self.unique_check.isChecked(),
            quest_mode=self.quest_combo.currentData() or "all",
            bonus_stat=self.bonus_combo.currentData(),
            bonus_min=self.bonus_min_spin.value() or None,
            level_min=self.level_min_spin.value() or None,
            level_max=self.level_max_spin.value() if self.level_max_spin.value() < 99 else None,
            sort=self.sort_combo.currentData() or "name",
        )
        self.table.setRowCount(len(rows))
        bonus_cache: dict[int, str] = {}
        for row_index, row in enumerate(rows):
            bonuses = queries.item_bonuses(self.conn, row["item_id"])
            bonus_text = ", ".join(f"{b['stat']} {b['value']}" for b in bonuses[:4])
            bonus_cache[row["item_id"]] = bonus_text
            values = [
                str(row["item_id"]),
                queries.localized(self.conn, row["name"], self.lang),
                row["quality"] or "",
                "" if row["level"] is None else str(row["level"]),
                "" if row["price"] is None else str(row["price"]),
                "так" if row["is_quest"] else "",
                bonus_text,
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, row["item_id"])
                if col == 1 and self.icon_provider is not None:
                    icon = self.icon_provider.icon_for(row["icon"])
                    if icon is not None:
                        cell.setIcon(icon)
                self.table.setItem(row_index, col, cell)
        self.count_label.setText(f"Знайдено предметів: {len(rows)}")
        self._current_bonus_cache = bonus_cache
        if rows:
            self.table.selectRow(0)
            # Row 0 may stay "selected" across a filter change without
            # emitting selectionChanged; refresh the detail pane explicitly.
            self._show_selected()
        else:
            self.detail.clear()

    def _show_selected(self) -> None:
        selected = self.table.selectedItems()
        if not selected:
            return
        item_id = selected[0].data(Qt.ItemDataRole.UserRole)
        row = self.conn.execute("SELECT * FROM items WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            return
        fields = json.loads(row["fields_json"] or "{}")
        lines = [
            f"{queries.localized(self.conn, row['name'], self.lang)}  (ID {item_id})",
            (
                f"Якість: {row['quality'] or '—'}"
                f"   Рівень: {row['level'] if row['level'] is not None else '—'}"
                f"   Ціна: {row['price'] if row['price'] is not None else '—'}"
                f"   Продаж: {row['price_sell'] if row['price_sell'] is not None else '—'}"
            ),
        ]
        if row["equip_flags"]:
            lines.append(f"Слоти: {row['equip_flags']}")
        if row["is_quest"]:
            lines.append("Квестовий предмет (між героями не переноситься).")
        flavor = queries.localized(self.conn, row["flavor"], self.lang) if row["flavor"] else ""
        if flavor:
            lines.append(f"Опис: {flavor}")

        requires = fields.get("requires_stat", [])
        if requires:
            lines.append("\nВимоги:")
            lines.extend(f"  {req}" for req in requires)

        bonuses = queries.item_bonuses(self.conn, item_id)
        if bonuses:
            lines.append("\nБонуси:")
            lines.extend(f"  {b['stat']}: {b['value']}" for b in bonuses)

        sources = queries.item_sources(self.conn, item_id)
        lines.append("\nДе знайти:")
        if not sources:
            lines.append("  (у даних гри не знайдено — можливо, квестовий скрипт)")
        else:
            shown = 0
            seen: set[tuple[str, str]] = set()
            for source in sources:
                key = (source["source_type"], source["source_ref"])
                if key in seen:
                    continue
                seen.add(key)
                label = _SOURCE_LABELS.get(source["source_type"], source["source_type"])
                lines.append(f"  [{label}] {source['source_ref']} ({source['detail']})")
                shown += 1
                if shown >= 60:
                    lines.append("  …")
                    break

        if row["source_file"]:
            lines.append(f"\nВизначення: {_short_source(row['source_file'])}")
        self.detail.setPlainText("\n".join(lines))
