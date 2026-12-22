import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "template"))
from generate import COMPANION_APP_CONFIG_ID, TemplateAnchorError, generate  # noqa: E402

UPSTREAM_APP_CONFIG_ID = "218120ac-08ee-466e-9f60-5ba605436e11"


@pytest.fixture(scope="session")
def upstream(tmp_path_factory):
    for cand in (os.environ.get("AMPTEMPLATES_DIR"), "/tmp/AMPTemplates"):
        if cand and (Path(cand) / "ark-sa.kvp").exists():
            return Path(cand)
    dest = tmp_path_factory.mktemp("amp") / "AMPTemplates"
    r = subprocess.run(["git", "clone", "--depth", "1", "https://github.com/CubeCoders/AMPTemplates", str(dest)],
                       capture_output=True)
    if r.returncode:
        pytest.skip("upstream AMPTemplates není dostupný")
    return dest


class Out:
    def __init__(self, d: Path):
        self.d = d

    def kvp(self):
        return dict(l.split("=", 1) for l in (self.d / "ark-sa-companion.kvp").read_text().split("\n")
                    if "=" in l and not l.startswith("#"))

    def config(self):
        return json.loads((self.d / "ark-sa-companionconfig.json").read_text())

    def updates(self):
        return json.loads((self.d / "ark-sa-companionupdates.json").read_text())


@pytest.fixture
def generated(upstream, tmp_path):
    generate(upstream, tmp_path, "http://x:8090", "https://raw/main")
    return Out(tmp_path)


@pytest.fixture
def upstream_copy(upstream, tmp_path):
    d = tmp_path / "up"
    shutil.copytree(upstream, d, ignore=shutil.ignore_patterns(".git"))
    return d


def test_generated_template_is_consistent(generated, upstream):
    kvp = generated.kvp()
    assert kvp["Meta.ConfigManifest"] == "ark-sa-companionconfig.json"
    assert kvp["Meta.MetaConfigManifest"] == "ark-sa-companionmetaconfig.json"
    assert kvp["Meta.ConfigRoot"] == "ark-sa-companion.kvp"
    assert kvp["App.Ports"] == "@IncludeJson[ark-sa-companionports.json]"
    assert kvp["App.RootDir"] == "./ark-sa/"
    assert kvp["Meta.AppConfigId"] == COMPANION_APP_CONFIG_ID != UPSTREAM_APP_CONFIG_ID
    assert "companion-prestart.sh" in kvp["App.LinuxCommandLineArgs"]
    fields = {f["FieldName"]: f for f in generated.config()}
    assert "PerLevelStatsMultiplier_DinoTamed_Affinity[11]" in fields
    assert fields["stacks"]["Special"] == "listfile:./companion/stacks.txt"
    assert fields["disabledmodslist"]["ParamFieldName"] == "disabledmodslist"
    assert "#/mods" in fields["modslist"]["Description"]
    assert fields["UseCharacterTracker"]["ParamFieldName"] == "ServerSettings.usecharactertracker"  # ASA's casing
    n = len(json.loads((upstream / "ark-saconfig.json").read_text()))
    assert len(generated.config()) == n + 72 + 6
    assert (generated.d / "ark-sa-companiongame.ini").exists()
    assert (generated.d / "ark-sa-companionwin-gameusersettings.ini").exists()


def test_stat_fields_use_game_defaults(generated):
    fields = {f["FieldName"]: f for f in generated.config()}
    tamed = fields["PerLevelStatsMultiplier_DinoTamed[0]"]
    assert tamed["DefaultValue"] == tamed["Placeholder"] == "0.2" and "Výchozí: 0.2" in tamed["Description"]
    assert tamed["MinValue"] == "0.01"
    assert fields["PerLevelStatsMultiplier_DinoTamed[8]"]["DefaultValue"] == "0.17"
    assert fields["PerLevelStatsMultiplier_DinoTamed_Add[0]"]["DefaultValue"] == "0.14"
    assert fields["PerLevelStatsMultiplier_DinoTamed_Affinity[8]"]["DefaultValue"] == "0.44"
    assert fields["PerLevelStatsMultiplier_Player[0]"]["DefaultValue"] == "1"
    base = fields["PlayerBaseStatMultipliers[8]"]
    assert base["DefaultValue"] == "1" and base["MinValue"] == "0"
    assert not any("1 = výchozí" in f.get("Description", "") for f in fields.values())


def test_prestart_stage_before_wine(generated):
    names = [s["UpdateStageName"] for s in generated.updates()]
    assert names.index("Companion Prestart Download") < names.index("Initialise Wine")


def test_idempotent(upstream, tmp_path):
    for n in "ab":
        generate(upstream, tmp_path / n, "http://x", "http://y")
    for f in (tmp_path / "a").iterdir():
        assert f.read_bytes() == (tmp_path / "b" / f.name).read_bytes()


def test_missing_anchor_fails_loudly(upstream_copy, tmp_path):
    kvp = upstream_copy / "ark-sa.kvp"
    lines = [("App.LinuxCommandLineArgs=-c \"exec something-else\"" if l.startswith("App.LinuxCommandLineArgs=") else l)
             for l in kvp.read_text().split("\n")]
    kvp.write_text("\n".join(lines))
    with pytest.raises(TemplateAnchorError, match="LinuxCommandLineArgs"):
        generate(upstream_copy, tmp_path / "o", "http://x", "http://y")


def test_repository_manifest():
    # bez manifest.json ADS repo naklonuje, ale šablonu do katalogu nezařadí
    m = json.loads((Path(__file__).resolve().parents[2] / "manifest.json").read_text())
    assert m["repotype"] == "AppTemplates" and m["id"] != "ec280171-c67b-4cf8-923f-dc27fea91ee1"
