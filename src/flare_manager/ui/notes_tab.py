"""Notes tab: hierarchical user notes, in the catalog DB or as .md files.

The "file" storage keeps one ``.md`` file per note plus an ``index.json``
tree file in a user-chosen directory, so notes can be synced between
machines with git (e.g. a private GitHub repo): pull, then press
"Оновити" to re-read the directory.

The editor area is a tab strip: the pinned leftmost "Поточний" tab follows
the tree selection, while extra tabs (opened from the tree's context menu,
closable via their × buttons) stay bound to the note they were opened for.
Tab strip state (open tabs, active tab, per-tab editor views) is persisted
per storage mode together with tree expansion/selection and splitter sizes.
Siblings in the tree can be ordered by title (ascending/descending) or by
the order they were added; the choice is kept in the app settings.
"""

from __future__ import annotations

import sqlite3
from functools import cmp_to_key
from pathlib import Path

from PySide6.QtCore import QCollator, QLocale, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabBar,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flare_manager.storage import file_notes
from flare_manager.storage import notes as notes_repo
from flare_manager.storage.settings import AppSettings

_AnyNote = notes_repo.Note | file_notes.FileNote
_CURRENT_TAB_TITLE = "Поточний"
_NOTE_SORTS = ("title_asc", "title_desc", "added")
_DEFAULT_NOTE_SORT = "title_asc"


class _NoteEditorPane(QWidget):
    """One note editor (title + body + link label) inside a tab."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.note_id: int | str | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Заголовок:"))
        self.title_edit = QLineEdit()
        layout.addWidget(self.title_edit)
        layout.addWidget(QLabel("Текст:"))
        self.body_edit = QPlainTextEdit()
        layout.addWidget(self.body_edit, 1)
        self.link_label = QLabel("")
        layout.addWidget(self.link_label)


class NotesTab(QWidget):
    # Short status texts for the main window status bar (save errors, refresh).
    message = Signal(str)

    def __init__(self, conn: sqlite3.Connection, settings_path: Path | None = None) -> None:
        super().__init__()
        self.conn = conn
        self.settings_path = Path(settings_path) if settings_path else None
        self._current_id: int | str | None = None
        self._mode = "db"
        self._sort = _DEFAULT_NOTE_SORT
        self._rebuilding = False
        self._clearing_tabs = False
        # Persisted UI state, per storage mode (see _save_state/_restore_settings).
        self._restoring = False
        self._expanded: dict[str, set] = {"db": set(), "file": set()}
        self._selected_by_mode: dict[str, int | str | None] = {"db": None, "file": None}
        self._open_tabs: dict[str, list] = {"db": [], "file": []}
        self._active_tab: dict[str, int | str | None] = {"db": None, "file": None}
        self._current_view: dict[str, dict[str, int]] = {"db": {}, "file": {}}
        self._current_views_by_note: dict[str, dict] = {"db": {}, "file": {}}
        self._tab_views: dict[str, dict] = {"db": {}, "file": {}}
        self._pending_views: list[tuple[_NoteEditorPane, dict[str, int]]] = []
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(800)
        self._save_timer.timeout.connect(self._save_state)
        self._build_ui()
        self._restore_settings()
        self._restoring = True
        try:
            self.refresh_tree(select_id=self._selected_by_mode[self._mode])
            self._restore_open_tabs()
        except (OSError, ValueError) as exc:
            # A broken file store must not keep the whole window from opening.
            error_text = f"Помилка читання теки нотаток: {exc}"
            QTimer.singleShot(0, lambda: self.message.emit(error_text))
        finally:
            self._restoring = False

    # -- settings -------------------------------------------------------------

    def _restore_settings(self) -> None:
        if self.settings_path is None:
            return
        settings = AppSettings.load(self.settings_path)
        if settings.notes_dir:
            self.dir_edit.setText(settings.notes_dir)
        if settings.notes_storage == "file":
            self._mode = "file"
            self.storage_combo.blockSignals(True)
            self.storage_combo.setCurrentIndex(self.storage_combo.findData("file"))
            self.storage_combo.blockSignals(False)
        if settings.notes_sort in _NOTE_SORTS:
            self._sort = settings.notes_sort
            index = self.sort_combo.findData(self._sort)
            if index >= 0:
                self.sort_combo.blockSignals(True)
                self.sort_combo.setCurrentIndex(index)
                self.sort_combo.blockSignals(False)
        self._sync_storage_controls()
        sizes = settings.notes_splitter_sizes
        if sizes and len(sizes) == 2 and all(v > 0 for v in sizes):
            self.splitter.setSizes([int(v) for v in sizes])
        if settings.notes_db_expanded_ids is not None:
            self._expanded["db"] = set(settings.notes_db_expanded_ids)
        if settings.notes_file_expanded_ids is not None:
            self._expanded["file"] = {i for i in settings.notes_file_expanded_ids if i}
        self._selected_by_mode["db"] = settings.notes_db_selected_id
        self._selected_by_mode["file"] = settings.notes_file_selected_id
        if settings.notes_db_open_tabs is not None:
            self._open_tabs["db"] = list(settings.notes_db_open_tabs)
        if settings.notes_file_open_tabs is not None:
            self._open_tabs["file"] = [i for i in settings.notes_file_open_tabs if i]
        self._active_tab["db"] = settings.notes_db_active_tab
        self._active_tab["file"] = settings.notes_file_active_tab
        self._current_view["db"] = dict(settings.notes_db_current_view)
        self._current_view["file"] = dict(settings.notes_file_current_view)
        for mode in ("db", "file"):
            selected = self._selected_by_mode[mode]
            view = self._current_view[mode]
            if selected is not None and view:
                self._current_views_by_note[mode][selected] = dict(view)
        for key, raw in settings.notes_db_tab_views.items():
            if key.isdigit():
                self._tab_views["db"][int(key)] = dict(raw)
        self._tab_views["file"] = {
            key: dict(raw) for key, raw in settings.notes_file_tab_views.items()
        }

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

    # -- persisted UI state (splitter, tree, tabs, editor views) ----------------

    def _schedule_save(self, *_args: object) -> None:
        if not self._restoring:
            self._save_timer.start()

    def save_state(self) -> None:
        """Flush pending state now (MainWindow calls this on close)."""
        self._save_timer.stop()
        self._save_state()

    def _save_state(self) -> None:
        if self.settings_path is None or self._restoring:
            return
        self._capture_all_panes()
        active_widget = self.tabs.currentWidget()
        if active_widget is not None:
            self._active_tab[self._mode] = (
                None
                if active_widget is self.current_pane
                else getattr(active_widget, "note_id", None)
            )
        try:
            settings = AppSettings.load(self.settings_path)
            settings.notes_storage = self._mode
            settings.notes_dir = self.dir_edit.text().strip() or None
            settings.notes_sort = self._sort
            sizes = self.splitter.sizes()
            if len(sizes) == 2 and all(v > 0 for v in sizes):
                settings.notes_splitter_sizes = [int(v) for v in sizes]
            settings.notes_db_expanded_ids = sorted(self._expanded["db"])
            settings.notes_file_expanded_ids = sorted(self._expanded["file"])
            settings.notes_db_selected_id = _db_id(self._selected_by_mode["db"])
            settings.notes_file_selected_id = _file_id(self._selected_by_mode["file"])
            settings.notes_db_open_tabs = list(self._open_tabs["db"])
            settings.notes_file_open_tabs = list(self._open_tabs["file"])
            settings.notes_db_active_tab = _db_id(self._active_tab["db"])
            settings.notes_file_active_tab = _file_id(self._active_tab["file"])
            settings.notes_db_current_view = dict(self._current_view["db"])
            settings.notes_file_current_view = dict(self._current_view["file"])
            settings.notes_db_tab_views = {
                str(note_id): dict(view)
                for note_id, view in sorted(self._tab_views["db"].items())
            }
            settings.notes_file_tab_views = {
                note_id: dict(view)
                for note_id, view in sorted(self._tab_views["file"].items())
            }
            settings.save(self.settings_path)
        except OSError:
            pass  # persisted UI state is a nicety; never break the UI over it

    # -- editor panes -------------------------------------------------------------

    def _wire_pane(self, pane: _NoteEditorPane) -> None:
        pane.title_edit.textChanged.connect(lambda _t, p=pane: self._save_pane(p))
        pane.title_edit.editingFinished.connect(self._on_title_editing_finished)
        # QPlainTextEdit.textChanged carries no argument, QLineEdit's carries text.
        pane.body_edit.textChanged.connect(lambda _t=None, p=pane: self._save_pane(p))
        pane.body_edit.verticalScrollBar().valueChanged.connect(self._schedule_save)
        pane.body_edit.cursorPositionChanged.connect(lambda: self._schedule_save())

    def _pane_note_id(self, pane: _NoteEditorPane) -> int | str | None:
        return self._current_id if pane is self.current_pane else pane.note_id

    def _extra_panes(self) -> list[_NoteEditorPane]:
        return [
            self.tabs.widget(i)
            for i in range(1, self.tabs.count())
            if isinstance(self.tabs.widget(i), _NoteEditorPane)
        ]

    def _extra_pane_for(self, note_id: int | str) -> _NoteEditorPane | None:
        return next((p for p in self._extra_panes() if p.note_id == note_id), None)

    def _capture_pane_view(self, pane: _NoteEditorPane) -> dict[str, int]:
        return {
            "scroll": int(pane.body_edit.verticalScrollBar().value()),
            "cursor": int(pane.body_edit.textCursor().position()),
        }

    def _capture_current_pane(self) -> None:
        if self._current_id is None:
            return
        view = self._capture_pane_view(self.current_pane)
        self._current_views_by_note[self._mode][self._current_id] = view
        self._current_view[self._mode] = dict(view)

    def _capture_pane(self, pane: _NoteEditorPane) -> None:
        if pane is self.current_pane:
            self._capture_current_pane()
        elif pane.note_id is not None:
            self._tab_views[self._mode][pane.note_id] = self._capture_pane_view(pane)

    def _capture_all_panes(self) -> None:
        self._capture_current_pane()
        for pane in self._extra_panes():
            self._capture_pane(pane)

    def _apply_view(self, pane: _NoteEditorPane, view: dict[str, int] | None) -> None:
        self._pending_views = [(p, v) for p, v in self._pending_views if p is not pane]
        if not view:
            return
        self._pending_views.append((pane, dict(view)))
        self._apply_pending(pane)

    def _apply_pending(self, pane: _NoteEditorPane) -> None:
        view = next((v for p, v in self._pending_views if p is pane), None)
        if view is None:
            return
        cursor = pane.body_edit.textCursor()
        cursor.setPosition(max(0, min(view["cursor"], len(pane.body_edit.toPlainText()))))
        pane.body_edit.setTextCursor(cursor)
        scroll_bar = pane.body_edit.verticalScrollBar()
        scroll_bar.setValue(max(0, min(view["scroll"], scroll_bar.maximum())))

    def _forget_pending(self, pane: _NoteEditorPane) -> None:
        self._pending_views = [(p, v) for p, v in self._pending_views if p is not pane]

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # Scroll ranges are only final once shown; re-apply, then drop retries.
        for pane, _view in list(self._pending_views):
            self._apply_pending(pane)
        self._pending_views.clear()

    def _fill_pane(self, pane: _NoteEditorPane, note: _AnyNote) -> None:
        pane.title_edit.blockSignals(True)
        pane.body_edit.blockSignals(True)
        pane.title_edit.setText(note.title)
        pane.body_edit.setPlainText(note.body)
        pane.title_edit.blockSignals(False)
        pane.body_edit.blockSignals(False)
        link = ""
        if note.linked_kind and note.linked_key:
            link = f"Пов'язано: {note.linked_kind} = {note.linked_key}"
        pane.link_label.setText(link)

    def _refresh_extra_pane(self, pane: _NoteEditorPane, note: _AnyNote) -> None:
        """Sync an extra tab bound to `note` after the current tab loaded it."""
        self._capture_pane(pane)
        self._fill_pane(pane, note)
        self._apply_view(pane, self._tab_views[self._mode].get(note.id))

    def _mirror_to_panes(
        self, source: _NoteEditorPane, note_id: int | str, title: str, body: str
    ) -> None:
        """Push a just-saved title/body into other panes showing the same note."""
        for pane in [self.current_pane, *self._extra_panes()]:
            if pane is source or self._pane_note_id(pane) != note_id:
                continue
            self._capture_pane(pane)
            pane.title_edit.blockSignals(True)
            pane.body_edit.blockSignals(True)
            pane.title_edit.setText(title)
            pane.body_edit.setPlainText(body)
            pane.title_edit.blockSignals(False)
            pane.body_edit.blockSignals(False)
            if pane is self.current_pane:
                self._apply_view(pane, self._current_views_by_note[self._mode].get(note_id))
            else:
                self._apply_view(pane, self._tab_views[self._mode].get(note_id))

    def _save_pane(self, pane: _NoteEditorPane) -> None:
        note_id = self._pane_note_id(pane)
        if note_id is None:
            return
        title = pane.title_edit.text().strip() or "Без назви"
        body = pane.body_edit.toPlainText()
        try:
            if self._mode == "file":
                root = self._notes_root()
                if root is None:
                    return
                file_notes.update_file_note(root, str(note_id), title=title, body=body)
            else:
                notes_repo.update_note(self.conn, int(note_id), title=title, body=body)
        except (OSError, ValueError, KeyError) as exc:
            # textChanged fires per keystroke: report in the status bar, never modally.
            self.message.emit(f"Помилка збереження нотатки: {exc}")
            return
        item = self._find_tree_item(note_id)
        if item is not None:
            item.setText(0, title)
        for index in range(1, self.tabs.count()):
            extra = self.tabs.widget(index)
            if isinstance(extra, _NoteEditorPane) and extra.note_id == note_id:
                self.tabs.setTabText(index, title)
        self._mirror_to_panes(pane, note_id, title, body)

    def _save_current(self) -> None:
        self._save_pane(self.current_pane)

    # -- editor tabs ----------------------------------------------------------------

    def open_note_tab(self, note_id: int | str) -> _NoteEditorPane | None:
        """Open (or activate) the extra tab bound to `note_id`."""
        existing = self._extra_pane_for(note_id)
        if existing is not None:
            self.tabs.setCurrentWidget(existing)
            return existing
        note = next((n for n in self._load_notes() if n.id == note_id), None)
        if note is None:
            return None
        pane = self._add_extra_pane(note)
        self.tabs.setCurrentWidget(pane)
        self._schedule_save()
        return pane

    def _add_extra_pane(self, note: _AnyNote) -> _NoteEditorPane:
        pane = _NoteEditorPane(self)
        pane.note_id = note.id
        self._wire_pane(pane)
        self._fill_pane(pane, note)
        if note.id not in self._open_tabs[self._mode]:
            self._open_tabs[self._mode].append(note.id)
        self.tabs.addTab(pane, note.title)
        self._apply_view(pane, self._tab_views[self._mode].get(note.id))
        return pane

    def _restore_open_tabs(self) -> None:
        notes_by_id = {n.id: n for n in self._load_notes()}
        restored: list[int | str] = []
        for note_id in self._open_tabs[self._mode]:
            note = notes_by_id.get(note_id)
            if note is None:
                continue
            restored.append(note_id)
            self._add_extra_pane(note)
        self._open_tabs[self._mode] = restored
        active_pane = self._extra_pane_for(self._active_tab[self._mode])  # type: ignore[arg-type]
        self.tabs.setCurrentWidget(active_pane if active_pane is not None else self.current_pane)

    def _clear_extra_tabs(self) -> None:
        self._clearing_tabs = True
        try:
            for index in range(self.tabs.count() - 1, 0, -1):
                pane = self.tabs.widget(index)
                self.tabs.removeTab(index)
                if isinstance(pane, _NoteEditorPane):
                    self._forget_pending(pane)
                    pane.deleteLater()
        finally:
            self._clearing_tabs = False

    def _prune_tabs(self, known_ids: set) -> None:
        for index in range(self.tabs.count() - 1, 0, -1):
            pane = self.tabs.widget(index)
            if isinstance(pane, _NoteEditorPane) and pane.note_id not in known_ids:
                self._forget_pending(pane)
                self.tabs.removeTab(index)
                pane.deleteLater()
        self._open_tabs[self._mode] = [
            note_id for note_id in self._open_tabs[self._mode] if note_id in known_ids
        ]

    def _on_tab_close_requested(self, index: int) -> None:
        if index <= 0:  # the pinned "Поточний" tab never closes
            return
        pane = self.tabs.widget(index)
        if not isinstance(pane, _NoteEditorPane):
            return
        self._capture_pane(pane)  # reopening later restores this pane's view
        self._forget_pending(pane)
        note_id = pane.note_id
        self.tabs.removeTab(index)
        pane.deleteLater()
        if note_id in self._open_tabs[self._mode]:
            self._open_tabs[self._mode].remove(note_id)
        self._schedule_save()

    def _on_tab_current_changed(self, index: int) -> None:
        if self._clearing_tabs:
            return
        widget = self.tabs.widget(index) if index >= 0 else None
        if widget is None:
            return
        self._active_tab[self._mode] = (
            None if widget is self.current_pane else getattr(widget, "note_id", None)
        )
        self._schedule_save()

    def _show_tree_context_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if item is None:
            return
        note_id = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(note_id, bool) or not (
            isinstance(note_id, int) or (isinstance(note_id, str) and note_id)
        ):
            return
        label = (
            "Перейти до відкритого таба"
            if self._extra_pane_for(note_id) is not None
            else "Відкрити в новому табі"
        )
        menu = QMenu(self)
        action = menu.addAction(label)
        if menu.exec(self.tree.viewport().mapToGlobal(pos)) is action:
            self.open_note_tab(note_id)

    # -- UI construction --------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Сховище:"))
        self.storage_combo = QComboBox()
        self.storage_combo.addItem("База даних", "db")
        self.storage_combo.addItem("Файли (.md, GitHub)", "file")
        self.storage_combo.currentIndexChanged.connect(self._on_storage_changed)
        top_row.addWidget(self.storage_combo)
        top_row.addWidget(QLabel("Директорія:"))
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("Тека з файловими нотатками (index.json + .md)")
        self.dir_edit.editingFinished.connect(self._on_dir_edited)
        top_row.addWidget(self.dir_edit, 1)
        self.dir_browse_button = QPushButton("Огляд…")
        self.dir_browse_button.clicked.connect(self._browse_dir)
        top_row.addWidget(self.dir_browse_button)
        root.addLayout(top_row)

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
        buttons.addWidget(QLabel("Сортування:"))
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Назва (А–Я)", "title_asc")
        self.sort_combo.addItem("Назва (Я–А)", "title_desc")
        self.sort_combo.addItem("Порядок додавання", "added")
        self.sort_combo.setToolTip("Порядок піднотаток у дереві на кожному рівні")
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        buttons.addWidget(self.sort_combo)
        root.addLayout(buttons)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.splitterMoved.connect(self._schedule_save)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel("Нотатки")
        # The header is not a sort control; ordering is set by sort_combo.
        self.tree.header().setSectionsClickable(False)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_tree_context_menu)
        self.tree.currentItemChanged.connect(self._on_selection_changed)
        self.tree.itemExpanded.connect(self._on_tree_expanded_changed)
        self.tree.itemCollapsed.connect(self._on_tree_expanded_changed)
        self.splitter.addWidget(self.tree)

        self.current_pane = _NoteEditorPane(self)
        self._wire_pane(self.current_pane)
        # Aliases: the pinned tab's widgets are the tab's public editor fields.
        self.title_edit = self.current_pane.title_edit
        self.body_edit = self.current_pane.body_edit
        self.link_label = self.current_pane.link_label

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.addTab(self.current_pane, _CURRENT_TAB_TITLE)
        self.tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.RightSide, None)
        self.tabs.tabCloseRequested.connect(self._on_tab_close_requested)
        self.tabs.currentChanged.connect(self._on_tab_current_changed)
        self.splitter.addWidget(self.tabs)

        self.splitter.setSizes([320, 760])
        root.addWidget(self.splitter, 1)
        self._sync_storage_controls()

    def _sync_storage_controls(self) -> None:
        is_file = self._mode == "file"
        self.dir_edit.setEnabled(is_file)
        self.dir_browse_button.setEnabled(is_file)
        self.refresh_button.setEnabled(is_file)

    # -- storage backend --------------------------------------------------------------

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

    # -- tree ordering ------------------------------------------------------------------

    def _sort_siblings(self, siblings: list[_AnyNote]) -> None:
        """Order one sibling group in `by_parent` per the selected sort."""
        if self._sort == "added":
            if self._mode == "db":
                siblings.sort(key=lambda note: note.id)
            # File notes keep their index.json order as loaded.
            return
        collator = QCollator(QLocale("uk_UA"))
        collator.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        siblings.sort(
            key=cmp_to_key(lambda a, b: collator.compare(a.title, b.title)),
            reverse=self._sort == "title_desc",
        )

    def _on_sort_changed(self, *_args: object) -> None:
        value = self.sort_combo.currentData()
        if value not in _NOTE_SORTS:
            return
        self._sort = value
        self._schedule_save()
        if not self._restoring:
            self._reload_preserving_selection()

    def _on_title_editing_finished(self) -> None:
        # A rename is saved per keystroke; re-sort only once the title field
        # loses focus, so the item does not jump around while typing.
        if self._restoring or self._rebuilding or self._sort == "added":
            return
        self._reload_preserving_selection()

    # -- tree / editor ------------------------------------------------------------------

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
        for siblings in by_parent.values():
            self._sort_siblings(siblings)
        # Drop persisted state of notes that no longer exist (e.g. git delete).
        self._expanded[self._mode].intersection_update(known_ids)
        for views in (self._current_views_by_note[self._mode], self._tab_views[self._mode]):
            for stale_id in [nid for nid in views if nid not in known_ids]:
                del views[stale_id]
        self._prune_tabs(known_ids)

        self._rebuilding = True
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
        self._restore_expansion()
        if self.tree.topLevelItemCount() and (select_id is None or not found_select):
            # Refresh after an external delete: don't leave a stale editor.
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._rebuilding = False
        return len(all_notes)

    def _restore_expansion(self) -> None:
        expanded = self._expanded[self._mode]
        if not expanded:
            return

        def walk(item: QTreeWidgetItem) -> None:
            note_id = item.data(0, Qt.ItemDataRole.UserRole)
            if note_id in expanded:
                item.setExpanded(True)
            for index in range(item.childCount()):
                walk(item.child(index))

        for index in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(index))

    def _find_tree_item(self, note_id: int | str) -> QTreeWidgetItem | None:
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            item = stack.pop()
            if item.data(0, Qt.ItemDataRole.UserRole) == note_id:
                return item
            stack.extend(item.child(i) for i in range(item.childCount()))
        return None

    def _selected_id(self) -> int | str | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        value = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(value, bool):
            return None
        return value if isinstance(value, int) or (isinstance(value, str) and value) else None

    def _on_selection_changed(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        # Remember the outgoing note's editor view before it gets replaced
        # (this also fires with current=None while the tree is rebuilt).
        self._capture_current_pane()
        if current is None:
            self._current_id = None
            self._selected_by_mode[self._mode] = None
            self.title_edit.clear()
            self.body_edit.clear()
            self.link_label.setText("")
            self._schedule_save()
            return
        note_id = current.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(note_id, bool) or not (
            isinstance(note_id, int) or (isinstance(note_id, str) and note_id)
        ):
            self._current_id = None
            self._selected_by_mode[self._mode] = None
            return
        self._current_id = note_id
        self._selected_by_mode[self._mode] = note_id
        try:
            note = next(
                (n for n in self._load_notes() if n.id == self._current_id), None
            )
        except (OSError, ValueError):
            note = None
        if note is None:
            return
        self._fill_pane(self.current_pane, note)
        self._apply_view(
            self.current_pane, self._current_views_by_note[self._mode].get(note.id)
        )
        extra = self._extra_pane_for(note.id)
        if extra is not None:
            self._refresh_extra_pane(extra, note)
        self._schedule_save()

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

    def _on_tree_expanded_changed(self, item: QTreeWidgetItem) -> None:
        note_id = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(note_id, bool) or not (
            isinstance(note_id, int) or (isinstance(note_id, str) and note_id)
        ):
            return
        if item.isExpanded():
            self._expanded[self._mode].add(note_id)
        elif not self._rebuilding:
            # tree.clear() during a rebuild may emit collapsed for the old
            # items; only genuine user collapses shrink the persisted set.
            self._expanded[self._mode].discard(note_id)
        self._schedule_save()

    # -- storage controls ---------------------------------------------------------------

    def _on_storage_changed(self) -> None:
        new_mode = "file" if self.storage_combo.currentData() == "file" else "db"
        if new_mode == self._mode:
            return
        self._save_state()  # flush the outgoing mode's tabs/state first
        self._clear_extra_tabs()
        self._pending_views.clear()
        self._mode = new_mode
        self._current_id = None
        self.title_edit.clear()
        self.body_edit.clear()
        self.link_label.setText("")
        self._sync_storage_controls()
        self._persist_settings()
        try:
            self.refresh_tree(select_id=self._selected_by_mode[new_mode])
            self._restore_open_tabs()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Нотатки", f"Не вдалося прочитати теку нотаток:\n{exc}"
            )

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
            self.message.emit("Вкажіть директорію файлових нотаток.")
            return
        count = self._reload_preserving_selection()
        if count is not None:
            self.message.emit(f"Оновлено файлових нотаток: {count}")


def _file_parent(parent_id: int | str | None) -> str | None:
    return parent_id if isinstance(parent_id, str) and parent_id else None


def _db_parent(parent_id: int | str | None) -> int | None:
    return parent_id if isinstance(parent_id, int) and not isinstance(parent_id, bool) else None


def _db_id(value: int | str | None) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _file_id(value: int | str | None) -> str | None:
    return value if isinstance(value, str) and value else None
