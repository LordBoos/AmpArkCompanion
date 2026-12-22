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
