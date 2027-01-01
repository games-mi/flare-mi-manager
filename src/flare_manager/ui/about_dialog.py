"""About dialog (Help -> About): app icon, version and short description."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from flare_manager import __author__, __version__
from flare_manager.ui.app_icon import app_icon, app_icon_path


class AboutDialog(QDialog):
    def __init__(self, parent=None, stack_name: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Про програму")
        self.setWindowIcon(app_icon())
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)

        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = self._icon_pixmap()
        if pixmap is not None:
            icon_label.setPixmap(pixmap)
        layout.addWidget(icon_label)

        title = QLabel("<b>Flare MI Manager</b>")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        version = QLabel(f"Версія {__version__}")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(version)

        author = QLabel(f"Автор: {__author__}")
        author.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(author)

        description = QLabel(
            "Читальний (read-only) каталог/менеджер для гри Flare RPG "
            "(кампанія Empyrean Campaign): предмети, локації, мапи, "
            "герої та скрині, вороги, квести й нотатки. Програма не "
            "змінює файли збережень гри — усі дані читаються напряму."
        )
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(description)

        if stack_name:
            stack_label = QLabel(f"Стек модів: {stack_name}")
            stack_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(stack_label)

        buttons = QDialogButtonBox()
        close_button = buttons.addButton("Закрити", QDialogButtonBox.ButtonRole.AcceptRole)
        close_button.clicked.connect(self.accept)
        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(buttons)
        button_row.addStretch(1)
        layout.addLayout(button_row)

    @staticmethod
    def _icon_pixmap() -> QPixmap | None:
        path = app_icon_path()
        pixmap = None
        if path is not None:
            pixmap = QPixmap(str(path))
        if pixmap is None or pixmap.isNull():
            pixmap = app_icon().pixmap(128, 128)
        if pixmap.isNull():
            return None
        return pixmap.scaled(
            128,
            128,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
