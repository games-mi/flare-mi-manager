from pathlib import Path

import pytest

from flare_manager.core.catalog import load_items, load_maps
from flare_manager.core.mod_stack import ModLayer, ModStack, ModStackError
from flare_manager.core.paths import GamePaths, build_mod_stack
from flare_manager.core.po import parse_po_file

FIXTURES = Path(__file__).parent / "fixtures" / "mini_stack"
MODS = FIXTURES / "mods"


@pytest.fixture()
def stack() -> ModStack:
    paths = GamePaths(
        mods_dir=MODS,
        user_data_dir=FIXTURES / "data",
        user_config_dir=FIXTURES / "config/flare",
    )
    return build_mod_stack(paths)


def test_stack_order_includes_default_then_mods_txt(stack):
    assert stack.names == ["default", "fantasycore", "empyrean_campaign"]


def test_higher_layer_shadows_same_relative_path(stack):
    resolved = stack.resolve("items/qualities.txt")
    assert resolved is not None
    assert resolved.layer.name == "empyrean_campaign"
    assert "campaign override" in resolved.path.read_text(encoding="utf-8")


def test_campaign_item_wins_over_base_and_base_only_item_is_inherited(stack):
    items = {item.item_id: item for item in load_items(stack)}
    sword = items[1]
    # Campaign's own base/sword.txt shadows fantasycore's.
    assert ("dmg_melee_min", "99") in sword.bonuses
    assert ("abs", "1") not in sword.bonuses
    assert sword.icon == 11
    assert sword.quality == "unique"  # last quality= assignment wins
    # Gem definition exists only in fantasycore, still included via layering.
    gem = items[2]
    assert ("currency_find", "5") in gem.bonuses


def test_map_events_and_intermap_parsed(stack):
    maps = {m.rel_path: m for m in load_maps(stack)}
    test_map = maps["maps/test.txt"]
    assert test_map.title == "Test Map"
    assert (test_map.width, test_map.height) == (4, 3)
    by_tooltip = {e.tooltip: e for e in test_map.events}
    assert by_tooltip["Other Place"].intermap_rel == "maps/other.txt"
    assert by_tooltip["Other Place"].intermap_pos == (5, 6)
    assert by_tooltip["Other Place"].requires_status == ["emp_waypoint_1"]
    assert by_tooltip["Chest"].loot_rel == "loot/chest.txt"
    assert test_map.enemy_fields  # [enemy] section captured


def test_ukrainian_translation_from_top_layer(stack):
    resolved = stack.resolve("languages/data.uk.po")
    assert resolved is not None
    assert resolved.layer.name == "empyrean_campaign"
    translations = parse_po_file(resolved.path)
    assert translations["Sword"] == "Меч"
    assert translations["Gold"] == "Золото"


def test_missing_required_mod_is_rejected():
    campaign_only = ModStack([ModLayer("empyrean_campaign", MODS / "empyrean_campaign")])
    with pytest.raises(ModStackError, match="fantasycore"):
        campaign_only.validate_requires()
