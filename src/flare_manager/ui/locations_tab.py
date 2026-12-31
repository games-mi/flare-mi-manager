"""Locations tab: schematic graph of maps + detail pane + location map.

Nodes are maps, arrows are ``intermap`` events. Layout is BFS-layered from
Hyperspace by default; user-dragged positions persist as offsets from that
auto layout in the portable ``locations_layout.json`` (migrated once from
the former ``map_layout`` DB table on first run).
Heroes currently on a map come from live save reading. The right-hand pane
splits (vertical splitter) into the textual detail on top and the selected
location's schematic map below, rendered like the Maps tab canvas.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict, deque
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QFileDialog,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from flare_manager.core.catalog import parse_map
from flare_manager.core.flare_format import parse_file
from flare_manager.core.mod_stack import ModStack
from flare_manager.core.save_reader import find_heroes
from flare_manager.storage import queries
from flare_manager.storage.settings import (
    LOCATIONS_LAYOUT_VERSION,
    AppSettings,
    load_locations_layout,
    save_locations_layout,
)
from flare_manager.ui.maps_tab import MapCanvas, _layer_grid, build_map_markers

# Node width fits the longest lines below; NODE_H is only the minimum
# height — MapNode grows downward to fit bosses/NPCs/heroes actually shown.
NODE_W, NODE_H = 284, 58
ROOT_MAP = "maps/hyperspace.txt"

_MAX_SECTION_LINES = 3  # per section (bosses / NPCs / heroes), then "+N ще"
_ROLE_ICONS = {"торговець": "⚖", "квест": "❗"}


def _level_range_text(levels: list[int]) -> str:
    """Spawn levels as ``5`` or ``3–7`` (``—`` when spawns carry no level)."""
    if not levels:
        return "—"
    if len(levels) == 1:
        return str(levels[0])
    return f"{levels[0]}–{levels[-1]}"


def _elide(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


class MapNode(QGraphicsRectItem):
    """Graph node for one map; height grows to fit every line it shows.

    Lines, top to bottom: English title, Ukrainian title (when a translation
    exists and differs), a meta line (``◎`` hyperspace-portal icon and/or
    ``⚔`` monster level), boss lines (``☠``), NPC lines (role icon, name and
    role in text), then hero lines (``★``). Sections longer than
    ``_MAX_SECTION_LINES`` collapse into a ``+N ще`` line; the full text is
    kept in the item tooltip.
    """

    def __init__(
        self,
        rel_path: str,
        title: str,
        hero_text: str,
        on_move,
        *,
        title_uk: str | None = None,
        monster_level_text: str | None = None,
        has_portal: bool = False,
        bosses=(),
        npcs=(),
        heroes=(),
    ) -> None:
        self.rel_path = rel_path
        self.on_move = on_move
        self._press_pos = None
        self.title_en = title
        self.title_uk = title_uk or ""
        self.monster_level_text = monster_level_text
        self.has_portal = bool(has_portal)
        self.bosses: list[str] = [str(b) for b in bosses]
        self.npcs: list[tuple[str, tuple[str, ...]]] = [
            (str(item), ()) if isinstance(item, str) else (str(item[0]), tuple(item[1]))
            for item in npcs
        ]
        self.heroes: list[str] = [str(h) for h in heroes] or (
            [hero_text] if hero_text else []
        )

        # (text, color, pixel size, bold, italic)
        lines: list[tuple[str, str, int, bool, bool]] = [
            (self.title_en, "#eaf4ff", 13, True, False)
        ]
        if self.title_uk and self.title_uk != self.title_en:
            lines.append((self.title_uk, "#9fc3e0", 12, False, True))
        meta_parts: list[str] = []
        if self.has_portal:
            meta_parts.append("◎ Гіперпортал")
        if self.monster_level_text is not None:
            meta_parts.append(f"⚔ Монстри: рів. {self.monster_level_text}")
        if meta_parts:
            lines.append((" · ".join(meta_parts), "#aebacd", 10, False, False))
        lines.extend(
            (f"☠ {boss}", "#f87171", 11, False, False)
            for boss in self._capped(self.bosses)
        )
        for name, roles in self.npcs[:_MAX_SECTION_LINES]:
            icons = "".join(_ROLE_ICONS.get(role, "") for role in roles) or "☺"
            role_text = ", ".join(roles) or "NPC"
            lines.append((f"{icons} {name} — {role_text}", "#7ee2a0", 11, False, False))
        if len(self.npcs) > _MAX_SECTION_LINES:
            lines.append(
                (f"☺ +{len(self.npcs) - _MAX_SECTION_LINES} ще", "#7ee2a0", 11, False, False)
            )
        lines.extend(
            (f"★ {hero}", "#b7e4a8", 11, False, False)
            for hero in self._capped(self.heroes)
        )

        height = max(float(NODE_H), 8.0 + sum(size + 4 for _, _, size, _, _ in lines) + 4)
        super().__init__(0, 0, NODE_W, height)
        y = 8.0
        self.text_items: list[QGraphicsSimpleTextItem] = []
        for text, color, size, bold, italic in lines:
            limit = {13: 32, 12: 36, 11: 40, 10: 44}.get(size, 44)
            item = QGraphicsSimpleTextItem(_elide(text, limit), self)
            item.setBrush(QColor(color))
            item.setPos(8, y)
            font = item.font()
            font.setPixelSize(size)
            font.setBold(bold)
            font.setItalic(italic)
            item.setFont(font)
            self.text_items.append(item)
            y += size + 4
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setBrush(QColor("#2e4a62"))
        self.setPen(QPen(QColor("#9fc3e0"), 1.5))
        self.label = self.text_items[0]
        self.sublabel = self.text_items[1] if self.title_uk and self.title_uk != self.title_en else None
        self.setToolTip(
            "\n".join(
                [self.title_en]
                + ([self.title_uk] if self.title_uk and self.title_uk != self.title_en else [])
                + (["Портал у гіперпростір"] if self.has_portal else [])
                + ([f"Монстри: рів. {self.monster_level_text}"] if self.monster_level_text is not None else [])
                + [f"Бос: {b}" for b in self.bosses]
                + [f"NPC: {name} ({', '.join(roles) or 'NPC'})" for name, roles in self.npcs]
                + [f"Герой: {h}" for h in self.heroes]
            )
        )

    @staticmethod
    def _capped(items: list[str]) -> list[str]:
        shown = list(items[:_MAX_SECTION_LINES])
        if len(items) > _MAX_SECTION_LINES:
            shown.append(f"+{len(items) - _MAX_SECTION_LINES} ще")
        return shown

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        self._press_pos = self.pos()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        pos = self.pos()
        press_pos = getattr(self, "_press_pos", None)
        self._press_pos = None
        # A plain click must not freeze the auto-layout position as a saved
        # offset; only an actual drag counts as user placement.
        if press_pos is not None and abs(pos.x() - press_pos.x()) + abs(pos.y() - press_pos.y()) <= 2:
            return
        self.on_move(self.rel_path, pos.x(), pos.y())


class LocationsTab(QWidget):
    def __init__(
        self,
        conn: sqlite3.Connection,
        saves_dir: Path | None,
        lang: str = "uk",
        stack: ModStack | None = None,
        layout_path: Path | None = None,
        settings_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.conn = conn
        self.saves_dir = saves_dir
        self.lang = lang
        self.stack = stack
        # Portable layout file (offsets from the auto layout). None means
        # in-memory only — used by direct constructions without a data dir.
        self.layout_path = Path(layout_path) if layout_path is not None else None
        self._node_offsets: dict[str, tuple[float, float]] = (
            load_locations_layout(self.layout_path) if self.layout_path else {}
        )
        self._layout_migrated = False
        self._auto_positions: dict[str, tuple[float, float]] = {}
        self._current_map_rel: str | None = None
        # Persisted UI state (settings.json): splitters, selected location,
        # per-location canvas views. None path means in-memory only.
        self.settings_path = Path(settings_path) if settings_path is not None else None
        self._restoring = False
        self._map_views: dict[str, dict[str, float]] = {}
        self._pending_selected_rel: str | None = None
        self.heroes_by_map: dict[str, list[str]] = {}
        self._build_ui()
        self.refresh_heroes()
        self.rebuild_graph()

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.rebuild_graph()

    # -- persisted UI state (settings.json) --------------------------------
    def _restore_state(self) -> None:
        if self.settings_path is None:
            return
        settings = AppSettings.load(self.settings_path)
        self._restoring = True
        try:
            for splitter, sizes in (
                (self.main_splitter, settings.locations_splitter_sizes),
                (self.detail_splitter, settings.locations_detail_splitter_sizes),
            ):
                if sizes and len(sizes) == 2 and all(v > 0 for v in sizes):
                    splitter.setSizes([int(v) for v in sizes])
            self._pending_selected_rel = settings.locations_selected_rel
            self._map_views = {
                rel: dict(view) for rel, view in settings.locations_views.items()
            }
        finally:
            self._restoring = False

    def _capture_current_view(self) -> None:
        """Remember the canvas view of the shown map (once user zoomed/panned)."""
        rel = self._current_map_rel
        if not rel or not self.map_canvas.width_tiles or self.map_canvas._auto_fit:
            return
        self._map_views[rel] = {
            "scale": float(self.map_canvas.scale),
            "offset_x": float(self.map_canvas.offset.x()),
            "offset_y": float(self.map_canvas.offset.y()),
            "angle": float(self.map_canvas.angle),
        }

    def _save_state(self, *_args: object) -> None:
        if self.settings_path is None or self._restoring:
            return
        self._capture_current_view()
        try:
            settings = AppSettings.load(self.settings_path)
            for attr, splitter in (
                ("locations_splitter_sizes", self.main_splitter),
                ("locations_detail_splitter_sizes", self.detail_splitter),
            ):
                sizes = splitter.sizes()
                if len(sizes) == 2 and all(v > 0 for v in sizes):
                    setattr(settings, attr, [int(v) for v in sizes])
            settings.locations_selected_rel = (
                self._current_map_rel or self._pending_selected_rel
            )
            settings.locations_views = {
                rel: dict(view) for rel, view in self._map_views.items()
            }
            settings.save(self.settings_path)
        except OSError:
            pass  # persisted UI state is a nicety; never break the UI over it

    def closeEvent(self, event) -> None:
        self._save_state()
        super().closeEvent(event)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        refresh_button = QPushButton("Оновити героїв із сейвів")
        refresh_button.clicked.connect(self.refresh_heroes)
        toolbar.addWidget(refresh_button)
        export_button = QPushButton("Експорт розкладки…")
        export_button.setToolTip("Зберегти розташування прямокутників у JSON-файл")
        export_button.clicked.connect(self.export_layout)
        toolbar.addWidget(export_button)
        import_button = QPushButton("Імпорт розкладки…")
        import_button.setToolTip("Завантажити розташування прямокутників із JSON-файлу")
        import_button.clicked.connect(self.import_layout)
        toolbar.addWidget(import_button)
        reset_button = QPushButton("Скинути розкладку")
        reset_button.setToolTip("Повернути всі прямокутники до автоматичної розкладки")
        reset_button.clicked.connect(self.reset_layout)
        toolbar.addWidget(reset_button)
        toolbar.addStretch(1)
        root.addLayout(toolbar)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter = self.main_splitter
        self.scene = QGraphicsScene()
        self.view = QGraphicsView(self.scene)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        splitter.addWidget(self.view)

        # Right-hand pane: textual detail on top, the selected location's
        # schematic map below (same rendering as the Maps tab), with a
        # vertical splitter between them.
        self.detail_splitter = QSplitter(Qt.Orientation.Vertical)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail_splitter.addWidget(self.detail)

        map_pane = QWidget()
        map_layout = QVBoxLayout(map_pane)
        map_layout.setContentsMargins(0, 0, 0, 0)
        map_layout.setSpacing(4)
        self.map_title_label = QLabel("Мапа локації")
        map_layout.addWidget(self.map_title_label)
        self.map_canvas = MapCanvas()
        # The Maps tab minimum (480x360) is too big for this side pane.
        self.map_canvas.setMinimumSize(320, 240)
        self.canvas = self.map_canvas  # alias mirroring MapsTab.canvas
        map_layout.addWidget(self.map_canvas, 1)
        self.detail_splitter.addWidget(map_pane)
        self.detail_splitter.setSizes([400, 360])

        splitter.addWidget(self.detail_splitter)
        splitter.setSizes([820, 400])
        root.addWidget(splitter, 1)

        self.main_splitter.splitterMoved.connect(self._save_state)
        self.detail_splitter.splitterMoved.connect(self._save_state)
        self.map_canvas.view_changed.connect(self._save_state)
        self._restore_state()

    # -- heroes (live save reading) -------------------------------------
    def refresh_heroes(self) -> None:
        self.heroes_by_map = defaultdict(list)
        if self.saves_dir is not None:
            campaign_dir = Path(self.saves_dir) / "empyrean"
            if campaign_dir.is_dir():
                for hero in find_heroes(campaign_dir):
                    if hero.spawn_map:
                        self.heroes_by_map[hero.spawn_map].append(hero.name)
        self.rebuild_graph()

    # -- graph -----------------------------------------------------------
    def _layout_positions(
        self, maps, edges, heights: dict[str, float] | None = None
    ) -> dict[str, tuple[float, float]]:
        adjacency: dict[str, set[str]] = defaultdict(set)
        for edge in edges:
            adjacency[edge["map_rel"]].add(edge["intermap_rel"])
            adjacency[edge["intermap_rel"]].add(edge["map_rel"])

        depth: dict[str, int] = {}
        root = ROOT_MAP if any(m["rel_path"] == ROOT_MAP for m in maps) else None
        if root:
            depth[root] = 0
            queue = deque([root])
            while queue:
                current = queue.popleft()
                for neighbour in adjacency.get(current, ()):  # BFS layers
                    if neighbour not in depth:
                        depth[neighbour] = depth[current] + 1
                        queue.append(neighbour)
        max_depth = max(depth.values(), default=-1) + 1
        by_depth: dict[int, list[str]] = defaultdict(list)
        for game_map in maps:
            rel = game_map["rel_path"]
            by_depth[depth.get(rel, max_depth)].append(rel)

        heights = heights or {}
        positions: dict[str, tuple[float, float]] = {}
        for layer_depth, rels in sorted(by_depth.items()):
            y_cursor = 0.0
            for rel in sorted(rels):
                positions[rel] = (layer_depth * (NODE_W + 90), y_cursor)
                y_cursor += heights.get(rel, NODE_H) + 36
        # Pure auto layout; saved offsets are applied by rebuild_graph so
        # they stay relative to this anchor when node sizes change.
        return positions

    def rebuild_graph(self) -> None:
        self.scene.clear()
        maps = queries.list_maps(self.conn)
        edges = queries.map_edges(self.conn)
        summaries = queries.map_node_summaries(self.conn, self.lang)

        # Nodes first: their (variable) heights drive the column stacking.
        self.nodes: dict[str, MapNode] = {}
        for game_map in maps:
            rel = game_map["rel_path"]
            title_en = game_map["title"] or Path(rel).stem
            title_uk = queries.localized(self.conn, game_map["title"], "uk")
            if not title_uk or title_uk == title_en:
                title_uk = ""
            summary = summaries.get(rel, {})
            levels = summary.get("levels") or []
            level_text = _level_range_text(levels) if summary.get("has_spawns") else None
            bosses = [
                f"{name} (рів. {level})" if level is not None else name
                for name, level in summary.get("bosses", [])
            ]
            hero_names = self.heroes_by_map.get(rel, [])
            node = MapNode(
                rel,
                title_en,
                ", ".join(hero_names),
                self._on_node_moved,
                title_uk=title_uk or None,
                monster_level_text=level_text,
                has_portal=bool(summary.get("has_hyperspace_portal")),
                bosses=bosses,
                npcs=summary.get("npcs", []),
                heroes=hero_names,
            )
            self.nodes[rel] = node

        heights = {rel: node.rect().height() for rel, node in self.nodes.items()}
        self._auto_positions = self._layout_positions(maps, edges, heights)
        self._migrate_legacy_layout()
        positions = {
            rel: (
                auto_x + self._node_offsets.get(rel, (0.0, 0.0))[0],
                auto_y + self._node_offsets.get(rel, (0.0, 0.0))[1],
            )
            for rel, (auto_x, auto_y) in self._auto_positions.items()
        }
        for rel, node in self.nodes.items():
            x, y = positions.get(rel, (0, 0))
            node.setPos(x, y)
            node.setZValue(1)
            self.scene.addItem(node)

        for edge in edges:
            start = positions.get(edge["map_rel"])
            end = positions.get(edge["intermap_rel"])
            if start is None or end is None:
                continue
            to_hyperspace = edge["map_rel"] == ROOT_MAP or edge["intermap_rel"] == ROOT_MAP
            pen = QPen(QColor("#ef4444" if to_hyperspace else "#5b7a99"))
            pen.setWidth(1.4)
            if to_hyperspace:
                pen.setStyle(Qt.PenStyle.DashLine)
            line = self.scene.addLine(
                start[0] + NODE_W / 2,
                start[1] + heights.get(edge["map_rel"], NODE_H) / 2,
                end[0] + NODE_W / 2,
                end[1] + heights.get(edge["intermap_rel"], NODE_H) / 2,
                pen,
            )
            line.setZValue(0)
        if not getattr(self, "_selection_connected", False):
            self.scene.selectionChanged.connect(self._on_selection_changed)
            self._selection_connected = True
        if ROOT_MAP in self.nodes:
            self.view.centerOn(self.nodes[ROOT_MAP])
        if self._pending_selected_rel in self.nodes:
            self._select(self._pending_selected_rel)
        else:
            self._select(ROOT_MAP if ROOT_MAP in self.nodes else (maps[0]["rel_path"] if maps else ""))

    # -- layout persistence (portable JSON file) ---------------------------
    # Offsets are stored relative to the auto (BFS) positions, so a layout
    # hand-tuned on one machine keeps its arrangement when node sizes or
    # the map set change on another.
    def _save_offsets(self) -> None:
        if self.layout_path is None:
            return
        try:
            save_locations_layout(self.layout_path, self._node_offsets)
        except OSError:
            pass  # layout persistence is a nicety; never break the UI over it

    def _migrate_legacy_layout(self) -> None:
        """One-time conversion of absolute ``map_layout`` rows to offsets."""
        if self._layout_migrated:
            return
        self._layout_migrated = True
        if self.layout_path is None or self.layout_path.is_file():
            return
        saved = queries.map_layouts(self.conn)
        if not saved:
            return
        self._node_offsets = {
            rel: (x - self._auto_positions[rel][0], y - self._auto_positions[rel][1])
            for rel, (x, y) in saved.items()
            if rel in self._auto_positions
        }
        self._save_offsets()
        # Clear the legacy table so deleting the JSON later means "reset",
        # not a resurrection of pre-migration positions.
        self.conn.execute("DELETE FROM map_layout")
        self.conn.commit()

    def _on_node_moved(self, rel_path: str, x: float, y: float) -> None:
        auto = self._auto_positions.get(rel_path)
        if auto is None:
            return
        dx, dy = x - auto[0], y - auto[1]
        if abs(dx) < 0.05 and abs(dy) < 0.05:
            self._node_offsets.pop(rel_path, None)
        else:
            self._node_offsets[rel_path] = (dx, dy)
        self._save_offsets()

    def export_layout(self) -> None:
        default = str(self.layout_path or Path("locations_layout.json"))
        path, _ = QFileDialog.getSaveFileName(
            self, "Експорт розкладки локацій", default, "JSON (*.json)"
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            save_locations_layout(Path(path), self._node_offsets)
        except OSError:
            QMessageBox.warning(self, "Помилка", f"Не вдалося зберегти файл: {path}")

    def import_layout(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Імпорт розкладки локацій", "", "JSON (*.json)"
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            QMessageBox.warning(self, "Помилка", f"Не вдалося прочитати файл: {path}")
            return
        if not isinstance(data, dict) or data.get("version") != LOCATIONS_LAYOUT_VERSION:
            QMessageBox.warning(self, "Помилка", "Файл не є розкладкою локацій flare-mi-manager.")
            return
        self._node_offsets = load_locations_layout(Path(path))
        self._save_offsets()
        self.rebuild_graph()

    def reset_layout(self) -> None:
        reply = QMessageBox.question(
            self,
            "Скинути розкладку",
            "Повернути всі прямокутники до автоматичної розкладки?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._node_offsets = {}
        self._save_offsets()
        self.rebuild_graph()

    def _on_selection_changed(self) -> None:
        try:
            selected = self.scene.selectedItems()
        except RuntimeError:  # scene already destroyed during shutdown
            return
        for item in selected:
            if isinstance(item, MapNode):
                self._select(item.rel_path)
                return

    def select_map(self, rel_path: str) -> None:
        self._select(rel_path)
        node = self.nodes.get(rel_path)
        if node is not None:
            self.scene.clearSelection()
            node.setSelected(True)

    def _load_location_map(self, rel_path: str, title: str = "") -> None:
        """Render the selected location's map below the detail pane.

        Uses the same ``MapCanvas``/markers as the Maps tab; the canvas keeps
        its wheel-zoom / drag-pan / marker-tooltip behaviour, and hovering a
        marker shows its title as a tooltip.
        """
        self._capture_current_view()  # view of the map being left, if any
        self._current_map_rel = rel_path or None
        self.map_canvas.set_map([], [], None, None)
        self.map_canvas.set_markers([], [])
        caption = f"Мапа локації: {title or rel_path}" if rel_path else "Мапа локації"
        if not rel_path:
            self.map_title_label.setText(caption)
            return
        if self.stack is None:
            self.map_title_label.setText(f"{caption} (стек модів недоступний)")
            return
        resolved = self.stack.resolve(rel_path)
        if resolved is None:
            self.map_title_label.setText(f"{caption} (файл не знайдено)")
            return
        try:
            parsed = parse_file(resolved.path, resolver=self.stack)
            info = parse_map(parsed, rel_path)
        except Exception:  # noqa: BLE001 - keep the UI alive on a bad map file
            self.map_title_label.setText(f"{caption} (помилка читання)")
            return
        self.map_canvas.set_map(
            _layer_grid(parsed, "background"),
            _layer_grid(parsed, "collision"),
            info.width,
            info.height,
        )
        markers, zones = build_map_markers(info, self.conn, lang=self.lang)
        self.map_canvas.set_markers(markers, zones)
        # Restore this location's saved zoom/pan/angle instead of the auto-fit.
        view = self._map_views.get(rel_path)
        if view is not None:
            self.map_canvas.angle = float(view["angle"])
            self.map_canvas.scale = max(0.25, min(40.0, float(view["scale"])))
            self.map_canvas.offset = QPointF(view["offset_x"], view["offset_y"])
            self.map_canvas._auto_fit = False
            self.map_canvas.update()
        self.map_title_label.setText(caption)

    def _select(self, rel_path: str) -> None:
        if not rel_path:
            self.detail.clear()
            self._pending_selected_rel = None
            self._load_location_map("")
            self._save_state()
            return
        row = self.conn.execute("SELECT * FROM maps WHERE rel_path = ?", (rel_path,)).fetchone()
        if row is None:
            return
        self._pending_selected_rel = rel_path
        title = queries.localized(self.conn, row["title"], self.lang) or rel_path
        lines = [
            f"{title}",
            f"{rel_path}   Розмір: {row['width']}×{row['height']}",
        ]
        heroes_here = self.heroes_by_map.get(rel_path, [])
        lines.append(f"Герої зараз: {', '.join(heroes_here) if heroes_here else '—'}")

        detail = queries.map_detail(self.conn, rel_path)

        if detail["outgoing"]:
            lines.append("\nПереходи (червоним пунктиром на схемі — зв'язок із гіперпростором):")
            for edge in detail["outgoing"]:
                requires = json.loads(edge["requires_status_json"] or "[]")
                suffix = f"  [потрібен статус: {', '.join(requires)}]" if requires else ""
                lines.append(f"  → {edge['tooltip'] or edge['intermap_rel']} ({edge['intermap_rel']}){suffix}")

        if detail["npcs"]:
            lines.append("\nNPC / торговці:")
            for npc in detail["npcs"]:
                tag = " (торговець)" if npc["vendor"] else ""
                lines.append(f"  {npc['name']}{tag} — {npc['filename']}")

        if detail["spawns"]:
            lines.append("\nВороги (спавн за категоріями):")
            for spawn in detail["spawns"]:
                lines.append(
                    f"  {spawn['category']} ×{spawn['n']} (рівень {spawn['level']})"
                )
        if detail["enemies"]:
            lines.append("\nБоси цієї локації (за категоріями спавну):")
            seen: set[str] = set()
            for enemy in detail["enemies"]:
                if enemy["rel_path"] in seen:
                    continue
                seen.add(enemy["rel_path"])
                lines.append(
                    f"  {queries.localized(self.conn, enemy['name'], self.lang)}"
                    f" (рів. {enemy['level']}) — {enemy['rel_path']}"
                )

        chests = [e for e in detail["events"] if e["loot_rel"]]
        if chests:
            lines.append("\nСкрині / точки луту:")
            for event in chests:
                lines.append(f"  {event['tooltip'] or 'loot'} — {event['loot_rel']}")

        self.detail.setPlainText("\n".join(lines))
        self._load_location_map(rel_path, title)
        self._save_state()
