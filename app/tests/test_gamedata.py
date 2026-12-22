from pathlib import Path

import pytest

from companion.gamedata import GameData

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def gd():
    return GameData.load(FIXTURES)


def test_search_by_name_and_class(gd):
    assert gd.search_items("stone")[0].class_name == "PrimalItemResource_Stone_C"
    assert gd.search_items("PrimalItemResource_Sto")[0].name == "Stone"


def test_ranking_exact_then_name_prefix_then_class_prefix_then_substring(gd):
    names = [i.name for i in gd.search_items("stone")]
    assert names == ["Stone", "Stone Hatchet", "Blue Gem"]  # Blue Gem: class substring only
    assert [c.name for c in gd.search_creatures("do")] == ["Dodo", "Dodorex", "Pterañodon"]


def test_search_is_diacritics_and_case_insensitive(gd):
    assert gd.search_creatures("DODO")[0].class_name == "Dodo_Character_BP_C"
    assert gd.search_creatures("pteranodon")[0].name == "Ptera\u00f1odon"


def test_limit_and_empty_query(gd):
    assert len(gd.search_items("r", limit=2)) == 2
    assert gd.search_items("   ") == []


def test_unknown_class_returns_none(gd):
    assert gd.item_by_class("Modded_Thing_C") is None
    assert gd.creature_by_class("Modded_Thing_C") is None


def test_by_class_and_null_stack(gd):
    assert gd.item_by_class("PrimalItemResource_Flint_C").stack_size is None
    assert gd.creature_by_class("Rex_Character_BP_C").name == "Rex"
