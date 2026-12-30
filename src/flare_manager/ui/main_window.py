"""Main window: toolbar (language, import) + tabbed catalog views."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QMainWindow,
    QStatusBar,
    QTabWidget,
    QToolBar,
)

from flare_manager.core.icons import IconAtlas
from flare_manager.core.paths import GamePaths
from flare_manager.storage.database import CatalogDatabase
from flare_manager.storage.settings import AppSettings, default_settings_path
from flare_manager.ui.enemies_tab import EnemiesTab
from flare_manager.ui.global_search import GlobalSearchDialog
from flare_manager.ui.heroes_tab import HeroesTab
from flare_manager.ui.icons import IconProvider
from flare_manager.ui.items_tab import ItemsTab
from flare_manager.ui.locations_tab import LocationsTab
from flare_manager.ui.maps_tab import MapsTab
from flare_manager.ui.notes_tab import NotesTab
from flare_manager.ui.quests_tab import QuestsTab
from flare_manager.ui.settings_dialog import SettingsDialog
from flare_manager.ui.workers import ImportWorker


class MainWindow(QMainWindow):
    def __init__(
        self,
        db_path: Path,
        game_paths: GamePaths | None = None,
        stack=None,
        settings_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Flare MI Manager (read-only)")
        self.db_path = Path(db_path)
        self.settings_path = settings_path or default_settings_path(self.db_path)
        self._restore_window_geometry()
        self.game_paths = game_paths
        self.stack = stack
        self.lang = "uk"
        self.worker: ImportWorker | None = None

        self.db = CatalogDatabase(self.db_path)
        self.conn = self.db.conn

        icon_provider = None
        if stack is not None:
            try:
                icon_provider = IconProvider(IconAtlas.from_stack(stack))
            except Exception:  # noqa: BLE001 - icons are decorative; UI must still open
                icon_provider = None
        self.icon_provider = icon_provider

        self._build_toolbar()
        self.tabs = QTabWidget()
        saves_dir = game_paths.saves_dir if game_paths else None
        self.items_tab = ItemsTab(
            self.conn, lang=self.lang, icon_provider=icon_provider, settings_path=self.settings_path
        )
        self.locations_tab = LocationsTab(self.conn, saves_dir, lang=self.lang)
        self.maps_tab = MapsTab(
            self.conn, stack, lang=self.lang, settings_path=self.settings_path
        )
        self.heroes_tab = HeroesTab(
            self.conn, saves_dir, stack=stack, lang=self.lang, icon_provider=icon_provider
        )
        self.enemies_tab = EnemiesTab(
            self.conn, saves_dir, lang=self.lang, settings_path=self.settings_path
        )
        self.quests_tab = QuestsTab(self.conn, saves_dir, lang=self.lang)
        self.notes_tab = NotesTab(self.conn, settings_path=self.settings_path)
        self.enemies_tab.open_map.connect(self._open_enemy_map)
        self.enemies_tab.open_item.connect(self._open_enemy_item)
        self.tabs.addTab(self.items_tab, "Предмети")
        self.tabs.addTab(self.locations_tab, "Локації")
        self.tabs.addTab(self.maps_tab, "Мапи")
        self.tabs.addTab(self.heroes_tab, "Герої та скрині")
        self.tabs.addTab(self.enemies_tab, "Вороги")
        self.tabs.addTab(self.quests_tab, "Квести")
        self.tabs.addTab(self.notes_tab, "Нотатки")
        self.setCentralWidget(self.tabs)
        self._restore_active_tab()
        self.tabs.currentChanged.connect(self._save_active_tab)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.notes_tab.message.connect(self.status.showMessage)
        self._update_status_from_meta()
        if self.db.get_meta("stack") is None and stack is not None:
            self.start_import()

    # -- window geometry (persisted in settings.json) ---------------------------
    def _restore_window_geometry(self) -> None:
        settings = AppSettings.load(self.settings_path)
        if settings.main_window_width and settings.main_window_height:
            self.resize(settings.main_window_width, settings.main_window_height)
        else:
            self.resize(1320, 840)
        if settings.main_window_x is not None and settings.main_window_y is not None:
            point = QPoint(settings.main_window_x, settings.main_window_y)
            # Skip a position on a since-disconnected monitor.
            if any(
                screen.availableGeometry().contains(point)
                for screen in QGuiApplication.screens()
            ):
                self.move(point)
        if settings.main_window_maximized:
            self.showMaximized()

    def _save_window_geometry(self) -> None:
        try:
            settings = AppSettings.load(self.settings_path)
            # While maximized, persist the normal (unmaximized) rectangle;
            # if the platform reports none, keep the previously saved one.
            geometry = self.normalGeometry() if self.isMaximized() else self.geometry()
            if geometry.width() > 0 and geometry.height() > 0:
                settings.main_window_x = int(geometry.x())
                settings.main_window_y = int(geometry.y())
                settings.main_window_width = int(geometry.width())
                settings.main_window_height = int(geometry.height())
            settings.main_window_maximized = self.isMaximized()
            settings.save(self.settings_path)
        except OSError:
            pass  # window geometry is a nicety; never break the UI over it

    # -- active tab (persisted in settings.json) --------------------------------
    def _restore_active_tab(self) -> None:
        index = AppSettings.load(self.settings_path).active_tab_index
        if index is not None and 0 <= index < self.tabs.count():
            self.tabs.setCurrentIndex(index)

    def _save_active_tab(self, index: int) -> None:
        try:
            settings = AppSettings.load(self.settings_path)
            settings.active_tab_index = int(index)
            settings.save(self.settings_path)
        except OSError:
            pass  # active tab is a nicety; never break the UI over it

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

        search_action = QAction("Пошук… (Ctrl+K)", self)
        search_action.setShortcut(QKeySequence("Ctrl+K"))
        search_action.triggered.connect(self.open_global_search)
        toolbar.addAction(search_action)

        settings_action = QAction("Налаштування шляхів…", self)
        settings_action.triggered.connect(self.open_settings)
        toolbar.addAction(settings_action)

        self.import_action = import_action

    def _on_lang_changed(self) -> None:
        self.lang = self.lang_combo.currentData() or "uk"
        self.items_tab.set_lang(self.lang)
        self.locations_tab.set_lang(self.lang)
        self.maps_tab.set_lang(self.lang)
        self.heroes_tab.set_lang(self.lang)
        self.enemies_tab.set_lang(self.lang)
        self.quests_tab.set_lang(self.lang)

    def _open_enemy_map(self, map_rel: str) -> None:
        self.tabs.setCurrentWidget(self.maps_tab)
        self.maps_tab.select_map(map_rel)

    def _open_enemy_item(self, item_id: int) -> None:
        self.tabs.setCurrentWidget(self.items_tab)
        self.items_tab.select_item(item_id)

    def open_global_search(self) -> None:
        dialog = GlobalSearchDialog(self.conn, lang=self.lang, parent=self)
        if dialog.exec() and dialog.result is not None:
            self.open_search_result(dialog.result)

    def open_search_result(self, result: tuple[str, str, str, str]) -> None:
        from flare_manager.storage import queries

        kind, key, _display, _detail = result
        if kind == "item":
            self.tabs.setCurrentWidget(self.items_tab)
            self.items_tab.select_item(int(key))
        elif kind == "map":
            self.tabs.setCurrentWidget(self.maps_tab)
            self.maps_tab.select_map(key)
        elif kind == "quest":
            self.tabs.setCurrentWidget(self.quests_tab)
            self.quests_tab.select_quest(key)
        elif kind == "enemy":
            self.tabs.setCurrentWidget(self.enemies_tab)
            self.enemies_tab.select_enemy(key)
        elif kind == "npc":
            home_maps = queries.npc_home_maps(self.conn, key)
            self.tabs.setCurrentWidget(self.locations_tab)
            if home_maps:
                self.locations_tab.select_map(home_maps[0])

    def open_settings(self) -> None:
        settings = AppSettings.load(self.settings_path)
        dialog = SettingsDialog(settings, parent=self)
        if dialog.exec():
            dialog.collect().save(self.settings_path)
            self.status.showMessage(
                "Шляхи збережено. Перезапустіть застосунок, щоб вони застосувались."
            )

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
        self.enemies_tab.refresh_all()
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
        self.items_tab.save_state()
        self.enemies_tab.save_state()
        self.notes_tab.save_state()
        self._save_window_geometry()
        self.db.close()
        super().closeEvent(event)
