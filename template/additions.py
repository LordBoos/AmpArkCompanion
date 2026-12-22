"""Nová pole config.json šablony ark-sa-companion (jediný zdroj konstant je app/companion)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from companion.modsettings import FIELD_GAME, FIELD_GUS  # noqa: E402
from companion.modstate import FIELD_DISABLED  # noqa: E402
from companion.overrides import STAT_DEFAULTS, STAT_FIELD_PREFIXES, STAT_NAMES, stat_field_name, stat_min  # noqa: E402

CATEGORY = "ARK SA:stadia_controller"
SUBCATEGORY = "Companion:extension:9"
GAME_SECTION = "/Script/ShooterGame.ShooterGameMode."

_STAT_TITLES = ["Hráč – základ", "Za level – hráč", "Za level – divoký dino", "Za level – ochočený dino",
                "Za level – ochočený přídavek", "Za level – ochočený afinita"]

# (FieldName, DisplayName, cesta listfile relativní k instanci, popis)
_LISTS = [
    ("stacks", "Overrides – velikost stacků", "./companion/stacks.txt", "Přepsání velikosti stacků položek (ConfigOverrideItemMaxQuantity)."),
    ("crafting", "Overrides – ceny craftingu", "./companion/crafting.txt", "Přepsání ceny craftingu (ConfigOverrideItemCraftingCosts)."),
    ("npc", "Overrides – náhrady tvorů", "./companion/npc.txt", "Náhrady spawnovaných tvorů (NPCReplacements)."),
    (FIELD_GUS, "Nastavení módů – GameUserSettings.ini", "./companion/modsettings-gus.txt", "Sekce módů pro GameUserSettings.ini."),
    (FIELD_GAME, "Nastavení módů – Game.ini", "./companion/modsettings-game.txt", "Sekce módů pro Game.ini."),
]

_OVERRIDES_LINK = "[✏️ Otevřít editor overrides]({url}/#/overrides)"
MODS_LINK = "[🔎 Otevřít mod browser]({url}/#/mods)"


def new_fields(companion_url: str) -> list[dict]:
    url = companion_url.rstrip("/")
    ov, mods = _OVERRIDES_LINK.format(url=url), MODS_LINK.format(url=url)
    fields = []
    for prefix, title in zip(STAT_FIELD_PREFIXES, _STAT_TITLES):
        for i, stat in enumerate(STAT_NAMES):
            name = stat_field_name(prefix, i)
            default = STAT_DEFAULTS[name]
            fields.append({
                "DisplayName": f"{title}: {stat}", "Category": CATEGORY, "Subcategory": SUBCATEGORY,
                "Description": f"Násobič {name}. Výchozí: {default}. {ov}",
                "Keywords": f"{prefix},{stat},{name}".lower().replace(" ", ""),
                "FieldName": name, "InputType": "number", "ParamFieldName": GAME_SECTION + name,
                "ConfigTarget": "Game", "DefaultValue": default, "Placeholder": default,
                "MinValue": stat_min(name), "EnumValues": {},
            })
    for name, title, path, desc in _LISTS:
        link = mods if name.startswith("modsettings") else ov
        fields.append({
            "DisplayName": title, "Category": CATEGORY, "Subcategory": SUBCATEGORY,
            "Description": f"{desc} {link}", "Keywords": f"companion,{name}",
            "FieldName": name, "InputType": "list", "ParamFieldName": name, "DefaultValue": "",
            "Special": f"listfile:{path}", "EnumValues": {},
        })
    fields.append({
        "DisplayName": "Vypnuté módy", "Category": CATEGORY, "Subcategory": SUBCATEGORY,
        "Description": f"Seznam ID módů, které jsou vypnuté (nenačítají se, ale zůstávají v seznamu). {mods}",
        "Keywords": "mods,disabled,vypnute", "FieldName": FIELD_DISABLED, "InputType": "text",
        "ParamFieldName": FIELD_DISABLED, "DefaultValue": "", "Placeholder": "900062,893657", "EnumValues": {},
    })
    return fields
