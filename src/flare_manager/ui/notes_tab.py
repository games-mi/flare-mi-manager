"""Notes tab: hierarchical user notes, in the catalog DB or as .md files.

The "file" storage keeps one ``.md`` file per note plus an ``index.json``
tree file in a user-chosen directory, so notes can be synced between
machines with git (e.g. a private GitHub repo): pull, then press
"Оновити" to re-read the directory.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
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

from flare_manager.storage import file_notes
from flare_manager.storage import notes as notes_repo
from flare_manager.storage.settings import AppSettings

_AnyNote = notes_repo.Note | file_notes.FileNote

_FILE_HINT = (
    "Файлові нотатки: кожна нотатка — окремий .md-файл, дерево — в index.json "
    "у цій теці. Для синхронізації через GitHub: git pull → кнопка «Оновити»."
)


class NotesTab(QWidget):
    def __init__(self, conn: sqlite3.Connection, settings_path: Path | None = None) -> None:
        super().__init__()
        self.conn = conn
        self.settings_path = Path(settings_path) if settings_path else None
        self._current_id: int | str | None = None
        self._mode = "db"
        self._build_ui()
        self._restore_settings()
        try:
            self.refresh_tree()
        except (OSError, ValueError) as exc:
            # A broken file store must not keep the whole window from opening.
            self._set_file_info(f"Помилка читання теки нотаток: {exc}")

    # -- settings -------------------------------------------------------------

    def _restore_settings(self) -> None:
        if self.settings_path is None:
            return
        settings = AppSettings.load(self.settings_path)
        if settings.notes_dir:
            self.dir_edit.setText(settings.notes_dir)
        if settings.notes_storage == "file":
            self._mode = "file"
            self.storage_combo.setCurrentIndex(
                self.storage_combo.findData("file")
            )
        self._sync_storage_controls()

    def _persist_settings(self) -> None:
        if self.settings_path is None:
            return
        try:
            settings = AppSettings.load(self.settings_path)
            settings.notes_storage = self._mode
            settings.notes_dir = self.dir_edit.text().strip() or None
            settings.save(self.settings_path)
        except OSError:
            pass  # settings are a nicety; never break the UI over them

    # -- UI construction --------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        storage_row = QHBoxLayout()
        storage_row.addWidget(QLabel("Сховище:"))
        self.storage_combo = QComboBox()
        self.storage_combo.addItem("База даних", "db")
        self.storage_combo.addItem("Файли (.md, GitHub)", "file")
        self.storage_combo.currentIndexChanged.connect(self._on_storage_changed)
        storage_row.addWidget(self.storage_combo)
        storage_row.addStretch(1)
        root.addLayout(storage_row)

        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Директорія:"))
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("Тека з файловими нотатками (index.json + .md)")
        self.dir_edit.editingFinished.connect(self._on_dir_edited)
        dir_row.addWidget(self.dir_edit, 1)
        self.dir_browse_button = QPushButton("Огляд…")
        self.dir_browse_button.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.dir_browse_button)
        root.addLayout(dir_row)

        self.hint_label = QLabel(_FILE_HINT)
        self.hint_label.setWordWrap(True)
        root.addWidget(self.hint_label)
        self.file_info_label = QLabel("")
        root.addWidget(self.file_info_label)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("Додати нотатку")
        self.add_button.clicked.connect(self._add_note)
        self.add_child_button = QPushButton("Додати піднотатку")
        self.add_child_button.clicked.connect(self._add_child_note)
        self.delete_button = QPushButton("Видалити")
        self.delete_button.clicked.connect(self._delete_note)
        self.refresh_button = QPushButton("Оновити")
        self.refresh_button.setToolTip("Перечитати нотатки з директорії (після git pull)")
        self.refresh_button.clicked.connect(self._refresh_from_disk)
        for button in (
            self.add_button,
            self.add_child_button,
            self.delete_button,
            self.refresh_button,
        ):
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
        self._sync_storage_controls()

    def _sync_storage_controls(self) -> None:
        is_file = self._mode == "file"
        self.dir_edit.setEnabled(is_file)
        self.dir_browse_button.setEnabled(is_file)
        self.refresh_button.setEnabled(is_file)
        self.hint_label.setVisible(is_file)
        self.file_info_label.setVisible(is_file)
        if not is_file:
            self.file_info_label.setText("")

    def _set_file_info(self, text: str) -> None:
        self.file_info_label.setText(text)

    def _update_file_info(self, count: int, refreshed: bool = False) -> None:
        if self._mode != "file":
            return
        text = f"Файлових нотаток: {count}"
        if refreshed:
            text += f" • Оновлено {datetime.now().strftime('%H:%M:%S')}"
        self._set_file_info(text)

    # -- storage backend --------------------------------------------------------

    def _notes_root(self) -> Path | None:
        text = self.dir_edit.text().strip()
        return Path(text).expanduser() if text else None

    def _ensure_notes_root(self) -> Path | None:
        """Return the file-notes directory, asking to pick one if unset."""
        root = self._notes_root()
        if root is not None:
            return root
        self._browse_dir()
        return self._notes_root()

    def _load_notes(self) -> list[_AnyNote]:
        if self._mode == "file":
            root = self._notes_root()
            return file_notes.list_file_notes(root) if root is not None else []
        return notes_repo.list_notes(self.conn)

    def _reload_preserving_selection(self) -> int | None:
        try:
            return self.refresh_tree(select_id=self._current_id)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Нотатки", f"Не вдалося прочитати теку нотаток:\n{exc}"
            )
            return None

    # -- tree / editor ------------------------------------------------------------

    def refresh_tree(self, select_id: int | str | None = None) -> int:
        # Load first: a broken file store keeps the previous tree on screen.
        all_notes = self._load_notes()
        known_ids = {note.id for note in all_notes}
        for note in all_notes:
            if note.parent_id is not None and note.parent_id not in known_ids:
                note.parent_id = None
        by_parent: dict[int | str | None, list[_AnyNote]] = {}
        for note in all_notes:
            by_parent.setdefault(note.parent_id, []).append(note)

        self.tree.clear()
        placed: set[int | str] = set()
        found_select = False

        def build(parent_id: int | str | None, parent_item: QTreeWidgetItem | None) -> None:
            nonlocal found_select
            for note in by_parent.get(parent_id, []):
                if note.id in placed:  # guard against cycles in a hand-edited index
                    continue
                placed.add(note.id)
                item = QTreeWidgetItem([note.title])
                item.setData(0, Qt.ItemDataRole.UserRole, note.id)
                if parent_item is None:
                    self.tree.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                if select_id is not None and note.id == select_id:
                    found_select = True
                    self.tree.setCurrentItem(item)
                    parents = []
                    cursor = item.parent()
                    while cursor is not None:
                        parents.append(cursor)
                        cursor = cursor.parent()
                    for ancestor in reversed(parents):
                        ancestor.setExpanded(True)
                build(note.id, item)

        build(None, None)
        if self.tree.topLevelItemCount() and (select_id is None or not found_select):
            # Refresh after an external delete: don't leave a stale editor.
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._update_file_info(len(all_notes))
        return len(all_notes)

    def _selected_id(self) -> int | str | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        value = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(value, bool):
            return None
        return value if isinstance(value, int) or (isinstance(value, str) and value) else None

    def _on_selection_changed(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        if current is None:
            self._current_id = None
            self.title_edit.clear()
            self.body_edit.clear()
            self.link_label.setText("")
            return
        note_id = current.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(note_id, bool) or not (
            isinstance(note_id, int) or (isinstance(note_id, str) and note_id)
        ):
            self._current_id = None
            return
        self._current_id = note_id
        try:
            note = next(
                (n for n in self._load_notes() if n.id == self._current_id), None
            )
        except (OSError, ValueError):
            note = None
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
        body = self.body_edit.toPlainText()
        try:
            if self._mode == "file":
                root = self._notes_root()
                if root is None:
                    return
                file_notes.update_file_note(
                    root, str(self._current_id), title=title, body=body
                )
            else:
                notes_repo.update_note(
                    self.conn, int(self._current_id), title=title, body=body
                )
        except (OSError, ValueError, KeyError) as exc:
            # textChanged fires per keystroke: report inline, never modally.
            self._set_file_info(f"Помилка збереження нотатки: {exc}")
            return
        item = self.tree.currentItem()
        if item is not None:
            item.setText(0, title)

    def _prompt_title(self, prompt: str) -> str | None:
        text, ok = QInputDialog.getText(self, "Нотатка", prompt)
        return text.strip() if ok and text.strip() else None

    def create_note(
        self, title: str, parent_id: int | str | None = None
    ) -> int | str | None:
        if self._mode == "file":
            root = self._ensure_notes_root()
            if root is None:
                return None
            note = file_notes.create_file_note(root, title, parent_id=_file_parent(parent_id))
            self.refresh_tree(select_id=note.id)
            return note.id
        note_id = notes_repo.create_note(self.conn, title, parent_id=_db_parent(parent_id))
        self.refresh_tree(select_id=note_id)
        return note_id

    def _add_note(self) -> None:
        title = self._prompt_title("Назва нової нотатки:")
        if not title:
            return
        try:
            self.create_note(title)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Нотатки", f"Не вдалося створити нотатку:\n{exc}")

    def _add_child_note(self) -> None:
        parent_id = self._selected_id()
        title = self._prompt_title("Назва піднотатки:")
        if not title:
            return
        try:
            self.create_note(title, parent_id=parent_id)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Нотатки", f"Не вдалося створити нотатку:\n{exc}")

    def _delete_note(self) -> None:
        note_id = self._selected_id()
        if note_id is None:
            return
        text = "Видалити цю нотатку разом із піднотатками?"
        if self._mode == "file":
            text += "\nФайли нотаток буде видалено з теки."
        answer = QMessageBox.question(
            self,
            "Видалити нотатку",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._mode == "file":
                root = self._notes_root()
                if root is not None:
                    file_notes.delete_file_note(root, str(note_id))
            else:
                notes_repo.delete_note(self.conn, int(note_id))
        except (OSError, ValueError, KeyError) as exc:
            QMessageBox.warning(self, "Нотатки", f"Не вдалося видалити нотатку:\n{exc}")
            return
        self._current_id = None
        self.title_edit.clear()
        self.body_edit.clear()
        self.link_label.setText("")
        self.refresh_tree()

    # -- storage controls -----------------------------------------------------------

    def _on_storage_changed(self) -> None:
        new_mode = "file" if self.storage_combo.currentData() == "file" else "db"
        if new_mode == self._mode:
            return
        self._mode = new_mode
        self._current_id = None
        self.title_edit.clear()
        self.body_edit.clear()
        self.link_label.setText("")
        self._sync_storage_controls()
        self._persist_settings()
        self._reload_preserving_selection()

    def _on_dir_edited(self) -> None:
        self._persist_settings()
        if self._mode == "file":
            self._reload_preserving_selection()

    def _browse_dir(self) -> None:
        current = self.dir_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Директорія файлових нотаток", current)
        if chosen:
            self.dir_edit.setText(chosen)
            self._persist_settings()
            if self._mode == "file":
                self._reload_preserving_selection()

    def _refresh_from_disk(self) -> None:
        """Button "Оновити": re-read index.json and .md bodies from disk."""
        if self._mode != "file":
            return
        if self._notes_root() is None:
            self._set_file_info("Вкажіть директорію файлових нотаток.")
            return
        count = self._reload_preserving_selection()
        if count is not None:
            self._update_file_info(count, refreshed=True)


def _file_parent(parent_id: int | str | None) -> str | None:
    return parent_id if isinstance(parent_id, str) and parent_id else None


def _db_parent(parent_id: int | str | None) -> int | None:
    return parent_id if isinstance(parent_id, int) and not isinstance(parent_id, bool) else None
