"""Quests tab: quest list, steps, and per-hero progress from save statuses."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from flare_manager.core.models import HeroSave
from flare_manager.core.save_reader import find_heroes
from flare_manager.storage import queries

CAMPAIGN = "empyrean"


class QuestsTab(QWidget):
    def __init__(self, conn: sqlite3.Connection, saves_dir: Path | None, lang: str = "uk") -> None:
        super().__init__()
        self.conn = conn
        self.saves_dir = Path(saves_dir) if saves_dir else None
        self.lang = lang
        self.heroes: list[HeroSave] = []
        self._build_ui()
        self.refresh_all()

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.refresh_all()

    def select_quest(self, rel_path: str) -> None:
        for index in range(self.quest_list.count()):
            if self.quest_list.item(index).data(Qt.ItemDataRole.UserRole) == rel_path:
                self.quest_list.setCurrentRow(index)
                break

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.hero_combo = QComboBox()
        self.hero_combo.addItem("Герой: усі (без прогресу)", None)
        self.hero_combo.currentIndexChanged.connect(self._show_selected)
        toolbar.addWidget(self.hero_combo)
        refresh_button = QPushButton("Оновити героїв із сейвів")
        refresh_button.clicked.connect(self.refresh_all)
        toolbar.addWidget(refresh_button)
        toolbar.addStretch(1)
        root.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.quest_list = QListWidget()
        self.quest_list.currentItemChanged.connect(self._show_selected)
        splitter.addWidget(self.quest_list)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        splitter.addWidget(self.detail)
        splitter.setSizes([340, 760])
        root.addWidget(splitter, 1)

    def refresh_all(self) -> None:
        campaign_dir = self.saves_dir / CAMPAIGN if self.saves_dir else None
        self.heroes = find_heroes(campaign_dir) if campaign_dir else []

        current = self.hero_combo.currentData()
        self.hero_combo.clear()
        self.hero_combo.addItem("Герой: усі (без прогресу)", None)
        for hero in self.heroes:
            self.hero_combo.addItem(f"Герой: {hero.name} (слот {hero.slot})", hero.slot)
        for i in range(self.hero_combo.count()):
            if self.hero_combo.itemData(i) == current:
                self.hero_combo.setCurrentIndex(i)
                break

        selected_rel = self._selected_rel()
        self.quest_list.clear()
        for quest in queries.list_quests(self.conn):
            name = queries.localized(self.conn, quest["name"], self.lang) or quest["rel_path"]
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, quest["rel_path"])
            self.quest_list.addItem(item)
            if quest["rel_path"] == selected_rel:
                self.quest_list.setCurrentItem(item)
        if self.quest_list.count() and self.quest_list.currentItem() is None:
            self.quest_list.setCurrentRow(0)
        self._show_selected()

    def _selected_rel(self) -> str | None:
        item = self.quest_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selected_hero(self) -> HeroSave | None:
        slot = self.hero_combo.currentData()
        return next((h for h in self.heroes if h.slot == slot), None)

    @staticmethod
    def _step_state(step: sqlite3.Row, hero: HeroSave | None) -> str:
        if hero is None:
            return "pending"
        requires = json.loads(step["requires_status_json"] or "[]")
        requires_not = json.loads(step["requires_not_status_json"] or "[]")
        if all(s in hero.campaign_statuses for s in requires) and not any(
            s in hero.campaign_statuses for s in requires_not
        ):
            return "current"
        return "pending"

    def _show_selected(self, *_args) -> None:
        rel = self._selected_rel()
        if rel is None:
            self.detail.clear()
            return
        quest = self.conn.execute("SELECT * FROM quests WHERE rel_path = ?", (rel,)).fetchone()
        if quest is None:
            return
        hero = self._selected_hero()
        name = queries.localized(self.conn, quest["name"], self.lang) or quest["rel_path"]
        lines = [f"{name}", f"Файл: {rel}"]
        if quest["complete_status"]:
            lines.append(f"Статус завершення: {quest['complete_status']}")
        if hero is not None:
            done = quest["complete_status"] in hero.campaign_statuses if quest["complete_status"] else False
            lines.append(
                f"Прогрес героя {hero.name}: {'завершено' if done else 'не завершено'}"
            )
        lines.append("")
        steps = queries.quest_steps(self.conn, rel)
        for step in steps:
            state = self._step_state(step, hero)
            marker = "▸" if state == "current" else "•"
            text = queries.localized(self.conn, step["text"], self.lang)
            lines.append(f"{marker} Крок {step['step_index'] + 1}: {text}")
            requires = json.loads(step["requires_status_json"] or "[]")
            requires_not = json.loads(step["requires_not_status_json"] or "[]")
            if requires:
                lines.append(f"    вимагає статусів: {', '.join(requires)}")
            if requires_not:
                lines.append(f"    поки НЕ виконано: {', '.join(requires_not)}")
        if not steps:
            lines.append("(кроків у файлі квесту не знайдено)")
        self.detail.setPlainText("\n".join(lines))
