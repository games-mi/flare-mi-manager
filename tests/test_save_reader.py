from pathlib import Path

from flare_manager.core.save_reader import find_heroes, parse_extended_items, parse_stash

SAVES = Path(__file__).parent / "fixtures" / "saves" / "empyrean"


def test_avatar_parsed_read_only():
    heroes = find_heroes(SAVES)
    assert len(heroes) == 1
    hero = heroes[0]
    assert hero.slot == 1
    assert hero.name == "Тест-Герой"
    assert hero.hero_class == "Scout,Ranger"
    assert hero.xp == 123456
    assert hero.spawn_map == "maps/test.txt"
    assert hero.spawn_pos == (7, 8)
    assert "emp_waypoint_1" in hero.campaign_statuses
    carried = [(s.item_id, s.quantity) for s in hero.carried]
    assert carried == [(2, 5), (1, 1), (0, 0)]
    equipped = [(s.item_id, s.quantity) for s in hero.equipped]
    assert equipped == [(1, 1), (0, 0)]


def test_extended_items_parsed(tmp_path):
    path = tmp_path / "extended_items.txt"
    path.write_text(
        "[item]\n"
        "id=2003,453\n"
        "level=3\n"
        "quality=mastite\n"
        "bonus=absorb_max,base:2,item_level:1\n",
        encoding="utf-8",
    )
    items = parse_extended_items(path)
    assert items[2003].base_item_id == 453
    assert items[2003].level == 3
    assert items[2003].quality == "mastite"


def test_stash_parsed():
    stash = parse_stash(SAVES / "stash.txt")
    slots = [(s.item_id, s.quantity) for s in stash.slots() if s.quantity]
    assert slots == [(2, 3), (1, 1), (2003, 2)]
