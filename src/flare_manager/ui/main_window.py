"""Main window: menu bar (File/Edit/Settings/Help) + tabbed catalog views."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QMainWindow,
    QStatusBar,
    QTabWidget,
)

from flare_manager.core.icons import IconAtlas
from flare_manager.core.paths import GamePaths
from flare_manager.storage.database import CatalogDatabase
from flare_manager.storage.settings import AppSettings, default_settings_path
from flare_manager.ui.about_dialog import AboutDialog
from flare_manager.ui.app_icon import app_icon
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
        self.setWindowIcon(app_icon())
        self.db_path = Path(db_path)
        self.settings_path = settings_path or default_settings_path(self.db_path)
        self._restore_window_geometry()
        self.game_paths = game_paths
        self.stack = stack
        saved_lang = AppSettings.load(self.settings_path).ui_language
        self.lang = saved_lang or "uk"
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

        self._build_menu_bar()
        self.tabs = QTabWidget()
        saves_dir = game_paths.saves_dir if game_paths else None
        self.items_tab = ItemsTab(
            self.conn, lang=self.lang, icon_provider=icon_provider, settings_path=self.settings_path
        )
        self.locations_tab = LocationsTab(
            self.conn,
            saves_dir,
            lang=self.lang,
            stack=stack,
            layout_path=self.settings_path.parent / "locations_layout.json",
            settings_path=self.settings_path,
        )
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

    def _build_menu_bar(self) -> None:
        menubar = self.menuBar()

        file_menu = menubar.addMenu("Файл")
        self.import_action = QAction("Імпортувати дані гри", self)
        self.import_action.triggered.connect(self.start_import)
        file_menu.addAction(self.import_action)
        file_menu.addSeparator()
        self.exit_action = QAction("Вихід", self)
        # StandardKey.Quit has no default binding on Linux, so spell it out.
        self.exit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.exit_action.triggered.connect(self.close)
        file_menu.addAction(self.exit_action)

        edit_menu = menubar.addMenu("Правка")
        self.search_action = QAction("Пошук…", self)
        self.search_action.setShortcut(QKeySequence("Ctrl+K"))
        self.search_action.triggered.connect(self.open_global_search)
        edit_menu.addAction(self.search_action)

        settings_menu = menubar.addMenu("Налаштування")
        lang_menu = settings_menu.addMenu("Мова назв")
        self._lang_group = QActionGroup(self)
        self.lang_actions: dict[str, QAction] = {}
        for text, code in (("Українська", "uk"), ("English", "en")):
            lang_action = QAction(text, self)
            lang_action.setCheckable(True)
            lang_action.setChecked(code == self.lang)
            lang_action.setData(code)
            lang_action.triggered.connect(self._on_lang_changed)
            self._lang_group.addAction(lang_action)
            lang_menu.addAction(lang_action)
            self.lang_actions[code] = lang_action
        settings_menu.addSeparator()
        self.settings_action = QAction("Налаштування шляхів…", self)
        self.settings_action.triggered.connect(self.open_settings)
        settings_menu.addAction(self.settings_action)

        help_menu = menubar.addMenu("Допомога")
        self.about_action = QAction("Про програму", self)
        self.about_action.triggered.connect(self.open_about)
        help_menu.addAction(self.about_action)

    def _on_lang_changed(self) -> None:
        action = self._lang_group.checkedAction()
        if action is None:
            return
        self.lang = action.data() or "uk"
        self.items_tab.set_lang(self.lang)
        self.locations_tab.set_lang(self.lang)
        self.maps_tab.set_lang(self.lang)
        self.heroes_tab.set_lang(self.lang)
        self.enemies_tab.set_lang(self.lang)
        self.quests_tab.set_lang(self.lang)
        try:
            settings = AppSettings.load(self.settings_path)
            settings.ui_language = self.lang
            settings.save(self.settings_path)
        except OSError:
            pass  # language persistence is a nicety; never break the UI over it

    def open_about(self) -> None:
        dialog = AboutDialog(self, stack_name=self.db.get_meta("stack"))
        dialog.exec()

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
