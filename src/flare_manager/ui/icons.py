"""Qt-facing icon provider with an in-memory QIcon cache."""

from __future__ import annotations

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap

from flare_manager.core.icons import IconAtlas


class IconProvider:
    def __init__(self, atlas: IconAtlas) -> None:
        self.atlas = atlas
        self._cache: dict[int, QIcon | None] = {}

    def icon_for(self, icon_id: int | None) -> QIcon | None:
        if icon_id is None:
            return None
        if icon_id in self._cache:
            return self._cache[icon_id]
        icon: QIcon | None = None
        image = self.atlas.crop(icon_id)
        if image is not None:
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer, "PNG")
            buffer.close()
            qimage = QImage.fromData(buffer.data())
            if not qimage.isNull():
                pixmap = QPixmap.fromImage(qimage).scaled(
                    20,
                    20,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                icon = QIcon(pixmap)
        self._cache[icon_id] = icon
        return icon
