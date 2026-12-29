"""Game path overrides dialog (saved to settings.json next to the DB)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from flare_manager.storage.settings import AppSettings


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Налаштування шляхів гри")
        self.resize(620, 220)
        self.settings = settings

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Порожні поля = автопоиск. Зміни шляхів застосовуються після перезапуску застосунку."
            )
        )
        form = QFormLayout()
        self.mods_edit = QLineEdit(settings.mods_dir or "")
        self.user_data_edit = QLineEdit(settings.user_data_dir or "")
        self.user_config_edit = QLineEdit(settings.user_config_dir or "")
        form.addRow("Тека mods:", self._with_browse(self.mods_edit))
        form.addRow("Дані користувача (saves):", self._with_browse(self.user_data_edit))
        form.addRow("Конфігурація (mods.txt):", self._with_browse(self.user_config_edit))
        layout.addLayout(form)

        buttons = QHBoxLayout()
        save_button = QPushButton("Зберегти")
        save_button.clicked.connect(self.accept)
        cancel_button = QPushButton("Скасувати")
        cancel_button.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(save_button)
        buttons.addWidget(cancel_button)
        layout.addLayout(buttons)

    def _with_browse(self, edit: QLineEdit) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        browse = QPushButton("Огляд…")
        browse.clicked.connect(lambda: self._browse(edit))
        row.addWidget(browse)
        return holder

    def _browse(self, edit: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Оберіть теку", edit.text() or str(Path.home()))
        if chosen:
            edit.setText(chosen)

    def collect(self) -> AppSettings:
        return AppSettings(
            mods_dir=self.mods_edit.text().strip() or None,
            user_data_dir=self.user_data_edit.text().strip() or None,
            user_config_dir=self.user_config_edit.text().strip() or None,
            maps_splitter_sizes=self.settings.maps_splitter_sizes,
            maps_sections_splitter_sizes=self.settings.maps_sections_splitter_sizes,
        )
