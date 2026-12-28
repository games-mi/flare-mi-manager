"""Maps tab: schematic top-down rendering of a Flare map file.

Phase 4 renders the background tile layer as colored cells (true isometric
tileset rendering is a later phase) and overlays event / enemy / NPC points.
Wheel zooms, drag pans.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from flare_manager.core.catalog import parse_map
from flare_manager.core.flare_format import parse_file
from flare_manager.core.mod_stack import ModStack
from flare_manager.storage import queries

_PALETTE = [
    QColor("#3b5b3b"), QColor("#5b7a4a"), QColor("#7a6a4a"), QColor("#4a5a6a"),
    QColor("#6a4a3b"), QColor("#3b3b5b"), QColor("#5b3b4a"), QColor("#4a4a4a"),
    QColor("#6e7f5e"), QColor("#8a7a5a"), QColor("#546e7f"), QColor("#7f6e54"),
]


class MapCanvas(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(480, 360)
        self.tiles: list[list[int]] = []
        self.width_tiles = 0
        self.height_tiles = 0
        self.events: list[tuple[int, int, QColor, str]] = []
        self.scale = 4.0
        self.offset = QPoint(12, 12)
        self._drag_start: QPoint | None = None

    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y() / 120.0
        if steps:
            factor = 1.15 if steps > 0 else 1 / 1.15
            self.scale = max(0.5, min(24.0, self.scale * factor))
            self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.position().toPoint() - self.offset

    def mouseMoveEvent(self, event) -> None:
        if self._drag_start is not None:
            self.offset = event.position().toPoint() - self._drag_start
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_start = None

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#1a1d21"))
        cell = self.scale
        ox, oy = self.offset.x(), self.offset.y()
        for y, row in enumerate(self.tiles):
            for x, tile in enumerate(row):
                if tile == 0:
                    continue
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(_PALETTE[(tile * 7) % len(_PALETTE)])
                painter.drawRect(int(ox + x * cell), int(oy + y * cell), int(cell) + 1, int(cell) + 1)
        for x, y, color, _label in self.events:
            cx, cy = ox + x * cell, oy + y * cell
            painter.setBrush(color)
            painter.setPen(QPen(QColor("#ffffff"), 1))
            size = max(6.0, cell * 0.9)
            painter.drawEllipse(int(cx - size / 2), int(cy - size / 2), int(size), int(size))
        painter.end()


class MapsTab(QWidget):
    def __init__(self, conn: sqlite3.Connection, stack: ModStack | None, lang: str = "uk") -> None:
        super().__init__()
        self.conn = conn
        self.stack = stack
        self.lang = lang
        self._build_ui()
        self.refresh_list()

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.refresh_list()

    def select_map(self, rel_path: str) -> None:
        for index in range(self.map_list.count()):
            if self.map_list.item(index).data(Qt.ItemDataRole.UserRole) == rel_path:
                self.map_list.setCurrentRow(index)
                break

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.map_list = QListWidget()
        self.map_list.currentItemChanged.connect(self._load_selected)
        splitter.addWidget(self.map_list)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        toggles = QHBoxLayout()
        self.show_events = QCheckBox("Події")
        self.show_events.setChecked(True)
        self.show_enemies = QCheckBox("Вороги")
        self.show_enemies.setChecked(True)
        self.show_npcs = QCheckBox("NPC")
        self.show_npcs.setChecked(True)
        for toggle in (self.show_events, self.show_enemies, self.show_npcs):
            toggle.toggled.connect(self._load_selected)
            toggles.addWidget(toggle)
        toggles.addStretch(1)
        right_layout.addLayout(toggles)

        self.canvas = MapCanvas()
        right_layout.addWidget(self.canvas, 1)
        self.info_label = QLabel("Оберіть карту")
        self.info_label.setWordWrap(True)
        right_layout.addWidget(self.info_label)
        splitter.addWidget(right)
        splitter.setSizes([260, 900])
        root.addWidget(splitter, 1)

    def refresh_list(self) -> None:
        current = self._selected_rel()
        self.map_list.clear()
        for row in queries.list_maps(self.conn):
            title = queries.localized(self.conn, row["title"], self.lang) or row["rel_path"]
            item = QListWidgetItem(f"{title}\n{row['rel_path'].removeprefix('maps/')}")
            item.setData(Qt.ItemDataRole.UserRole, row["rel_path"])
            self.map_list.addItem(item)
            if row["rel_path"] == current:
                self.map_list.setCurrentItem(item)
        if self.map_list.count() and self.map_list.currentItem() is None:
            self.map_list.setCurrentRow(0)

    def _selected_rel(self) -> str | None:
        item = self.map_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _load_selected(self) -> None:
        rel = self._selected_rel()
        self.canvas.tiles = []
        self.canvas.events = []
        if rel is None:
            self.info_label.setText("Оберіть карту")
            self.canvas.update()
            return
        if self.stack is None:
            self.info_label.setText("Стек модів недоступний — схема карти не рендериться.")
            self.canvas.update()
            return
        resolved = self.stack.resolve(rel)
        if resolved is None:
            self.info_label.setText(f"Файл карти не знайдено у стеку модів: {rel}")
            self.canvas.update()
            return
        parsed = parse_file(resolved.path, resolver=self.stack)
        info = parse_map(parsed, rel)
        for section in parsed.sections_named("layer"):
            if section.get("type") != "background":
                continue
            tiles: list[list[int]] = []
            for entry in section.entries:
                if entry.key != "data":
                    continue
                for row_text in entry.extra:
                    row: list[int] = []
                    for part in row_text.split(","):
                        part = part.strip()
                        if part:
                            try:
                                row.append(int(part))
                            except ValueError:
                                row.append(0)
                    if row:
                        tiles.append(row)
            self.canvas.tiles = tiles
            break
        self.canvas.width_tiles = info.width or 0
        self.canvas.height_tiles = info.height or 0
        # Fit the whole map into the canvas when its size is known.
        if self.canvas.width() > 100 and self.canvas.tiles:
            cols = max(len(row) for row in self.canvas.tiles)
            rows = len(self.canvas.tiles)
            fit = min(
                (self.canvas.width() - 24) / max(cols, 1),
                (self.canvas.height() - 24) / max(rows, 1),
            )
            if fit > 0:
                self.canvas.scale = max(0.5, min(24.0, fit))
                self.canvas.offset = QPoint(12, 12)

        points: list[tuple[int, int, QColor, str]] = []
        if self.show_events.isChecked():
            for event in info.events:
                if len(event.location) >= 2:
                    color = QColor("#e0c35a") if event.intermap_rel else QColor("#c0c0c0")
                    points.append((event.location[0], event.location[1], color, event.tooltip or ""))
        if self.show_enemies.isChecked():
            for fields in info.enemy_fields:
                loc = fields.get("location", [""])[0]
                parts = [p.strip() for p in loc.split(",")]
                if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                    points.append((int(parts[0]), int(parts[1]), QColor("#d95f4b"), fields.get("category", ["enemy"])[0]))
        if self.show_npcs.isChecked():
            for fields in info.npc_fields:
                loc = fields.get("location", [""])[0]
                parts = [p.strip() for p in loc.split(",")]
                if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                    points.append((int(parts[0]), int(parts[1]), QColor("#5aa2e0"), Path(fields.get("filename", ["npc"])[0]).stem))
        self.canvas.events = points
        self.canvas.update()
        self.info_label.setText(
            f"{info.title or rel} — {info.width}×{info.height} тайлів, "
            f"подій: {len(info.events)}, точок на схемі: {len(points)} "
            "(жовтий — перехід на іншу карту)"
        )
