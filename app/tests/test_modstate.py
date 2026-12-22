from companion.modstate import ModEntry, add_mod, move_mod, read_mods, remove_mod, set_state, write_mods


def test_roundtrip_and_flags():
    s = {"modslist": "900062,893657", "passivemodslist": "", "disabledmodslist": "111", "mods": "true", "passivemods": "false"}
    entries = read_mods(s)
    assert [(e.mod_id, e.state) for e in entries] == [(900062, "enabled"), (893657, "enabled"), (111, "disabled")]
    out = write_mods(set_state(entries, 893657, "passive"))
    assert out == {"modslist": "900062", "passivemodslist": "893657", "disabledmodslist": "111", "mods": "True", "passivemods": "True"}


def test_empty_lists_turn_flags_off():
    out = write_mods([ModEntry(5, "disabled")])
    assert out["mods"] == "False" and out["passivemods"] == "False" and out["passivemodslist"] == ""


def test_normalizes_duplicates_and_cross_list_ids():
    s = {"modslist": " 1, 2 ,1", "passivemodslist": "2,3", "disabledmodslist": "3,4,,", "mods": "true", "passivemods": "true"}
    assert [(e.mod_id, e.state) for e in read_mods(s)] == [(1, "enabled"), (2, "enabled"), (3, "passive"), (4, "disabled")]


def test_add_remove_move():
    e = add_mod(read_mods({"modslist": "1,2"}), 3)
    assert [x.mod_id for x in move_mod(e, 3, 0)] == [3, 1, 2]
    assert [x.mod_id for x in remove_mod(e, 2)] == [1, 3]
    assert add_mod(e, 1) == e


def test_invalid_ids_dropped_and_missing_fields():
    assert read_mods({"modslist": "x,7"}) == [ModEntry(7, "enabled")]
    assert read_mods({}) == []


def test_non_ascii_digits_dropped():
    assert read_mods({"modslist": "\u00b2,\u0661,5"}) == [ModEntry(5, "enabled")]


def test_flags_match_template_enum_keys():
    import json
    from pathlib import Path
    cfg = json.loads((Path(__file__).resolve().parents[2] / "ark-sa-companionconfig.json").read_text())
    enums = {f["FieldName"]: set(f["EnumValues"]) for f in cfg if f["FieldName"] in ("mods", "passivemods")}
    out = write_mods([ModEntry(1, "enabled")])
    assert out["mods"] in enums["mods"] and out["passivemods"] in enums["passivemods"]
