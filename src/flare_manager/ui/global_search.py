"""Global search dialog (Ctrl+K): items, maps, enemies, NPCs, quests."""

from __future__ import annotations

import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from flare_manager.storage import queries

_KIND_LABELS = {
    "item": "Предмет",
    "map": "Карта",
    "enemy": "Ворог",
    "npc": "NPC",
    "quest": "Квест",
}


class GlobalSearchDialog(QDialog):
    def __init__(self, conn: sqlite3.Connection, lang: str = "uk", parent=None) -> None:
        super().__init__(parent)
        self.conn = conn
        self.lang = lang
        self.result: tuple[str, str, str, str] | None = None
        self.setWindowTitle("Глобальний пошук")
        self.resize(640, 420)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Шукати в предметах, картах, ворогах, NPC і квестах:"))
        self.search_edit = QLineEdit()
        self.search_edit.textChanged.connect(self._run_search)
        layout.addWidget(self.search_edit)

        self.results_list = QListWidget()
        self.results_list.itemDoubleClicked.connect(self._accept_selected)
        layout.addWidget(self.results_list, 1)

        buttons = QHBoxLayout()
        open_button = QPushButton("Відкрити")
        open_button.clicked.connect(self._accept_selected)
        cancel_button = QPushButton("Скасувати")
        cancel_button.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(open_button)
        buttons.addWidget(cancel_button)
        layout.addLayout(buttons)
        self.search_edit.setFocus()

    def _run_search(self) -> None:
        self.results_list.clear()
        for kind, key, display, detail in queries.search_global(
            self.conn, self.search_edit.text(), self.lang
        ):
            label = _KIND_LABELS.get(kind, kind)
            text = f"[{label}] {display}" + (f" — {detail}" if detail else "")
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, (kind, key, display, detail))
            self.results_list.addItem(item)
        if self.results_list.count():
            self.results_list.setCurrentRow(0)

    def _accept_selected(self, *_args) -> None:
        item = self.results_list.currentItem()
        if item is None:
            return
        self.result = item.data(Qt.ItemDataRole.UserRole)
        self.accept()
