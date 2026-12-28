"""Background import worker (keeps the UI responsive during re-import)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from flare_manager.core.mod_stack import ModStack
from flare_manager.storage.database import CatalogDatabase


class ImportWorker(QThread):
    finished_counts = Signal(dict)
    failed = Signal(str)

    def __init__(self, stack: ModStack, db_path: Path) -> None:
        super().__init__()
        self.stack = stack
        self.db_path = Path(db_path)

    def run(self) -> None:
        try:
            db = CatalogDatabase(self.db_path)
            try:
                counts = db.import_game(self.stack)
            finally:
                db.close()
        except Exception as exc:  # noqa: BLE001 - surfaced in the status bar, not swallowed
            self.failed.emit(str(exc))
            return
        self.finished_counts.emit(counts)
