import pytest

from flare_manager.core.flare_format import FlareParseError, parse_file, parse_text


def test_preamble_and_repeated_keys_last_wins():
    parsed = parse_text(
        "name=Before\n"
        "quality=normal\n"
        "quality=unique\n"
        "\n"
        "[item]\n"
        "id=7\n"
        "bonus=hp,10\n"
        "bonus=mp_regen,5\n"
    )
    pre = parsed.preamble
    assert pre is not None
    assert pre.get("name") == "Before"
    assert pre.get("quality") == "unique"
    assert pre.get_all("quality") == ["normal", "unique"]
    item = parsed.sections_named("item")[0]
    assert item.get_int("id") == 7
    assert item.get_all("bonus") == ["hp,10", "mp_regen,5"]


def test_map_data_continuation_does_not_swallow_next_section():
    parsed = parse_text(
        "[layer]\n"
        "type=background\n"
        "data=\n"
        "1,2,3,\n"
        "4,5,6,\n"
        "\n"
        "[event]\n"
        "type=event\n"
        "tooltip=Exit\n"
    )
    layer = parsed.sections_named("layer")[0]
    data_entry = layer.entries[-1]
    assert data_entry.key == "data"
    assert data_entry.extra == ["1,2,3,", "4,5,6,"]
    assert parsed.sections_named("event")[0].get("tooltip") == "Exit"


def test_include_cycle_is_rejected(tmp_path):
    loop = tmp_path / "loop.txt"
    loop.write_text("INCLUDE loop.txt\n", encoding="utf-8")
    with pytest.raises(FlareParseError):
        parse_file(loop)
