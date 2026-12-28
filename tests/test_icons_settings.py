from PIL import Image

from flare_manager.core.icons import IconAtlas
from flare_manager.storage.settings import AppSettings


def _make_atlas(path, colors):
    image = Image.new("RGB", (32 * len(colors), 32))
    for index, color in enumerate(colors):
        for x in range(32):
            for y in range(32):
                image.putpixel((index * 32 + x, y), color)
    image.save(path)
    return path


def test_icon_atlas_sets_and_offsets(tmp_path):
    first = _make_atlas(tmp_path / "a.png", [(255, 0, 0), (0, 255, 0)])
    second = _make_atlas(tmp_path / "b.png", [(0, 0, 255)])
    atlas = IconAtlas([(0, first), (2, second)])
    assert atlas.crop(0).getpixel((5, 5)) == (255, 0, 0, 255)
    assert atlas.crop(1).getpixel((5, 5)) == (0, 255, 0, 255)
    assert atlas.crop(2).getpixel((5, 5)) == (0, 0, 255, 255)
    assert atlas.crop(99) is None


def test_settings_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    AppSettings(mods_dir="/some/mods").save(path)
    loaded = AppSettings.load(path)
    assert loaded.mods_dir == "/some/mods"
    assert loaded.user_data_dir is None
    assert AppSettings.load(tmp_path / "missing.json").mods_dir is None
