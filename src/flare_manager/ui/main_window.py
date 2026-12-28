"""Main window: toolbar (language, import) + tabbed catalog views."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QMainWindow,
    QStatusBar,
    QTabWidget,
    QToolBar,
)

from flare_manager.core.paths import GamePaths
from flare_manager.storage.database import CatalogDatabase
from flare_manager.ui.heroes_tab import HeroesTab
from flare_manager.ui.items_tab import ItemsTab
from flare_manager.ui.locations_tab import LocationsTab
from flare_manager.ui.maps_tab import MapsTab
from flare_manager.ui.notes_tab import NotesTab
from flare_manager.ui.quests_tab import QuestsTab
from flare_manager.ui.workers import ImportWorker


class MainWindow(QMainWindow):
    def __init__(
        self,
        db_path: Path,
        game_paths: GamePaths | None = None,
        stack=None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Flare MI Manager (read-only)")
        self.resize(1320, 840)
        self.db_path = Path(db_path)
        self.game_paths = game_paths
        self.stack = stack
        self.lang = "uk"
        self.worker: ImportWorker | None = None

        self.db = CatalogDatabase(self.db_path)
        self.conn = self.db.conn

        self._build_toolbar()
        self.tabs = QTabWidget()
        saves_dir = game_paths.saves_dir if game_paths else None
        self.items_tab = ItemsTab(self.conn, lang=self.lang)
        self.locations_tab = LocationsTab(self.conn, saves_dir, lang=self.lang)
        self.maps_tab = MapsTab(self.conn, stack, lang=self.lang)
        self.heroes_tab = HeroesTab(self.conn, saves_dir, stack=stack, lang=self.lang)
        self.quests_tab = QuestsTab(self.conn, saves_dir, lang=self.lang)
        self.notes_tab = NotesTab(self.conn)
        self.tabs.addTab(self.items_tab, "Предмети")
        self.tabs.addTab(self.locations_tab, "Локації")
        self.tabs.addTab(self.maps_tab, "Мапи")
        self.tabs.addTab(self.heroes_tab, "Герої та скрині")
        self.tabs.addTab(self.quests_tab, "Квести")
        self.tabs.addTab(self.notes_tab, "Нотатки")
        self.setCentralWidget(self.tabs)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self._update_status_from_meta()
        if self.db.get_meta("stack") is None and stack is not None:
            self.start_import()

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main")
        self.addToolBar(toolbar)

        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Українська", "uk")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)
        toolbar.addWidget(QLabel("Мова назв: "))
        toolbar.addWidget(self.lang_combo)

        import_action = QAction("Імпортувати дані гри", self)
        import_action.triggered.connect(self.start_import)
        toolbar.addAction(import_action)

        self.import_action = import_action

    def _on_lang_changed(self) -> None:
        self.lang = self.lang_combo.currentData() or "uk"
        self.items_tab.set_lang(self.lang)
        self.locations_tab.set_lang(self.lang)
        self.maps_tab.set_lang(self.lang)
        self.heroes_tab.set_lang(self.lang)
        self.quests_tab.set_lang(self.lang)

    def _update_status_from_meta(self) -> None:
        stack_name = self.db.get_meta("stack") or "не імпортовано"
        imported_at = self.db.get_meta("imported_at") or "—"
        items_count = self.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        self.status.showMessage(
            f"Стек модів: {stack_name}  •  Імпорт: {imported_at}  •  Предметів: {items_count}"
        )

    def start_import(self) -> None:
        if self.stack is None:
            self.status.showMessage("Стек модів недоступний: гру не знайдено (див. налаштування шляхів).")
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self.import_action.setEnabled(False)
        self.status.showMessage("Імпортування…")
        self.worker = ImportWorker(self.stack, self.db_path)
        self.worker.finished_counts.connect(self._on_import_finished)
        self.worker.failed.connect(self._on_import_failed)
        self.worker.start()

    def _on_import_finished(self, counts: dict) -> None:
        self.import_action.setEnabled(True)
        self.items_tab.refresh()
        self.locations_tab.refresh_heroes()
        self.maps_tab.refresh_list()
        self.heroes_tab.refresh_all()
        self.quests_tab.refresh_all()
        self._update_status_from_meta()
        self.status.showMessage(
            f"Імпорт завершено: предметів {counts.get('items', 0)}, карт {counts.get('maps', 0)}"
        )

    def _on_import_failed(self, message: str) -> None:
        self.import_action.setEnabled(True)
        self.status.showMessage(f"Помилка імпорту: {message}")

    def closeEvent(self, event) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.wait()
        self.db.close()
        super().closeEvent(event)
