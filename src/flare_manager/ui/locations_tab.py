"""Locations tab: schematic graph of maps + detail pane + location map.

Nodes are maps, arrows are ``intermap`` events. Layout is BFS-layered from
Hyperspace by default; user-dragged positions persist in ``map_layout``.
Heroes currently on a map come from live save reading. The right-hand pane
splits (vertical splitter) into the textual detail on top and the selected
location's schematic map below, rendered like the Maps tab canvas.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict, deque
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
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
from flare_manager.ui.maps_tab import MapCanvas, _layer_grid, build_map_markers

NODE_W, NODE_H = 196, 58
ROOT_MAP = "maps/hyperspace.txt"


def _elide(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


class MapNode(QGraphicsRectItem):
    def __init__(self, rel_path: str, title: str, hero_text: str, on_move) -> None:
        super().__init__(0, 0, NODE_W, NODE_H)
        self.rel_path = rel_path
        self.on_move = on_move
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setBrush(QColor("#2e4a62"))
        self.setPen(QPen(QColor("#9fc3e0"), 1.5))
        self.label = QGraphicsSimpleTextItem(_elide(title, 30), self)
        self.label.setBrush(QColor("#eaf4ff"))
        self.label.setPos(8, 5)
        font = self.label.font()
        font.setPixelSize(11)
        font.setBold(True)
        self.label.setFont(font)
        self.sublabel = QGraphicsSimpleTextItem(_elide(rel_path.removeprefix("maps/"), 34), self)
        self.sublabel.setBrush(QColor("#9db8cc"))
        self.sublabel.setPos(8, 22)
        sub_font = self.sublabel.font()
        sub_font.setPixelSize(9)
        self.sublabel.setFont(sub_font)
        if hero_text:
            heroes_label = QGraphicsSimpleTextItem(_elide(f"★ {hero_text}", 34), self)
            heroes_label.setBrush(QColor("#b7e4a8"))
            heroes_label.setPos(8, 39)
            hero_font = heroes_label.font()
            hero_font.setPixelSize(9)
            heroes_label.setFont(hero_font)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.on_move(self.rel_path, pos.x(), pos.y())


class LocationsTab(QWidget):
    def __init__(
        self,
        conn: sqlite3.Connection,
        saves_dir: Path | None,
        lang: str = "uk",
        stack: ModStack | None = None,
    ) -> None:
        super().__init__()
        self.conn = conn
        self.saves_dir = saves_dir
        self.lang = lang
        self.stack = stack
        self._current_map_rel: str | None = None
        self.heroes_by_map: dict[str, list[str]] = {}
        self._build_ui()
        self.refresh_heroes()
        self.rebuild_graph()

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.rebuild_graph()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        refresh_button = QPushButton("Оновити героїв із сейвів")
        refresh_button.clicked.connect(self.refresh_heroes)
        toolbar.addWidget(refresh_button)
        toolbar.addStretch(1)
        root.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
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
    def _layout_positions(self, maps, edges) -> dict[str, tuple[float, float]]:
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

        positions: dict[str, tuple[float, float]] = {}
        for layer_depth, rels in sorted(by_depth.items()):
            for index, rel in enumerate(sorted(rels)):
                positions[rel] = (layer_depth * (NODE_W + 90), index * (NODE_H + 36))
        saved = queries.map_layouts(self.conn)
        positions.update({rel: saved[rel] for rel in saved if rel in positions})
        return positions

    def rebuild_graph(self) -> None:
        self.scene.clear()
        maps = queries.list_maps(self.conn)
        edges = queries.map_edges(self.conn)
        positions = self._layout_positions(maps, edges)

        for edge in edges:
            start = positions.get(edge["map_rel"])
            end = positions.get(edge["intermap_rel"])
            if start is None or end is None:
                continue
            requires = json.loads(edge["requires_status_json"] or "[]")
            is_waypoint = any("waypoint" in status for status in requires)
            pen = QPen(QColor("#7fb069" if is_waypoint else "#5b7a99"))
            pen.setWidth(1.4)
            if is_waypoint:
                pen.setStyle(Qt.PenStyle.DashLine)
            line = self.scene.addLine(
                start[0] + NODE_W / 2, start[1] + NODE_H / 2,
                end[0] + NODE_W / 2, end[1] + NODE_H / 2,
                pen,
            )
            line.setZValue(0)

        self.nodes: dict[str, MapNode] = {}
        for game_map in maps:
            rel = game_map["rel_path"]
            title = queries.localized(self.conn, game_map["title"], self.lang) or rel
            hero_names = self.heroes_by_map.get(rel, [])
            node = MapNode(rel, title, ", ".join(hero_names), self._save_layout)
            x, y = positions.get(rel, (0, 0))
            node.setPos(x, y)
            node.setZValue(1)
            self.scene.addItem(node)
            self.nodes[rel] = node
        if not getattr(self, "_selection_connected", False):
            self.scene.selectionChanged.connect(self._on_selection_changed)
            self._selection_connected = True
        if ROOT_MAP in self.nodes:
            self.view.centerOn(self.nodes[ROOT_MAP])
        self._select(ROOT_MAP if ROOT_MAP in self.nodes else (maps[0]["rel_path"] if maps else ""))

    def _save_layout(self, rel_path: str, x: float, y: float) -> None:
        self.conn.execute(
            "INSERT INTO map_layout(map_rel, x, y) VALUES (?, ?, ?)"
            " ON CONFLICT(map_rel) DO UPDATE SET x = excluded.x, y = excluded.y",
            (rel_path, x, y),
        )
        self.conn.commit()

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
        self.map_title_label.setText(caption)

    def _select(self, rel_path: str) -> None:
        if not rel_path:
            self.detail.clear()
            self._load_location_map("")
            return
        row = self.conn.execute("SELECT * FROM maps WHERE rel_path = ?", (rel_path,)).fetchone()
        if row is None:
            return
        title = queries.localized(self.conn, row["title"], self.lang) or rel_path
        lines = [
            f"{title}",
            f"{rel_path}   Розмір: {row['width']}×{row['height']}",
        ]
        heroes_here = self.heroes_by_map.get(rel_path, [])
        lines.append(f"Герої зараз: {', '.join(heroes_here) if heroes_here else '—'}")

        detail = queries.map_detail(self.conn, rel_path)

        if detail["outgoing"]:
            lines.append("\nПереходи (зеленим пунктиром на схемі — вейпоїнти гіперпростору):")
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
