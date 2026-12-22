from companion.overrides import (
    STAT_NAMES, CraftingOverride, CraftingResource, NpcReplacement, StackOverride,
    format_line, parse_line, stat_field_name,
)


def test_stack_line_roundtrip():
    o = StackOverride("PrimalItemResource_Stone_C", 1000, True)
    line = format_line(o)
    assert line == 'ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemResource_Stone_C",Quantity=(MaxItemQuantity=1000,bIgnoreMultiplier=true))'
    assert parse_line(line) == o


def test_crafting_line_roundtrip():
    o = CraftingOverride("PrimalItem_WeaponBow_C", [CraftingResource("PrimalItemResource_Wood_C", 10, False), CraftingResource("PrimalItemResource_Fiber_C", 5, True)])
    line = format_line(o)
    assert line == 'ConfigOverrideItemCraftingCosts=(ItemClassString="PrimalItem_WeaponBow_C",BaseCraftingResourceRequirements=((ResourceItemTypeString="PrimalItemResource_Wood_C",BaseResourceRequirement=10.0,bCraftingRequireExactResourceType=false),(ResourceItemTypeString="PrimalItemResource_Fiber_C",BaseResourceRequirement=5.0,bCraftingRequireExactResourceType=true)))'
    assert parse_line(line) == o


def test_npc_line_roundtrip_and_disable():
    assert format_line(NpcReplacement("Dodo_Character_BP_C", "Raptor_Character_BP_C")) == 'NPCReplacements=(FromClassName="Dodo_Character_BP_C",ToClassName="Raptor_Character_BP_C")'
    assert parse_line('NPCReplacements=(FromClassName="Dodo_Character_BP_C",ToClassName="")') == NpcReplacement("Dodo_Character_BP_C", "")


def test_parse_tolerates_spaces_case_and_garbage():
    assert parse_line('  configoverrideitemmaxquantity = ( ItemClassString = "X_C" , Quantity = ( MaxItemQuantity = 5 , bIgnoreMultiplier = False ) )\r') == StackOverride("X_C", 5, False)
    assert parse_line("nesmysl") is None
    assert parse_line("ConfigOverrideItemMaxQuantity=(ItemClassString=\"X_C\")") is None
    assert parse_line("") is None


def test_stat_field_name():
    assert len(STAT_NAMES) == 12 and STAT_NAMES[11] == "Crafting Skill"
    assert stat_field_name("PerLevelStatsMultiplier_Player", 3) == "PerLevelStatsMultiplier_Player[3]"


def _craft(amount: str, extra: str = "") -> str:
    return ('ConfigOverrideItemCraftingCosts=(ItemClassString="A_C",BaseCraftingResourceRequirements='
            f'((ResourceItemTypeString="R_C",BaseResourceRequirement={amount},bCraftingRequireExactResourceType=false){extra}))')


def test_huge_digit_string_returns_none():
    assert parse_line('ConfigOverrideItemMaxQuantity=(ItemClassString="X_C",Quantity=(MaxItemQuantity='
                      + "9" * 5000 + ',bIgnoreMultiplier=true))') is None


def test_crafting_amount_forms():
    for text, val in [("1e-05", 1e-05), (".5", 0.5), ("5.", 5.0)]:
        assert parse_line(_craft(text)) == CraftingOverride("A_C", [CraftingResource("R_C", val, False)])


def test_malformed_resource_entry_returns_none():
    assert parse_line(_craft("abc")) is None
    assert parse_line(_craft("1.0", ',(ResourceItemTypeString="B_C",BaseResourceRequirement=x)')) is None


def test_crafting_amount_roundtrip():
    for amount in (0.5, 1e16, 1e-05):
        o = CraftingOverride("A_C", [CraftingResource("R_C", amount, False)])
        line = format_line(o)
        assert "e" not in line.split("BaseResourceRequirement=")[1].split(",")[0].lower()
        assert parse_line(line) == o


def test_stat_defaults_follow_wiki():
    from companion.overrides import STAT_DEFAULTS, STAT_FIELD_PREFIXES, stat_min
    assert len(STAT_DEFAULTS) == len(STAT_FIELD_PREFIXES) * len(STAT_NAMES) == 72
    expected = {
        "PerLevelStatsMultiplier_DinoTamed[0]": "0.2", "PerLevelStatsMultiplier_DinoTamed[8]": "0.17",
        "PerLevelStatsMultiplier_DinoTamed_Add[0]": "0.14", "PerLevelStatsMultiplier_DinoTamed_Add[8]": "0.14",
        "PerLevelStatsMultiplier_DinoTamed_Affinity[0]": "0.44", "PerLevelStatsMultiplier_DinoTamed_Affinity[8]": "0.44",
        **{f"PlayerBaseStatMultipliers[{i}]": "0" for i in (6, 8, 9, 10, 11)},
    }
    assert {f: v for f, v in STAT_DEFAULTS.items() if v != "1"} == expected
    assert stat_min("PerLevelStatsMultiplier_Player[0]") == "0.01" and stat_min("PlayerBaseStatMultipliers[0]") == "0"
