"""Notes tab: hierarchical user notes stored in the catalog DB."""

from __future__ import annotations

import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flare_manager.storage import notes as notes_repo


class NotesTab(QWidget):
    def __init__(self, conn: sqlite3.Connection) -> None:
        super().__init__()
        self.conn = conn
        self._current_id: int | None = None
        self._build_ui()
        self.refresh_tree()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        buttons = QHBoxLayout()
        self.add_button = QPushButton("Додати нотатку")
        self.add_button.clicked.connect(self._add_note)
        self.add_child_button = QPushButton("Додати піднотатку")
        self.add_child_button.clicked.connect(self._add_child_note)
        self.delete_button = QPushButton("Видалити")
        self.delete_button.clicked.connect(self._delete_note)
        for button in (self.add_button, self.add_child_button, self.delete_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        root.addLayout(buttons)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel("Нотатки")
        self.tree.currentItemChanged.connect(self._on_selection_changed)
        splitter.addWidget(self.tree)

        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        editor_layout.addWidget(QLabel("Заголовок:"))
        self.title_edit = QLineEdit()
        self.title_edit.textChanged.connect(self._save_current)
        editor_layout.addWidget(self.title_edit)
        editor_layout.addWidget(QLabel("Текст:"))
        self.body_edit = QPlainTextEdit()
        self.body_edit.textChanged.connect(self._save_current)
        editor_layout.addWidget(self.body_edit, 1)
        self.link_label = QLabel("")
        editor_layout.addWidget(self.link_label)
        splitter.addWidget(editor)
        splitter.setSizes([320, 760])
        root.addWidget(splitter, 1)

    def refresh_tree(self, select_id: int | None = None) -> None:
        self.tree.clear()
        all_notes = notes_repo.list_notes(self.conn)
        by_parent: dict[int | None, list[notes_repo.Note]] = {}
        for note in all_notes:
            by_parent.setdefault(note.parent_id, []).append(note)

        def build(parent_id: int | None, parent_item: QTreeWidgetItem | None) -> None:
            for note in by_parent.get(parent_id, []):
                item = QTreeWidgetItem([note.title])
                item.setData(0, Qt.ItemDataRole.UserRole, note.id)
                (parent_item or self.tree).addChild(item) if parent_item else self.tree.addTopLevelItem(item)
                build(note.id, item)
                if select_id is not None and note.id == select_id:
                    self.tree.setCurrentItem(item)
                    parents = []
                    cursor = item.parent()
                    while cursor is not None:
                        parents.append(cursor)
                        cursor = cursor.parent()
                    for ancestor in reversed(parents):
                        ancestor.setExpanded(True)

        build(None, None)
        if self.tree.topLevelItemCount() and select_id is None:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def _selected_id(self) -> int | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        value = item.data(0, Qt.ItemDataRole.UserRole)
        return int(value) if isinstance(value, int) else None

    def _on_selection_changed(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        if current is None:
            self._current_id = None
            self.title_edit.clear()
            self.body_edit.clear()
            self.link_label.setText("")
            return
        note_id = current.data(0, Qt.ItemDataRole.UserRole)
        self._current_id = int(note_id) if isinstance(note_id, int) else None
        if self._current_id is None:
            return
        note = next((n for n in notes_repo.list_notes(self.conn) if n.id == self._current_id), None)
        if note is None:
            return
        # Block signals while loading to avoid save-on-load loops.
        self.title_edit.blockSignals(True)
        self.body_edit.blockSignals(True)
        self.title_edit.setText(note.title)
        self.body_edit.setPlainText(note.body)
        self.title_edit.blockSignals(False)
        self.body_edit.blockSignals(False)
        link = ""
        if note.linked_kind and note.linked_key:
            link = f"Пов'язано: {note.linked_kind} = {note.linked_key}"
        self.link_label.setText(link)

    def _save_current(self) -> None:
        if self._current_id is None:
            return
        title = self.title_edit.text().strip() or "Без назви"
        notes_repo.update_note(
            self.conn, self._current_id, title=title, body=self.body_edit.toPlainText()
        )
        item = self.tree.currentItem()
        if item is not None:
            item.setText(0, title)

    def _prompt_title(self, prompt: str) -> str | None:
        text, ok = QInputDialog.getText(self, "Нотатка", prompt)
        return text.strip() if ok and text.strip() else None

    def create_note(self, title: str, parent_id: int | None = None) -> int:
        note_id = notes_repo.create_note(self.conn, title, parent_id=parent_id)
        self.refresh_tree(select_id=note_id)
        return note_id

    def _add_note(self) -> None:
        title = self._prompt_title("Назва нової нотатки:")
        if title:
            self.create_note(title)

    def _add_child_note(self) -> None:
        parent_id = self._selected_id()
        title = self._prompt_title("Назва піднотатки:")
        if title:
            self.create_note(title, parent_id=parent_id)

    def _delete_note(self) -> None:
        note_id = self._selected_id()
        if note_id is None:
            return
        answer = QMessageBox.question(
            self,
            "Видалити нотатку",
            "Видалити цю нотатку разом із піднотатками?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            notes_repo.delete_note(self.conn, note_id)
            self._current_id = None
            self.title_edit.clear()
            self.body_edit.clear()
            self.refresh_tree()
