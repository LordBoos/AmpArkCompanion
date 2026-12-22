import subprocess
from pathlib import Path

SCRIPT = str(Path(__file__).resolve().parents[2] / "template" / "companion-prestart.sh")
CFG = "ShooterGame/Saved/Config/WindowsServer"


def setup(tmp_path, game_ini=None, gus_ini=None, stacks=(), crafting=(), npc=(),
          modsettings_gus=(), modsettings_game=()):
    inst, base = tmp_path / "inst", tmp_path / "base"
    (inst / "companion").mkdir(parents=True)
    for name, lines in [("stacks", stacks), ("crafting", crafting), ("npc", npc),
                        ("modsettings-gus", modsettings_gus), ("modsettings-game", modsettings_game)]:
        if lines:
            (inst / "companion" / f"{name}.txt").write_text("\n".join(lines) + "\n")
    for name, text in [("Game.ini", game_ini), ("GameUserSettings.ini", gus_ini)]:
        if text is not None:
            (base / CFG).mkdir(parents=True, exist_ok=True)
            (base / CFG / name).write_bytes(text.encode())
    return inst, base


def run(inst, base):
    return subprocess.run(["sh", SCRIPT, str(inst), str(base)], capture_output=True, text=True)


def read_game_ini(base):
    return (base / CFG / "Game.ini").read_text()


def read_gus_ini(base):
    return (base / CFG / "GameUserSettings.ini").read_text()


def test_merges_overrides_idempotently(tmp_path):
    inst, base = setup(tmp_path, game_ini="[/Script/ShooterGame.ShooterGameMode]\nbDisableFriendlyFire=False\nNPCReplacements=(FromClassName=\"Old_C\",ToClassName=\"\")\n[Other]\nX=1\n",
                       stacks=['ConfigOverrideItemMaxQuantity=(ItemClassString="A_C",Quantity=(MaxItemQuantity=5,bIgnoreMultiplier=true))'])
    run(inst, base); run(inst, base)
    text = read_game_ini(base)
    assert text.count("ConfigOverrideItemMaxQuantity") == 1
    assert "Old_C" not in text and "bDisableFriendlyFire=False" in text and "[Other]\nX=1" in text
    assert text.index("ConfigOverrideItemMaxQuantity") < text.index("[Other]")


def test_creates_missing_file_and_section(tmp_path):
    inst, base = setup(tmp_path, game_ini=None, npc=['NPCReplacements=(FromClassName="Dodo_Character_BP_C",ToClassName="")'])
    assert run(inst, base).returncode == 0
    assert read_game_ini(base).startswith("[/Script/ShooterGame.ShooterGameMode]\nNPCReplacements=")


def test_appends_section_to_file_without_it(tmp_path):
    inst, base = setup(tmp_path, game_ini="[Other]\nX=1\n", npc=["NPCReplacements=(a)"])
    run(inst, base)
    assert read_game_ini(base) == "[Other]\nX=1\n[/Script/ShooterGame.ShooterGameMode]\nNPCReplacements=(a)\n"


def test_order_case_and_other_sections_untouched(tmp_path):
    inst, base = setup(tmp_path, game_ini="[/script/shootergame.shootergamemode]\nconfigoverrideitemmaxquantity =(x)\nK=1\n[Other]\nNPCReplacements=keep\n",
                       stacks=["ConfigOverrideItemMaxQuantity=(s)"], crafting=["ConfigOverrideItemCraftingCosts=(c)"], npc=["NPCReplacements=(n)"])
    run(inst, base)
    assert read_game_ini(base) == ("[/script/shootergame.shootergamemode]\nK=1\nConfigOverrideItemMaxQuantity=(s)\n"
                                   "ConfigOverrideItemCraftingCosts=(c)\nNPCReplacements=(n)\n[Other]\nNPCReplacements=keep\n")


def test_mod_settings_replace_only_own_sections(tmp_path):
    inst, base = setup(tmp_path, gus_ini="[ServerSettings]\nA=1\n[MyMod]\nOld=1\n", modsettings_gus=["[MyMod]", "New=2"])
    run(inst, base)
    assert read_gus_ini(base) == "[ServerSettings]\nA=1\n[MyMod]\nNew=2\n"


def test_mod_settings_append_case_insensitive_and_duplicates(tmp_path):
    inst, base = setup(tmp_path, gus_ini="[mymod]\nOld=1\n[B]\nb=1\n[MYMOD]\nOld=2\n",
                       modsettings_gus=["[MyMod]", "New=2", "[Fresh]", "F=1"])
    run(inst, base)
    assert read_gus_ini(base) == "[MyMod]\nNew=2\n[B]\nb=1\n[Fresh]\nF=1\n"


def test_empty_inputs_ok(tmp_path):
    inst, base = setup(tmp_path, gus_ini="[A]\nx=1\n")
    r = run(inst, base)
    assert r.returncode == 0
    assert read_gus_ini(base) == "[A]\nx=1\n"


def test_crlf_inputs_normalized(tmp_path):
    inst, base = setup(tmp_path, game_ini="[/Script/ShooterGame.ShooterGameMode]\r\nX=1\r\n", stacks=["ConfigOverrideItemMaxQuantity=(ItemClassString=\"A_C\",Quantity=(MaxItemQuantity=5,bIgnoreMultiplier=false))\r"])
    run(inst, base)
    assert "\r" not in read_game_ini(base)


def test_write_failure_exits_nonzero(tmp_path):
    inst, base = setup(tmp_path, npc=["NPCReplacements=(a)"])
    (base).write_text("not a dir")  # base_dir je soubor, adresář ini nejde vytvořit
    r = run(inst, base)
    assert r.returncode != 0 and r.stderr


def test_empty_listfiles_still_strip_stale_overrides(tmp_path):
    inst, base = setup(tmp_path, game_ini="[/Script/ShooterGame.ShooterGameMode]\nNPCReplacements=(old)\nK=1\n")
    run(inst, base)
    assert read_game_ini(base) == "[/Script/ShooterGame.ShooterGameMode]\nK=1\n"


def test_ignores_non_override_lines_and_stays_stable(tmp_path):
    inst, base = setup(tmp_path, game_ini="[/Script/ShooterGame.ShooterGameMode]\nK=1\n[Other]\nX=1\n",
                       stacks=["ConfigOverideItemMaxQuantity=(typo)", "[Oops]", "ConfigOverrideItemMaxQuantity=(s)"],
                       npc=["npcreplacements = (n)"])
    run(inst, base)
    first = read_game_ini(base)
    run(inst, base); run(inst, base)
    assert read_game_ini(base) == first == ("[/Script/ShooterGame.ShooterGameMode]\nK=1\nConfigOverrideItemMaxQuantity=(s)\n"
                                            "npcreplacements = (n)\n[Other]\nX=1\n")


def test_removed_mod_section_disappears_foreign_stays(tmp_path):
    inst, base = setup(tmp_path, gus_ini="[ServerSettings]\nA=1\n[Foreign]\nF=1\n",
                       modsettings_gus=["[ModA]", "a=1", "[ModB]", "b=1"])
    run(inst, base)
    assert read_gus_ini(base) == "[ServerSettings]\nA=1\n[Foreign]\nF=1\n[ModA]\na=1\n[ModB]\nb=1\n"
    (inst / "companion" / "modsettings-gus.txt").write_text("[ModB]\nb=2\n")
    run(inst, base)
    assert read_gus_ini(base) == "[ServerSettings]\nA=1\n[Foreign]\nF=1\n[ModB]\nb=2\n"
    (inst / "companion" / "modsettings-gus.txt").write_text("")
    run(inst, base)
    assert read_gus_ini(base) == "[ServerSettings]\nA=1\n[Foreign]\nF=1\n"


def test_mod_settings_skip_amp_managed_sections(tmp_path):
    inst, base = setup(tmp_path, gus_ini="[ServerSettings]\nA=1\n[SessionSettings]\nSessionName=X\n",
                       modsettings_gus=["[serversettings]", "A=999", "[MessageOfTheDay]", "Message=x", "[Mod]", "m=1"])
    run(inst, base)
    assert read_gus_ini(base) == "[ServerSettings]\nA=1\n[SessionSettings]\nSessionName=X\n[Mod]\nm=1\n"
    assert (inst / "companion" / ".merged-gus").read_text() == "Mod\n"
    (inst / "companion" / "modsettings-gus.txt").write_text("")
    run(inst, base)
    assert read_gus_ini(base) == "[ServerSettings]\nA=1\n[SessionSettings]\nSessionName=X\n"


def test_keeps_file_permissions(tmp_path):
    inst, base = setup(tmp_path, game_ini="[A]\nx=1\n", gus_ini="[B]\ny=1\n", npc=["NPCReplacements=(a)"],
                       modsettings_gus=["[M]", "m=1"])
    (base / CFG / "Game.ini").chmod(0o640)
    (base / CFG / "GameUserSettings.ini").chmod(0o644)
    assert run(inst, base).returncode == 0
    assert (base / CFG / "Game.ini").stat().st_mode & 0o777 == 0o640
    assert (base / CFG / "GameUserSettings.ini").stat().st_mode & 0o777 == 0o644
    inst2, base2 = setup(tmp_path / "new", npc=["NPCReplacements=(a)"])
    assert run(inst2, base2).returncode == 0
    assert (base2 / CFG / "Game.ini").stat().st_mode & 0o777 == 0o644
    assert not [p for p in (base / CFG).iterdir() if ".ini." in p.name]  # žádné dočasné soubory
