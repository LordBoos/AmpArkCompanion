import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
import import_wiki as iw  # noqa: E402


def test_item_class_from_blueprint_variants():
    assert iw.class_from_blueprint("\"Blueprint'/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_Stone.PrimalItemResource_Stone'\"") == "PrimalItemResource_Stone_C"
    assert iw.class_from_blueprint('"/Game/ASA/Dinos/Acrocanthosaurus/Saddle/PrimalItemArmor_AcroSaddle.PrimalItemArmor_AcroSaddle"') == "PrimalItemArmor_AcroSaddle_C"
    assert iw.class_from_blueprint("/Game/PrimalEarth/Dinos/Dodo/Dodo_Character_BP.Dodo_Character_BP_C") == "Dodo_Character_BP_C"
    assert iw.class_from_blueprint("") is None


def test_stack_size():
    assert iw.parse_stack("100") == 100
    assert iw.parse_stack("") is None
    assert iw.parse_stack("n/a") is None


def test_build_creatures_filters_mods_vehicles_and_unflagged():
    def row(n, bp, games="ARK: Survival Evolved", mod="", groups=""):
        return {"Name": n, "Blueprint": bp, "InGames": games, "InMod": mod, "Groups": groups}
    rows = [row("Dodo", "/Game/PrimalEarth/Dinos/Dodo/Dodo_Character_BP.Dodo_Character_BP_C"),
            row("Dodo", "/Game/PrimalEarth/Dinos/Dodo/Dodo_Character_BP.Dodo_Character_BP_C", ""),
            row("Modded", "/Game/Mods/X/M.M", "", mod="Some Mod"),
            row("Raft", "/Game/Raft/Raft_BP.Raft_BP_C", groups="Vehicles"),
            row("Zoo", "/Game/ASA/Z.Z", games="ARK: Survival Ascended")]
    assert iw.build_creatures(rows) == [
        {"name": "Dodo", "class_name": "Dodo_Character_BP_C"}, {"name": "Zoo", "class_name": "Z_C"}]


def test_build_items_filters_dedupes_cleans_and_sorts():
    def row(n, bp, cat="Resources", st="100"):
        return {"_pageName": n, "Blueprint": bp, "Category": cat, "stackSize": st}
    bp = "\"Blueprint'/Game/PrimalEarth/{0}.{0}'\"".format
    rows = [row("Wood", bp("PrimalItemResource_Wood")),
            row("wood dup", bp("PrimalItemResource_Wood")),
            row("Advanced Workbench (Primitive Plus)", "/Game/Mods/PrimitivePlusMod/X/PrimalItemStructure_AdvancedWorkbench.PrimalItemStructure_AdvancedWorkbench"),
            row("Glass", "/Game/Mods/PrimitivePlusMod/Y/PrimalItemResource_Glass.PrimalItemResource_Glass"),
            row("No Blueprint", ""),
            row("Anvil", bp("PrimalItemStructure_Anvil"), cat="Structure\u200e", st=""),
            row("Bed", bp("PrimalItemStructure_Bed"), cat="Structures"),
            row("Eatable", bp("PrimalItemConsumable_X"), cat=" Consumable\xa0"),
            row("Odd", bp("PrimalItemMisc_Odd"), cat="")]
    out = iw.build_items(rows)
    assert [i["name"] for i in out] == ["Anvil", "Bed", "Eatable", "Odd", "Wood"]
    assert [i["category"] for i in out] == ["Structures", "Structures", "Consumables", "Other", "Resources"]
    assert out[0]["stack_size"] is None
