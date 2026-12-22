"""Odvodí AMP šablonu ark-sa-companion z oficiální šablony ark-sa (CubeCoders/AMPTemplates)."""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from additions import MODS_LINK, new_fields  # noqa: E402

COMPANION_APP_CONFIG_ID = "d17783b1-085c-4053-91c7-8599005ea3b5"
SRC, DST = "ark-sa", "ark-sa-companion"
WRAPPER = r'sh \"{{$FullInstanceDir}}companion-prestart.sh\" \"{{$FullInstanceDir}}\" \"{{$FullBaseDir}}\" || exit 1; '
WINE_ANCHOR = "if [[ -x /usr/bin/wine ]]"
# přejmenují se jen názvy souborů šablony, ne cesty ./ark-sa/ v instanci
_RENAME = re.compile(r"ark-sa(?=(?:config|metaconfig|ports|updates)\.json|\.kvp|game\.ini|win-gameusersettings\.ini)")
_JSON_FILES = ["config", "metaconfig", "ports", "updates"]


class TemplateAnchorError(Exception):
    pass


def _dump(data) -> str:
    return json.dumps(data, indent=4, ensure_ascii=False) + "\n"


def _patch_kvp(text: str, companion_url: str) -> str:
    lines = text.split("\n")
    seen = set()
    for n, line in enumerate(lines):
        key, sep, val = line.partition("=")
        if not sep or key.startswith("#"):
            continue
        val = _RENAME.sub(DST, val)
        if key == "Meta.DisplayName":
            val = "ARK: Survival Ascended (Companion)"
        elif key == "Meta.AppConfigId":
            val = COMPANION_APP_CONFIG_ID
        elif key == "Meta.Author":
            val += ", LordBoos"
        elif key == "Meta.URL":
            val = "https://github.com/LordBoos/AmpArkCompanion"
        elif key == "Meta.Description":
            val += " – s mod browserem a overrides (AMP ARK Companion)"
        elif key == "App.LinuxCommandLineArgs":
            if WINE_ANCHOR not in val or "exec /usr/bin/wine" not in val:
                raise TemplateAnchorError(f"App.LinuxCommandLineArgs: chybí '{WINE_ANCHOR}' nebo 'exec /usr/bin/wine'")
            val = val.replace(WINE_ANCHOR, WRAPPER + WINE_ANCHOR, 1)
        else:
            lines[n] = f"{key}={val}"
            continue
        seen.add(key)
        lines[n] = f"{key}={val}"
    for key in ("Meta.DisplayName", "Meta.AppConfigId", "Meta.Author", "Meta.URL", "Meta.Description",
                "App.LinuxCommandLineArgs"):
        if key not in seen:
            raise TemplateAnchorError(f"{key}: v upstream kvp chybí")
    return "\n".join(lines)


def _patch_config(fields: list[dict], companion_url: str) -> list[dict]:
    mods = [f for f in fields if f.get("FieldName") == "modslist"]
    if not mods:
        raise TemplateAnchorError("config.json: chybí pole modslist")
    mods[0]["Description"] += " " + MODS_LINK.format(url=companion_url.rstrip("/"))
    for f in fields:
        # ASA rewrites this key in lowercase on shutdown and AMP merges ini keys case-sensitively,
        # so the upstream spelling gets appended again on every start (duplicate key)
        if f.get("ParamFieldName") == "ServerSettings.UseCharacterTracker":
            f["ParamFieldName"] = "ServerSettings.usecharactertracker"
    return fields + new_fields(companion_url)


def _patch_updates(stages: list[dict], raw_base_url: str) -> list[dict]:
    names = [s.get("UpdateStageName") for s in stages]
    if "Initialise Wine" not in names:
        raise TemplateAnchorError("updates.json: chybí stage 'Initialise Wine'")
    stage = {
        "UpdateStageName": "Companion Prestart Download", "UpdateSourcePlatform": "All",
        "UpdateSource": "FetchURL", "UpdateSourceData": raw_base_url.rstrip("/") + "/template/companion-prestart.sh",
        "UpdateSourceArgs": "companion-prestart.sh", "UpdateSourceTarget": "{{$FullInstanceDir}}",
        "OverwriteExistingFiles": True, "SkipOnFailure": False,
    }
    stages = list(stages)
    stages.insert(names.index("Initialise Wine"), stage)
    return stages


def generate(upstream_dir: Path, out_dir: Path, companion_url: str, raw_base_url: str) -> None:
    upstream_dir, out_dir = Path(upstream_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    kvp = _patch_kvp((upstream_dir / f"{SRC}.kvp").read_text(encoding="utf-8"), companion_url)
    outputs = {f"{DST}.kvp": kvp}
    for kind in _JSON_FILES:
        data = json.loads((upstream_dir / f"{SRC}{kind}.json").read_text(encoding="utf-8"))
        if kind == "config":
            data = _patch_config(data, companion_url)
        elif kind == "updates":
            data = _patch_updates(data, raw_base_url)
        outputs[f"{DST}{kind}.json"] = _RENAME.sub(DST, _dump(data))
    for name, text in outputs.items():
        (out_dir / name).write_text(text, encoding="utf-8")
    for ini in ("game.ini", "win-gameusersettings.ini"):
        shutil.copyfile(upstream_dir / f"{SRC}{ini}", out_dir / f"{DST}{ini}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--upstream", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--companion-url", required=True)
    p.add_argument("--raw-base", required=True)
    a = p.parse_args()
    generate(a.upstream, a.out, a.companion_url, a.raw_base)


if __name__ == "__main__":
    main()
