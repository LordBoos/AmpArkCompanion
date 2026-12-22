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
