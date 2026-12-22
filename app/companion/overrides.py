"""Generování a parsování řádků Game.ini (sekce ShooterGameMode) a názvy statistik."""
import math
import re
from dataclasses import dataclass
from decimal import Decimal

STAT_NAMES = ["Health", "Stamina", "Torpidity", "Oxygen", "Food", "Water", "Temperature",
              "Weight", "Melee", "Speed", "Fortitude", "Crafting Skill"]

STAT_FIELD_PREFIXES = ["PlayerBaseStatMultipliers", "PerLevelStatsMultiplier_Player",
                       "PerLevelStatsMultiplier_DinoWild", "PerLevelStatsMultiplier_DinoTamed",
                       "PerLevelStatsMultiplier_DinoTamed_Add", "PerLevelStatsMultiplier_DinoTamed_Affinity"]


def stat_field_name(prefix: str, index: int) -> str:
    return f"{prefix}[{index}]"


# Výchozí hodnoty hry podle ark.wiki.gg (Server configuration: PlayerBaseStatMultipliers, PerLevelStatsMultiplier);
# jediný zdroj pravdy pro šablonu (DefaultValue) i API. Co tu není uvedeno, je 1.
# PlayerBaseStatMultipliers zůstává všude 1 (neutrální násobič; wiki u ASA neuvádí jistou hodnotu).
_DEFAULT_EXCEPTIONS = {
    "PerLevelStatsMultiplier_DinoTamed": {0: "0.2", 8: "0.17"},
    "PerLevelStatsMultiplier_DinoTamed_Add": {0: "0.14", 8: "0.14"},
    "PerLevelStatsMultiplier_DinoTamed_Affinity": {0: "0.44", 8: "0.44"},
}
STAT_DEFAULTS: dict[str, str] = {
    stat_field_name(p, i): _DEFAULT_EXCEPTIONS.get(p, {}).get(i, "1")
    for p in STAT_FIELD_PREFIXES for i in range(len(STAT_NAMES))}
# hra bere 0 u násobičů za level jako 1.0 (wiki), proto minimum 0.01
PER_LEVEL_MIN = "0.01"


def stat_min(field: str) -> str:
    return PER_LEVEL_MIN if field.startswith("PerLevelStatsMultiplier_") else "0"


@dataclass
class StackOverride:
    item_class: str
    max_quantity: int
    ignore_multiplier: bool


@dataclass
class CraftingResource:
    resource_class: str
    amount: float
    exact_type: bool


@dataclass
class CraftingOverride:
    item_class: str
    resources: list[CraftingResource]


@dataclass
class NpcReplacement:
    from_class: str
    to_class: str  # prázdný = vypnout spawn


def _b(v: bool) -> str:
    return "true" if v else "false"


def _num(v: float) -> str:
    # pevná desetinná notace (bez exponentu), minimálně jedno desetinné místo
    t = format(Decimal(repr(float(v))), "f")
    return t if "." in t else t + ".0"


def format_line(o) -> str:
    if isinstance(o, StackOverride):
        return (f'ConfigOverrideItemMaxQuantity=(ItemClassString="{o.item_class}",'
                f'Quantity=(MaxItemQuantity={o.max_quantity},bIgnoreMultiplier={_b(o.ignore_multiplier)}))')
    if isinstance(o, CraftingOverride):
        res = ",".join(f'(ResourceItemTypeString="{r.resource_class}",BaseResourceRequirement={_num(r.amount)},'
                       f'bCraftingRequireExactResourceType={_b(r.exact_type)})' for r in o.resources)
        return f'ConfigOverrideItemCraftingCosts=(ItemClassString="{o.item_class}",BaseCraftingResourceRequirements=({res}))'
    if isinstance(o, NpcReplacement):
        return f'NPCReplacements=(FromClassName="{o.from_class}",ToClassName="{o.to_class}")'
    raise TypeError(f"Neznámý typ override: {type(o).__name__}")


# Regexy tolerují mezery kolem = , ( ) a velikost písmen klíčů; hodnoty v uvozovkách zůstávají beze změny.
_S = r"\s*"
_STACK = re.compile(
    rf'^{_S}ConfigOverrideItemMaxQuantity{_S}={_S}\({_S}ItemClassString{_S}={_S}"([^"]*)"{_S},{_S}'
    rf'Quantity{_S}={_S}\({_S}MaxItemQuantity{_S}={_S}(\d{{1,10}}){_S},{_S}bIgnoreMultiplier{_S}={_S}(true|false){_S}\){_S}\){_S}$', re.I)
_CRAFT = re.compile(
    rf'^{_S}ConfigOverrideItemCraftingCosts{_S}={_S}\({_S}ItemClassString{_S}={_S}"([^"]*)"{_S},{_S}'
    rf'BaseCraftingResourceRequirements{_S}={_S}\((.*)\){_S}\){_S}$', re.I)
_RES = re.compile(
    rf'\({_S}ResourceItemTypeString{_S}={_S}"([^"]*)"{_S},{_S}BaseResourceRequirement{_S}={_S}([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?){_S},{_S}'
    rf'bCraftingRequireExactResourceType{_S}={_S}(true|false){_S}\)', re.I)
_RESLIST = re.compile(rf'{_RES.pattern}(?:{_S},{_S}{_RES.pattern})*', re.I)
_NPC = re.compile(
    rf'^{_S}NPCReplacements{_S}={_S}\({_S}FromClassName{_S}={_S}"([^"]*)"{_S},{_S}ToClassName{_S}={_S}"([^"]*)"{_S}\){_S}$', re.I)


def parse_line(line: str) -> StackOverride | CraftingOverride | NpcReplacement | None:
    if m := _STACK.match(line):
        return StackOverride(m[1], int(m[2]), m[3].lower() == "true")
    if m := _CRAFT.match(line):
        body = m[2].strip()
        if body and not _RESLIST.fullmatch(body):
            return None  # poškozený záznam nesmí tiše zahodit zdroje
        res = [CraftingResource(r[0], float(r[1]), r[2].lower() == "true") for r in _RES.findall(body)]
        return CraftingOverride(m[1], res) if all(math.isfinite(r.amount) for r in res) else None
    if m := _NPC.match(line):
        return NpcReplacement(m[1], m[2])
    return None
