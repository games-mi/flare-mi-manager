"""Flare icon atlases: engine/icons.txt lists ``icon_set=<first_id>,<image>``.

Each atlas is a grid of 32x32 icons (16 columns). An item's ``icon`` id
falls into the set with the largest starting id <= icon id.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from flare_manager.core.flare_format import parse_file
from flare_manager.core.mod_stack import ModStack

ICON_SIZE = 32
COLUMNS = 16


class IconAtlas:
    def __init__(self, sets: list[tuple[int, Path]]) -> None:
        self.sets = sorted(sets)
        self._images: dict[Path, Image.Image] = {}

    @classmethod
    def from_stack(cls, stack: ModStack) -> IconAtlas:
        sets: list[tuple[int, Path]] = []
        resolved = stack.resolve("engine/icons.txt")
        if resolved is None:
            return cls([])
        preamble = parse_file(resolved.path, resolver=stack).preamble
        if preamble is None:
            return cls([])
        for raw in preamble.get_all("icon_set"):
            start_text, _, rel = raw.partition(",")
            start_text = start_text.strip()
            image_resolved = stack.resolve(rel.strip())
            if start_text.isdigit() and image_resolved is not None:
                sets.append((int(start_text), image_resolved.path))
        return cls(sets)

    def _image(self, path: Path) -> Image.Image:
        if path not in self._images:
            with Image.open(path) as image:
                self._images[path] = image.convert("RGBA").copy()
        return self._images[path]

    def crop(self, icon_id: int) -> Image.Image | None:
        if icon_id < 0:
            return None
        chosen: tuple[int, Path] | None = None
        for start, path in self.sets:
            if start <= icon_id:
                chosen = (start, path)
        if chosen is None:
            return None
        start, path = chosen
        index = icon_id - start
        image = self._image(path)
        col = index % COLUMNS
        row = index // COLUMNS
        box = (col * ICON_SIZE, row * ICON_SIZE, (col + 1) * ICON_SIZE, (row + 1) * ICON_SIZE)
        if box[2] > image.width or box[3] > image.height:
            return None
        return image.crop(box)
