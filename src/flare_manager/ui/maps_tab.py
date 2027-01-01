"""Maps tab: schematic rendering of a Flare map, rotated as in-game.

The map list is a table (English title / Ukrainian title / file name).
The canvas draws the collision layer as a schematic floor plan — passable
tiles dark, walls/relief grey, void slate — rotated +45 degrees clockwise
by default so east points down-right and south down-left, like Flare's
isometric view.  Wheel zooms (anchored at the cursor), drag pans, and
clicking/hovering a marker shows its details.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from flare_manager.core.catalog import parse_map
from flare_manager.core.flare_format import ParsedFile, parse_file
from flare_manager.core.mod_stack import ModStack
from flare_manager.core.models import MapInfo
from flare_manager.storage import queries
from flare_manager.storage.settings import AppSettings

# Marker colours, one per filter category (same hues as the filter dots).
KIND_COLORS = {
    "enemy": QColor("#ef4444"),
    "loot": QColor("#f59e0b"),
    "intermap": QColor("#38bdf8"),
    "npc": QColor("#4ade80"),
    "event": QColor("#c084fc"),
}

# Schematic tile colours.
_FLOOR = (QColor("#121922"), QColor("#10161f"))  # passable (collision 0)
_WALL = (QColor("#55657c"), QColor("#4e5e75"))  # walls / relief (1, 2, 4, ...)
_VOID = (QColor("#2d394c"), QColor("#2a3547"))  # outside the map (3 / empty)
_BACKGROUND = (QColor("#263448"), QColor("#243144"))  # tileset floor, no collision

_DETAILS_HINT = (
    "Наведіть або клікніть на будь-яку позначку на карті, щоб побачити "
    "координати, категорію ворога, лут або цільову карту переходу."
)

_STYLESHEET = """
#mapsTab { background: #0f141e; color: #e6ebf2; font-size: 13px; }
#mapsTab QLabel { background: transparent; color: #dbe4f0; }
#sectionTitle { color: #8fa0b8; font-weight: 700; font-size: 12px; }
#mapSection { background: #151c29; border: 1px solid #27334a; border-radius: 10px; }
#statCard { background: #101623; border: 1px solid #27334a; border-radius: 8px; }
#statLabel { color: #8fa0b8; font-size: 11px; }
#statValue { color: #ffffff; font-size: 18px; font-weight: 700; }
#mapHeader { background: #131927; border-bottom: 1px solid #27334a; }
#mapTitle { font-size: 14px; font-weight: 700; color: #f1f5f9; }
#mapHint { color: #8fa0b8; font-size: 12px; }
#mapActionButton { background: #232f45; color: #e6ebf2; border: 1px solid #33415e;
                   border-radius: 6px; padding: 3px 4px; font-size: 11px; }
#mapActionButton:hover { background: #2e3c58; }
QPushButton { background: #232f45; color: #e6ebf2; border: 1px solid #33415e;
              border-radius: 7px; padding: 7px 10px; }
QPushButton:hover { background: #2e3c58; }
QLineEdit { background: #0f1622; color: #e6ebf2; border: 1px solid #2b3648;
            border-radius: 7px; padding: 7px 9px; }
QLineEdit:focus { border: 1px solid #f5a623; }
QTableWidget { background: #121926; color: #e6ebf2; alternate-background-color: #162031;
               gridline-color: #26334a; border: 1px solid #27334a;
               border-radius: 8px; selection-background-color: #33527f;
               selection-color: #ffffff; outline: none; }
QTableWidget::item { padding: 4px 6px; }
QHeaderView::section { background: #1c2636; color: #aebacd; border: none;
                       border-right: 1px solid #27334a; padding: 6px; font-weight: 700; }
QScrollArea { background: transparent; border: none; }
QCheckBox { color: #e6ebf2; spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px;
                       border: 1px solid #475569; background: #0f1622; }
QCheckBox::indicator:checked { background: #3b82f6; border: 1px solid #3b82f6; }
QScrollBar:vertical { background: #121926; width: 11px; margin: 0; }
QScrollBar::handle:vertical { background: #33415e; min-height: 24px; border-radius: 5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


@dataclass
class MapMarker:
    """One clickable point on the map (tile coordinates, centre-based)."""

    x: float
    y: float
    kind: str  # enemy | loot | intermap | npc | event
    color: QColor
    title: str
    detail: str  # multi-line text for the details pane / tooltip
    w: int = 1
    h: int = 1


@dataclass
class SpawnZone:
    x: int
    y: int
    w: int
    h: int
    title: str
    detail: str


class MapCanvas(QWidget):
    """Rotated schematic map: wheel zoom, drag pan, click/hover markers."""

    marker_hovered = Signal(int)
    marker_selected = Signal(int)
    view_changed = Signal()  # zoom (wheel) or pan (drag) changed scale/offset

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("mapCanvas")
        self.setMinimumSize(480, 360)
        self.setMouseTracking(True)
        self.tiles: list[list[int]] = []  # background layer
        self.collision: list[list[int]] = []
        self.width_tiles = 0
        self.height_tiles = 0
        self.markers: list[MapMarker] = []
        self.events = self.markers  # legacy alias (existing callers/tests)
        self.zones: list[SpawnZone] = []
        self.scale = 4.0  # pixels per tile
        self.offset = QPointF(12, 12)  # screen position of map origin (0, 0)
        self.angle = 45.0  # degrees clockwise, as in-game
        self.show_collision = True
        self.show_zones = False
        self.hovered_index = -1
        self.selected_index = -1
        self._drag_start: QPointF | None = None
        self._offset_start = QPointF()
        self._moved = False
        self._auto_fit = True

    # -- data ------------------------------------------------------------
    def set_map(
        self,
        tiles: list[list[int]],
        collision: list[list[int]],
        width: int | None,
        height: int | None,
    ) -> None:
        self.tiles = tiles
        self.collision = collision or []
        rows = max(len(tiles), len(collision))
        cols = 0
        for grid in (tiles, collision):
            for row in grid:
                cols = max(cols, len(row))
        self.width_tiles = max(width or 0, cols)
        self.height_tiles = max(height or 0, rows)
        self.hovered_index = -1
        self.selected_index = -1
        self._auto_fit = True
        if self.width() > 50 and self.height() > 50:
            self.center_map()
        else:
            self.update()

    def set_markers(self, markers: list[MapMarker], zones: list[SpawnZone]) -> None:
        self.markers = markers
        self.events = markers
        self.zones = zones
        self.hovered_index = -1
        self.selected_index = -1
        self.update()

    # -- geometry ----------------------------------------------------------
    def _basis(self) -> tuple[float, float]:
        rad = math.radians(self.angle)
        return math.cos(rad), math.sin(rad)

    def map_to_screen(self, x_tiles: float, y_tiles: float) -> QPointF:
        cos_a, sin_a = self._basis()
        lx, ly = x_tiles * self.scale, y_tiles * self.scale
        return QPointF(
            self.offset.x() + lx * cos_a - ly * sin_a,
            self.offset.y() + lx * sin_a + ly * cos_a,
        )

    def screen_to_map(self, pos: QPointF) -> tuple[float, float]:
        cos_a, sin_a = self._basis()
        dx, dy = pos.x() - self.offset.x(), pos.y() - self.offset.y()
        lx = dx * cos_a + dy * sin_a
        ly = -dx * sin_a + dy * cos_a
        return lx / self.scale, ly / self.scale

    def center_map(self, *, fit: bool = True) -> None:
        if not self.width_tiles or not self.height_tiles:
            self.offset = QPointF(12, 12)
            self.update()
            return
        vw, vh = self.width(), self.height()
        if fit and vw > 50 and vh > 50:
            cos_a, sin_a = self._basis()
            cos_a, sin_a = abs(cos_a), abs(sin_a)
            rot_w = self.width_tiles * cos_a + self.height_tiles * sin_a
            rot_h = self.width_tiles * sin_a + self.height_tiles * cos_a
            margin = 28.0
            fit_scale = min((vw - 2 * margin) / rot_w, (vh - 2 * margin) / rot_h)
            if fit_scale > 0:
                self.scale = max(0.25, min(32.0, fit_scale))
        cos_a, sin_a = self._basis()
        w_px, h_px = self.width_tiles * self.scale, self.height_tiles * self.scale
        corners = [
            (cx * cos_a - cy * sin_a, cx * sin_a + cy * cos_a)
            for cx, cy in ((0, 0), (w_px, 0), (0, h_px), (w_px, h_px))
        ]
        min_x = min(c[0] for c in corners)
        min_y = min(c[1] for c in corners)
        box_w = max(c[0] for c in corners) - min_x
        box_h = max(c[1] for c in corners) - min_y
        self.offset = QPointF(
            (vw - box_w) / 2 - min_x,
            (vh - box_h) / 2 - min_y,
        )
        self.update()

    def recenter(self) -> None:
        self.center_map(fit=False)

    def set_angle(self, degrees: float) -> None:
        self.angle = float(degrees)
        self._auto_fit = False
        self.center_map(fit=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._auto_fit and (self.tiles or self.collision):
            self.center_map()

    # -- interaction ---------------------------------------------------------
    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y() / 120.0
        if not steps or not self.width_tiles:
            return
        factor = 1.15 if steps > 0 else 1 / 1.15
        anchor = event.position()
        mx, my = self.screen_to_map(QPointF(anchor))
        self.scale = max(0.25, min(40.0, self.scale * factor))
        # Keep the tile under the cursor under the cursor.
        cos_a, sin_a = self._basis()
        lx, ly = mx * self.scale, my * self.scale
        self.offset = QPointF(
            anchor.x() - (lx * cos_a - ly * sin_a),
            anchor.y() - (lx * sin_a + ly * cos_a),
        )
        self._auto_fit = False
        self.update()
        self.view_changed.emit()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = QPointF(event.position())
            self._offset_start = QPointF(self.offset)
            self._moved = False

    def mouseMoveEvent(self, event) -> None:
        pos = QPointF(event.position())
        if self._drag_start is not None:
            delta = pos - self._drag_start
            if abs(delta.x()) + abs(delta.y()) > 4:
                self._moved = True
            if self._moved:
                self.offset = self._offset_start + delta
                self._auto_fit = False
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.update()
            return
        index = self._marker_at(pos)
        if index != self.hovered_index:
            self.hovered_index = index
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if index >= 0
                else Qt.CursorShape.ArrowCursor
            )
            self.marker_hovered.emit(index)
            self.update()
        if index >= 0:
            marker = self.markers[index]
            QToolTip.showText(event.globalPosition().toPoint(), marker.title)
        else:
            QToolTip.hideText()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        was_drag = self._moved
        self._drag_start = None
        self._moved = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if was_drag:
            self.view_changed.emit()
        if not was_drag:
            self.selected_index = self._marker_at(QPointF(event.position()))
            self.marker_selected.emit(self.selected_index)
            self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        QToolTip.hideText()
        if self.hovered_index != -1:
            self.hovered_index = -1
            self.marker_hovered.emit(-1)
            self.update()

    def _marker_radius(self) -> float:
        return max(5.0, min(9.0, self.scale * 0.45))

    def _marker_at(self, pos: QPointF) -> int:
        best, best_dist = -1, -1.0
        limit = self._marker_radius() + 6.0
        for index, marker in enumerate(self.markers):
            centre = self.map_to_screen(marker.x, marker.y)
            dist = math.hypot(pos.x() - centre.x(), pos.y() - centre.y())
            if dist <= limit and (best < 0 or dist < best_dist):
                best, best_dist = index, dist
        return best

    # -- painting ------------------------------------------------------------
    def _cell_color(self, x: int, y: int, bg: int, coll: int | None) -> QColor:
        shade = (x + y) % 2
        if self.show_collision and self.collision and coll is not None:
            if coll == 0:
                return _FLOOR[shade]
            if coll == 3:
                return _VOID[shade]
            return _WALL[shade]
        if bg:
            return _BACKGROUND[shade]
        if self.collision and coll == 0:
            return _FLOOR[shade]
        return _VOID[shade]

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0b0f16"))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.width_tiles or not self.height_tiles:
            painter.setPen(QColor("#8fa0b8"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Оберіть карту")
            painter.end()
            return

        cell = self.scale
        painter.save()
        painter.translate(self.offset)
        painter.rotate(self.angle)
        # Tiles.
        grid_pen = QPen(QColor(0, 0, 0, 70), 1) if cell >= 6 else Qt.PenStyle.NoPen
        painter.setPen(grid_pen)
        for y in range(self.height_tiles):
            bg_row = self.tiles[y] if y < len(self.tiles) else []
            coll_row = self.collision[y] if y < len(self.collision) else []
            for x in range(self.width_tiles):
                bg = bg_row[x] if x < len(bg_row) else 0
                coll = coll_row[x] if x < len(coll_row) else None
                painter.setBrush(self._cell_color(x, y, bg, coll))
                painter.drawRect(x * cell, y * cell, cell, cell)
        # Spawn-zone rectangles (in map space, so they rotate with the map).
        if self.show_zones:
            painter.setPen(QPen(QColor("#ef4444"), 1.5))
            painter.setBrush(QColor(239, 68, 68, 38))
            for zone in self.zones:
                painter.drawRect(zone.x * cell, zone.y * cell, zone.w * cell, zone.h * cell)
        painter.restore()

        # Markers (screen space: circles/diamonds stay upright).
        radius = self._marker_radius()
        for marker in self.markers:
            centre = self.map_to_screen(marker.x, marker.y)
            painter.setPen(QPen(QColor(255, 255, 255, 200), 1))
            painter.setBrush(marker.color)
            if marker.kind == "intermap":
                diamond = QPolygonF(
                    [
                        QPointF(centre.x(), centre.y() - radius - 2),
                        QPointF(centre.x() + radius + 2, centre.y()),
                        QPointF(centre.x(), centre.y() + radius + 2),
                        QPointF(centre.x() - radius - 2, centre.y()),
                    ]
                )
                painter.drawPolygon(diamond)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#ffffff"))
                painter.drawEllipse(centre, 2.5, 2.5)
            else:
                painter.drawEllipse(centre, radius, radius)
        for index, ring_color in (
            (self.hovered_index, QColor("#ffffff")),
            (self.selected_index, QColor("#f5a623")),
        ):
            if 0 <= index < len(self.markers):
                marker = self.markers[index]
                centre = self.map_to_screen(marker.x, marker.y)
                painter.setPen(QPen(ring_color, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                reach = radius + 4
                painter.drawEllipse(centre, reach, reach)

        # North marker at the (0, 0) corner.
        origin = self.map_to_screen(0.0, 0.0)
        cos_a, sin_a = self._basis()
        north = QPointF(sin_a, -cos_a)
        tip = origin + north * 15
        base = origin + north * 5
        perp = QPointF(-north.y(), north.x()) * 4.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#f5a623"))
        painter.drawPolygon(QPolygonF([tip, base + perp, base - perp]))
        painter.setPen(QColor("#f5a623"))
        north_font = QFont(painter.font())
        north_font.setBold(True)
        painter.setFont(north_font)
        painter.drawText(QPointF(tip.x() + 4, tip.y() + 4), "N (0,0)")
        painter.end()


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


def _layer_grid(parsed: ParsedFile, layer_type: str) -> list[list[int]]:
    for section in parsed.sections_named("layer"):
        if section.get("type") != layer_type:
            continue
        rows: list[list[int]] = []
        for entry in section.entries:
            if entry.key != "data":
                continue
            for row_text in entry.extra:
                row: list[int] = []
                for part in row_text.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    try:
                        row.append(int(float(part)))
                    except ValueError:
                        row.append(0)
                if row:
                    rows.append(row)
        return rows
    return []


def _marker_field_loc(fields: dict[str, list[str]]) -> tuple[int, ...]:
    return _ints(fields.get("location", [""])[0] if fields.get("location") else None)


def build_map_markers(
    info: MapInfo,
    conn: sqlite3.Connection | None = None,
    *,
    lang: str = "uk",
    show_enemies: bool = True,
    show_loot: bool = True,
    show_transitions: bool = True,
    show_npcs: bool = True,
    show_events: bool = True,
) -> tuple[list[MapMarker], list[SpawnZone]]:
    """Build canvas markers/zones for a parsed map (shared by Maps/Locations)."""
    markers: list[MapMarker] = []
    zones: list[SpawnZone] = []

    for event in info.events:
        if len(event.location) < 2:
            continue
        x, y = event.location[0], event.location[1]
        w = event.location[2] if len(event.location) > 2 else 1
        h = event.location[3] if len(event.location) > 3 else 1
        cx, cy = x + max(w, 1) / 2, y + max(h, 1) / 2
        fields = event.fields
        field_text = {key: ", ".join(values) for key, values in fields.items()}

        def joined(key: str, _text: dict[str, str] = field_text) -> str:
            return _text.get(key, "")

        if event.intermap_rel or fields.get("intramap"):
            if not show_transitions:
                continue
            if event.intermap_rel:
                pos = ", ".join(str(v) for v in event.intermap_pos)
                target = f"{event.intermap_rel} ({pos})" if pos else event.intermap_rel
                kind_title = "Перехід на іншу карту"
            else:
                kind_title = "Телепорт (intramap)"
                target = joined("intramap")
            lines = [
                event.tooltip or kind_title,
                f"Тип: {kind_title}",
                f"Координати: {x}, {y}",
                f"Ціль: {target}",
            ]
            markers.append(MapMarker(
                cx, cy, "intermap", KIND_COLORS["intermap"],
                event.tooltip or kind_title, "\n".join(lines), w, h,
            ))
        elif event.loot_rel:
            if not show_loot:
                continue
            lines = [
                event.tooltip or "Скриня / лут",
                "Тип: скриня / лут ([event] loot)",
                f"Координати: {x}, {y}",
                f"Лут: {event.loot_rel}",
            ]
            if joined("loot_count"):
                lines.append(f"Кількість: {joined('loot_count')}")
            markers.append(MapMarker(
                cx, cy, "loot", KIND_COLORS["loot"],
                event.tooltip or "Скриня / лут", "\n".join(lines), w, h,
            ))
        elif fields.get("npc"):
            if not show_npcs:
                continue
            lines = [
                event.tooltip or "NPC",
                "Тип: NPC ([event] npc)",
                f"Координати: {x}, {y}",
                f"Файл NPC: {joined('npc')}",
            ]
            markers.append(MapMarker(
                cx, cy, "npc", KIND_COLORS["npc"],
                event.tooltip or "NPC", "\n".join(lines), w, h,
            ))
        else:
            if not show_events:
                continue
            lines = [
                event.tooltip or "Подія",
                "Тип: подія ([event])",
                f"Координати: {x}, {y}",
            ]
            for key, caption in (
                ("activate", "Активація"),
                ("script", "Скрипт"),
                ("set_status", "Встановлює статус"),
                ("requires_status", "Потребує статус"),
                ("msg", "Повідомлення"),
            ):
                if joined(key):
                    lines.append(f"{caption}: {joined(key)}")
            markers.append(MapMarker(
                cx, cy, "event", KIND_COLORS["event"],
                event.tooltip or "Подія", "\n".join(lines), w, h,
            ))

    if show_enemies:
        for fields in info.enemy_fields:
            loc = _marker_field_loc(fields)
            if len(loc) < 2:
                continue
            x, y = loc[0], loc[1]
            w = loc[2] if len(loc) > 2 else 1
            h = loc[3] if len(loc) > 3 else 1
            category = (fields.get("category") or ["enemy"])[0]
            level = (fields.get("level") or [""])[0]
            number = (fields.get("number") or [""])[0]
            is_zone = w > 1 or h > 1 or (fields.get("type") or [""])[0] == "enemygroup"
            lines = [
                f"Монстр: {category}",
                f"Категорія: {category}",
                f"Координати: {x}, {y}",
            ]
            if level:
                lines.append(f"Рівень: {level}")
            if number:
                lines.append(f"Кількість: {number}")
            if is_zone:
                lines.append(f"Зона спавну: {w} × {h} тайлів ({x}, {y})")
            detail = "\n".join(lines)
            markers.append(MapMarker(
                x + max(w, 1) / 2, y + max(h, 1) / 2, "enemy",
                KIND_COLORS["enemy"], f"Монстр: {category}", detail, w, h,
            ))
            if is_zone:
                zones.append(SpawnZone(x, y, w, h, f"Монстр: {category}", detail))

    if show_npcs:
        for fields in info.npc_fields:
            loc = _marker_field_loc(fields)
            if len(loc) < 2:
                continue
            x, y = loc[0], loc[1]
            w = loc[2] if len(loc) > 2 else 1
            h = loc[3] if len(loc) > 3 else 1
            filename = (fields.get("filename") or ["npc"])[0]
            name = Path(filename).stem
            vendor = ""
            if conn is not None:
                row = conn.execute(
                    "SELECT name, vendor FROM npcs WHERE rel_path = ?", (filename,)
                ).fetchone()
                if row is not None:
                    name = queries.localized(conn, row["name"], lang) or name
                    vendor = " (торговець)" if row["vendor"] else ""
            lines = [
                f"NPC: {name}{vendor}",
                f"Координати: {x}, {y}",
                f"Файл: {filename}",
            ]
            markers.append(MapMarker(
                x + max(w, 1) / 2, y + max(h, 1) / 2, "npc",
                KIND_COLORS["npc"], f"NPC: {name}", "\n".join(lines), w, h,
            ))

    return markers, zones


class MapsTab(QWidget):
    def __init__(
        self,
        conn: sqlite3.Connection,
        stack: ModStack | None,
        lang: str = "uk",
        settings_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("mapsTab")
        self.conn = conn
        self.stack = stack
        self.lang = lang
        self.settings_path = Path(settings_path) if settings_path else None
        self._current_info: MapInfo | None = None
        self._current_rel: str | None = None
        self._current_en: str = ""
        # Persisted-control state (settings.json); filled by _restore_state().
        self._restoring = False
        self._sort_column: int | None = None
        self._sort_order: int | None = None  # 0 = ascending, 1 = descending
        self._map_views: dict[str, dict[str, float]] = {}
        self._build_ui()
        self.setStyleSheet(_STYLESHEET)
        self.refresh_list()

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.refresh_list()

    # -- selection ---------------------------------------------------------
    def select_map(self, rel_path: str) -> None:
        for row in range(self.map_table.rowCount()):
            cell = self.map_table.item(row, 0)
            if cell is not None and cell.data(Qt.ItemDataRole.UserRole) == rel_path:
                if self.map_table.isRowHidden(row):
                    self.search_edit.clear()
                self.map_table.selectRow(row)
                self.map_table.scrollToItem(cell)
                self._load_selected()
                break

    def _selected_rel(self) -> str | None:
        row = self.map_table.currentRow()
        if row < 0:
            return None
        cell = self.map_table.item(row, 0)
        return cell.data(Qt.ItemDataRole.UserRole) if cell else None

    # -- UI construction -----------------------------------------------------
    def _section(self, title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("mapSection")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)
        if title:
            heading = QLabel(title)
            heading.setObjectName("sectionTitle")
            layout.addWidget(heading)
        return frame, layout

    def _filter_row(
        self, color: str, text: str, checked: bool, *, hollow: bool = False
    ) -> tuple[QCheckBox, QWidget]:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)
        dot = QLabel()
        dot.setFixedSize(12, 12)
        if hollow:
            dot.setStyleSheet(
                "background: transparent; border: 2px solid #ef4444; border-radius: 6px;"
            )
        else:
            dot.setStyleSheet(
                f"background: {color}; border-radius: 6px;"
                " border: 1px solid rgba(0,0,0,0.45);"
            )
        check = QCheckBox(text)
        check.setChecked(checked)
        row_layout.addWidget(dot)
        row_layout.addWidget(check, 1)
        return check, row

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)

        # ---- left panel ---------------------------------------------------
        # Scrollable info sections (filters / statistics / details); the
        # maps section sits above it, separated by a vertical splitter.
        info_panel = QWidget()
        info_layout = QVBoxLayout(info_panel)
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(10)

        maps_frame, maps_layout = self._section("Мапи")
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Пошук: назва EN / UA або файл…")
        self.search_edit.textChanged.connect(self._apply_search)
        self.search_edit.textChanged.connect(self._save_state)
        maps_layout.addWidget(self.search_edit)

        self.map_table = QTableWidget(0, 3)
        self.map_table.setObjectName("mapTable")
        self.map_table.setHorizontalHeaderLabels(
            ["Англійська назва", "Українська назва", "Файл"]
        )
        self.map_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.map_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.map_table.setAlternatingRowColors(True)
        self.map_table.verticalHeader().setVisible(False)
        self.map_table.verticalHeader().setDefaultSectionSize(26)
        self.map_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.map_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.map_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Interactive
        )
        self.map_table.setColumnWidth(2, 145)
        self.map_table.setMinimumHeight(180)
        self.map_table.itemSelectionChanged.connect(self._load_selected)
        header = self.map_table.horizontalHeader()
        header.sectionResized.connect(self._on_column_resized)
        header.sortIndicatorChanged.connect(self._on_sort_changed)
        maps_layout.addWidget(self.map_table, 1)

        self.count_label = QLabel("")
        self.count_label.setObjectName("mapHint")
        maps_layout.addWidget(self.count_label)

        view_row = QHBoxLayout()
        view_row.setSpacing(6)
        self.angle_button = QPushButton("Кут: 45° (як у грі)")
        self.angle_button.setObjectName("mapActionButton")
        self.angle_button.setFixedHeight(26)
        self.angle_button.clicked.connect(self._toggle_angle)
        self.center_button = QPushButton("Центрувати")
        self.center_button.setObjectName("mapActionButton")
        self.center_button.setFixedHeight(26)
        self.center_button.clicked.connect(self._center_current)
        self.save_button = QPushButton("Зберегти PNG")
        self.save_button.setObjectName("mapActionButton")
        self.save_button.setFixedHeight(26)
        self.save_button.setToolTip("Зберегти карту як PNG")
        self.save_button.clicked.connect(self._save_png)
        view_row.addWidget(self.angle_button, 5)
        view_row.addWidget(self.center_button, 3)
        view_row.addWidget(self.save_button, 4)
        maps_layout.addLayout(view_row)

        filters_frame, filters_layout = self._section("ФІЛЬТРИ ОБ'ЄКТІВ")
        self.show_collision_check, collision_row = self._filter_row(
            "#8a99ae", "Стіни / рельєф (collision)", True
        )
        self.show_collision_check.toggled.connect(self._on_collision_toggled)
        self.show_enemies_check, enemies_row = self._filter_row(
            "#ef4444", "Монстри ([enemy] / [enemygroup])", True
        )
        self.show_enemies_check.toggled.connect(self._on_marker_filter_toggled)
        self.show_zones_check, zones_row = self._filter_row(
            "#ef4444", "Зони спавну монстрів (прямокутники)", False, hollow=True
        )
        self.show_zones_check.toggled.connect(self._on_zones_toggled)
        self.show_loot_check, loot_row = self._filter_row(
            "#f59e0b", "Скрині, бочки, лут ([event] loot)", True
        )
        self.show_loot_check.toggled.connect(self._on_marker_filter_toggled)
        self.show_transitions_check, transitions_row = self._filter_row(
            "#38bdf8", "Переходи / телепорти (intermap)", True
        )
        self.show_transitions_check.toggled.connect(self._on_marker_filter_toggled)
        self.show_npcs_check, npcs_row = self._filter_row(
            "#4ade80", "NPC / торговці ([npc])", True
        )
        self.show_npcs_check.toggled.connect(self._on_marker_filter_toggled)
        self.show_events_check, events_row = self._filter_row(
            "#c084fc", "Інші тригери та події ([event])", True
        )
        self.show_events_check.toggled.connect(self._on_marker_filter_toggled)
        for filter_row_widget in (
            collision_row,
            enemies_row,
            zones_row,
            loot_row,
            transitions_row,
            npcs_row,
            events_row,
        ):
            filters_layout.addWidget(filter_row_widget)
        info_layout.addWidget(filters_frame)

        stats_frame, stats_layout = self._section("СТАТИСТИКА ЛОКАЦІЇ")
        self.stat_values: dict[str, QLabel] = {}
        grid = QGridLayout()
        grid.setSpacing(8)
        for index, (key, caption) in enumerate(
            (
                ("size", "Розмір:"),
                ("enemies", "Монстри:"),
                ("loot", "Скрині/лут:"),
                ("transitions", "Переходи:"),
            )
        ):
            card = QFrame()
            card.setObjectName("statCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            card_layout.setSpacing(2)
            caption_label = QLabel(caption)
            caption_label.setObjectName("statLabel")
            value_label = QLabel("—")
            value_label.setObjectName("statValue")
            card_layout.addWidget(caption_label)
            card_layout.addWidget(value_label)
            grid.addWidget(card, index // 2, index % 2)
            self.stat_values[key] = value_label
        stats_layout.addLayout(grid)
        info_layout.addWidget(stats_frame)

        details_frame, details_layout = self._section("ДЕТАЛІ ВИБРАНОГО ОБ'ЄКТА")
        self.details_label = QLabel(_DETAILS_HINT)
        self.details_label.setObjectName("mapDetails")
        self.details_label.setWordWrap(True)
        self.details_label.setTextFormat(Qt.TextFormat.PlainText)
        self.details_label.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        details_layout.addWidget(self.details_label)
        self.details_label.setMinimumHeight(58)
        info_layout.addWidget(details_frame)

        self.side_panel = QWidget()
        sidebar_layout = QVBoxLayout(self.side_panel)
        sidebar_layout.setContentsMargins(10, 10, 10, 10)
        sidebar_layout.setSpacing(10)
        self.info_scroll = QScrollArea()
        self.info_scroll.setWidgetResizable(True)
        self.info_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.info_scroll.setWidget(info_panel)
        # Vertical splitter between the maps list and the info scroll area.
        self.sections_splitter = QSplitter(Qt.Orientation.Vertical)
        self.sections_splitter.addWidget(maps_frame)
        self.sections_splitter.addWidget(self.info_scroll)
        self.sections_splitter.setSizes([380, 380])
        sidebar_layout.addWidget(self.sections_splitter, 1)
        self.splitter.addWidget(self.side_panel)

        # ---- right side -----------------------------------------------------
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("mapHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 6, 12, 6)
        self.collapse_button = QPushButton("◀ Згорнути панель")
        self.collapse_button.clicked.connect(self._toggle_panel)
        header_layout.addWidget(self.collapse_button)
        self.title_label = QLabel("Карта: —")
        self.title_label.setObjectName("mapTitle")
        header_layout.addWidget(self.title_label)
        header_layout.addStretch(1)
        hint = QLabel("Кол\u0456щатко миші — зум | Перетягування — рух | Кл\u0456к — \u0456нфо")
        hint.setObjectName("mapHint")
        header_layout.addWidget(hint)
        right_layout.addWidget(header)

        self.canvas = MapCanvas()
        self.canvas.marker_hovered.connect(self._on_marker_hovered)
        self.canvas.marker_selected.connect(self._on_marker_selected)
        self.canvas.view_changed.connect(self._save_state)
        right_layout.addWidget(self.canvas, 1)
        self.splitter.addWidget(right)
        self.splitter.setSizes([470, 900])
        root.addWidget(self.splitter, 1)

        self._restore_state()
        self.splitter.splitterMoved.connect(self._save_state)
        self.sections_splitter.splitterMoved.connect(self._save_state)

    # -- persisted control state (settings.json) --------------------------------
    # Covers the map list (search, selection, sort, file-column width), the
    # object filters, the side panel, splitters and the canvas view
    # (angle globally; scale/offset per map in _map_views).
    def _filter_checks(self) -> dict[str, QCheckBox]:
        return {
            "collision": self.show_collision_check,
            "enemies": self.show_enemies_check,
            "zones": self.show_zones_check,
            "loot": self.show_loot_check,
            "transitions": self.show_transitions_check,
            "npcs": self.show_npcs_check,
            "events": self.show_events_check,
        }

    def _restore_state(self) -> None:
        if self.settings_path is None:
            return
        settings = AppSettings.load(self.settings_path)
        self._restoring = True
        try:
            for splitter, sizes in (
                (self.splitter, settings.maps_splitter_sizes),
                (self.sections_splitter, settings.maps_sections_splitter_sizes),
            ):
                if sizes and len(sizes) == 2 and all(v > 0 for v in sizes):
                    splitter.setSizes([int(v) for v in sizes])
            if settings.maps_file_column_width:
                self.map_table.setColumnWidth(2, settings.maps_file_column_width)
            self._sort_column = settings.maps_sort_column
            self._sort_order = settings.maps_sort_order
            if settings.maps_search_text:
                # Table is still empty; refresh_list() re-applies the search.
                self.search_edit.setText(settings.maps_search_text)
            if settings.maps_filters:
                for key, checked in settings.maps_filters.items():
                    check = self._filter_checks().get(key)
                    if check is not None:
                        check.setChecked(checked)
            if settings.maps_angle is not None:
                self.canvas.angle = float(settings.maps_angle)
                self._update_angle_ui()
            if settings.maps_panel_visible is not None:
                self.side_panel.setVisible(settings.maps_panel_visible)
                self.collapse_button.setText(
                    "◀ Згорнути панель"
                    if settings.maps_panel_visible
                    else "▶ Показати панель"
                )
            self._map_views = {
                rel: dict(view) for rel, view in settings.maps_views.items()
            }
            if settings.maps_selected_rel:
                # refresh_list() picks the row matching _current_rel.
                self._current_rel = settings.maps_selected_rel
        finally:
            self._restoring = False

    def _capture_current_view(self) -> None:
        """Remember the canvas view of the shown map (once user zoomed/panned)."""
        rel = self._current_rel
        if not rel or not self.canvas.width_tiles or self.canvas._auto_fit:
            return
        self._map_views[rel] = {
            "scale": float(self.canvas.scale),
            "offset_x": float(self.canvas.offset.x()),
            "offset_y": float(self.canvas.offset.y()),
            "angle": float(self.canvas.angle),
        }

    def _save_state(self, *_args: object) -> None:
        if self.settings_path is None or self._restoring:
            return
        self._capture_current_view()
        try:
            settings = AppSettings.load(self.settings_path)
            outer = self.splitter.sizes()
            if len(outer) == 2 and all(v > 0 for v in outer):
                settings.maps_splitter_sizes = [int(v) for v in outer]
            inner = self.sections_splitter.sizes()
            if len(inner) == 2 and all(v > 0 for v in inner):
                settings.maps_sections_splitter_sizes = [int(v) for v in inner]
            settings.maps_search_text = self.search_edit.text() or None
            settings.maps_selected_rel = self._current_rel or self._selected_rel()
            settings.maps_sort_column = self._sort_column
            settings.maps_sort_order = self._sort_order
            settings.maps_file_column_width = self.map_table.columnWidth(2) or None
            settings.maps_filters = {
                key: check.isChecked() for key, check in self._filter_checks().items()
            }
            settings.maps_angle = float(self.canvas.angle)
            settings.maps_panel_visible = not self.side_panel.isHidden()
            settings.maps_views = {
                rel: dict(view) for rel, view in self._map_views.items()
            }
            settings.save(self.settings_path)
        except OSError:
            pass  # persisted UI state is a nicety; never break the UI over it

    def _on_column_resized(self, logical_index: int, *_args: object) -> None:
        if logical_index == 2:
            self._save_state()

    def _on_sort_changed(self, logical_index: int, order) -> None:
        self._sort_column = int(logical_index)
        self._sort_order = 0 if order == Qt.SortOrder.AscendingOrder else 1
        self._save_state()

    def closeEvent(self, event) -> None:
        self._save_state()
        super().closeEvent(event)

    # -- panel / view actions --------------------------------------------------
    def _toggle_panel(self) -> None:
        visible = self.side_panel.isHidden()
        self.side_panel.setVisible(visible)
        self.collapse_button.setText("◀ Згорнути панель" if visible else "▶ Показати панель")
        QTimer.singleShot(0, self.canvas.recenter)
        self._save_state()

    def _toggle_angle(self) -> None:
        self.canvas.set_angle(0.0 if self.canvas.angle else 45.0)
        self._update_angle_ui()
        self._update_title()
        self._save_state()

    def _center_current(self) -> None:
        self.canvas.center_map(fit=True)
        self.canvas.update()
        # Explicit centering returns the map to auto-fit: forget its saved view.
        self.canvas._auto_fit = True
        if self._current_rel:
            self._map_views.pop(self._current_rel, None)
        self._save_state()

    def _save_png(self) -> None:
        stem = Path(self._current_rel).stem if self._current_rel else "map"
        path, _ = QFileDialog.getSaveFileName(
            self, "Зберегти карту як PNG", f"{stem}.png", "PNG (*.png)"
        )
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        self.canvas.update()
        if not self.canvas.grab().save(path, "PNG"):
            QMessageBox.warning(self, "Помилка", f"Не вдалося зберегти файл: {path}")

    def _on_collision_toggled(self, checked: bool) -> None:
        self.canvas.show_collision = checked
        self.canvas.update()
        self._save_state()

    def _on_zones_toggled(self, checked: bool) -> None:
        self.canvas.show_zones = checked
        self.canvas.update()
        self._save_state()

    def _on_marker_filter_toggled(self, _checked: bool = False) -> None:
        self._refresh_markers()
        self._save_state()

    def _update_angle_ui(self) -> None:
        if self.canvas.angle:
            self.angle_button.setText("Кут: 45° (як у грі)")
        else:
            self.angle_button.setText("Кут: 0° (згори)")

    def _update_title(self) -> None:
        if self.canvas.angle:
            suffix = "(Поворот +45° за годинниковою)"
        else:
            suffix = "(Без повороту)"
        name = self._current_en or "—"
        self.title_label.setText(f"Карта: {name} {suffix}")

    # -- map list ---------------------------------------------------------------
    def refresh_list(self) -> None:
        current = self._current_rel or self._selected_rel()
        rows = queries.list_maps(self.conn)
        self.map_table.setSortingEnabled(False)
        self.map_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            rel = row["rel_path"]
            en_title = row["title"] or Path(rel).stem
            ua_title = queries.localized(self.conn, row["title"], "uk") if row["title"] else ""
            if not ua_title or ua_title == en_title:
                ua_title = "—"
            cells = [
                QTableWidgetItem(en_title),
                QTableWidgetItem(ua_title),
                QTableWidgetItem(Path(rel).name),
            ]
            for cell in cells:
                cell.setForeground(QColor("#dbe4f0"))
                cell.setData(Qt.ItemDataRole.UserRole, rel)
            cells[0].setToolTip(en_title)
            cells[1].setToolTip(ua_title)
            cells[2].setToolTip(rel)
            for col, cell in enumerate(cells):
                self.map_table.setItem(index, col, cell)
        self.map_table.setSortingEnabled(True)
        self._apply_search()
        if self._sort_column is not None and self._sort_order is not None:
            self.map_table.sortByColumn(
                self._sort_column, Qt.SortOrder(self._sort_order)
            )
        # Restore the previously selected map (or select the first visible row).
        target = -1
        for index in range(self.map_table.rowCount()):
            cell = self.map_table.item(index, 0)
            if cell is not None and cell.data(Qt.ItemDataRole.UserRole) == current:
                target = index
                break
        if target < 0:
            for index in range(self.map_table.rowCount()):
                if not self.map_table.isRowHidden(index):
                    target = index
                    break
        if target >= 0:
            self.map_table.selectRow(target)
            self._load_selected()

    def _apply_search(self) -> None:
        term = self.search_edit.text().strip().lower()
        visible = 0
        for row in range(self.map_table.rowCount()):
            if not term:
                hidden = False
            else:
                haystacks = []
                for col in range(3):
                    cell = self.map_table.item(row, col)
                    if cell is not None:
                        haystacks.append(cell.text().lower())
                        rel = cell.data(Qt.ItemDataRole.UserRole)
                        if isinstance(rel, str):
                            haystacks.append(rel.lower())
                hidden = not any(term in text for text in haystacks)
            self.map_table.setRowHidden(row, hidden)
            if not hidden:
                visible += 1
        total = self.map_table.rowCount()
        self.count_label.setText(f"Карт: {visible} із {total}" if term else f"Карт: {total}")

    # -- loading / markers ---------------------------------------------------------
    def _set_stats(self, size: str, enemies: int, loot: int, transitions: int) -> None:
        self.stat_values["size"].setText(size)
        self.stat_values["enemies"].setText(str(enemies))
        self.stat_values["loot"].setText(str(loot))
        self.stat_values["transitions"].setText(str(transitions))

    def _load_selected(self) -> None:
        self._capture_current_view()  # view of the map being left, if any
        rel = self._selected_rel()
        self._current_rel = rel
        self._current_info = None
        if rel is None:
            self._current_en = ""
            self.canvas.set_map([], [], None, None)
            self.canvas.set_markers([], [])
            self._set_stats("—", 0, 0, 0)
            self.details_label.setText(_DETAILS_HINT)
            self._update_title()
            self.canvas.update()
            return
        # English title for the header (same as the table's first column).
        title_row = self.conn.execute(
            "SELECT title FROM maps WHERE rel_path = ?", (rel,)
        ).fetchone()
        self._current_en = (title_row["title"] if title_row else None) or Path(rel).stem
        self._update_title()
        if self.stack is None:
            self.canvas.set_map([], [], None, None)
            self.canvas.set_markers([], [])
            self.details_label.setText(
                "Стек модів недоступний — схема карти не рендериться."
            )
            return
        resolved = self.stack.resolve(rel)
        if resolved is None:
            self.canvas.set_map([], [], None, None)
            self.canvas.set_markers([], [])
            self.details_label.setText(f"Файл карти не знайдено у стеку модів: {rel}")
            return
        try:
            parsed = parse_file(resolved.path, resolver=self.stack)
            info = parse_map(parsed, rel)
        except Exception as exc:  # noqa: BLE001 - keep the UI alive on a bad map file
            self.canvas.set_map([], [], None, None)
            self.canvas.set_markers([], [])
            self.details_label.setText(f"Не вдалося прочитати карту:\n{exc}")
            return
        self._current_info = info
        self.canvas.set_map(
            _layer_grid(parsed, "background"),
            _layer_grid(parsed, "collision"),
            info.width,
            info.height,
        )
        # Restore this map's saved zoom/pan/angle instead of the auto-fit.
        view = self._map_views.get(rel)
        if view is not None:
            self.canvas.angle = float(view["angle"])
            self.canvas.scale = max(0.25, min(40.0, float(view["scale"])))
            self.canvas.offset = QPointF(view["offset_x"], view["offset_y"])
            self.canvas._auto_fit = False
            self._update_angle_ui()
            self._update_title()
            self.canvas.update()
        size = f"{info.width} × {info.height}" if info.width and info.height else "—"
        self._set_stats(
            size,
            len(info.enemy_fields),
            sum(1 for e in info.events if e.loot_rel),
            sum(
                1
                for e in info.events
                if e.intermap_rel or e.fields.get("intramap")
            ),
        )
        self._refresh_markers()
        self.details_label.setText(_DETAILS_HINT)
        self._save_state()

    def _refresh_markers(self) -> None:
        info = self._current_info
        if info is None:
            return
        markers, zones = self._build_markers(info)
        self.canvas.set_markers(markers, zones)

    @staticmethod
    def _field_loc(fields: dict[str, list[str]]) -> tuple[int, ...]:
        return _ints(fields.get("location", [""])[0] if fields.get("location") else None)

    def _build_markers(self, info: MapInfo) -> tuple[list[MapMarker], list[SpawnZone]]:
        return build_map_markers(
            info,
            self.conn,
            show_enemies=self.show_enemies_check.isChecked(),
            show_loot=self.show_loot_check.isChecked(),
            show_transitions=self.show_transitions_check.isChecked(),
            show_npcs=self.show_npcs_check.isChecked(),
            show_events=self.show_events_check.isChecked(),
        )

    # -- marker details ------------------------------------------------------------
    def _on_marker_hovered(self, index: int) -> None:
        if 0 <= index < len(self.canvas.markers):
            self.details_label.setText(self.canvas.markers[index].detail)
        elif 0 <= self.canvas.selected_index < len(self.canvas.markers):
            self.details_label.setText(self.canvas.markers[self.canvas.selected_index].detail)
        else:
            self.details_label.setText(_DETAILS_HINT)

    def _on_marker_selected(self, index: int) -> None:
        self._on_marker_hovered(index)
