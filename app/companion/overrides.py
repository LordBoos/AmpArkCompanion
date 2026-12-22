"""Generování a parsování řádků Game.ini (sekce ShooterGameMode) a názvy statistik."""
import re
from dataclasses import dataclass

STAT_NAMES = ["Health", "Stamina", "Torpidity", "Oxygen", "Food", "Water", "Temperature",
              "Weight", "Melee", "Speed", "Fortitude", "Crafting Skill"]

STAT_FIELD_PREFIXES = ["PlayerBaseStatMultipliers", "PerLevelStatsMultiplier_Player",
                       "PerLevelStatsMultiplier_DinoWild", "PerLevelStatsMultiplier_DinoTamed",
                       "PerLevelStatsMultiplier_DinoTamed_Add", "PerLevelStatsMultiplier_DinoTamed_Affinity"]


def stat_field_name(prefix: str, index: int) -> str:
    return f"{prefix}[{index}]"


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


def format_line(o) -> str:
    if isinstance(o, StackOverride):
        return (f'ConfigOverrideItemMaxQuantity=(ItemClassString="{o.item_class}",'
                f'Quantity=(MaxItemQuantity={o.max_quantity},bIgnoreMultiplier={_b(o.ignore_multiplier)}))')
    if isinstance(o, CraftingOverride):
        res = ",".join(f'(ResourceItemTypeString="{r.resource_class}",BaseResourceRequirement={float(r.amount)!r},'
                       f'bCraftingRequireExactResourceType={_b(r.exact_type)})' for r in o.resources)
        return f'ConfigOverrideItemCraftingCosts=(ItemClassString="{o.item_class}",BaseCraftingResourceRequirements=({res}))'
    if isinstance(o, NpcReplacement):
        return f'NPCReplacements=(FromClassName="{o.from_class}",ToClassName="{o.to_class}")'
    raise TypeError(f"Neznámý typ override: {type(o).__name__}")


# Regexy tolerují mezery kolem = , ( ) a velikost písmen klíčů; hodnoty v uvozovkách zůstávají beze změny.
_S = r"\s*"
_STACK = re.compile(
    rf'^{_S}ConfigOverrideItemMaxQuantity{_S}={_S}\({_S}ItemClassString{_S}={_S}"([^"]*)"{_S},{_S}'
    rf'Quantity{_S}={_S}\({_S}MaxItemQuantity{_S}={_S}(\d+){_S},{_S}bIgnoreMultiplier{_S}={_S}(true|false){_S}\){_S}\){_S}$', re.I)
_CRAFT = re.compile(
    rf'^{_S}ConfigOverrideItemCraftingCosts{_S}={_S}\({_S}ItemClassString{_S}={_S}"([^"]*)"{_S},{_S}'
    rf'BaseCraftingResourceRequirements{_S}={_S}\((.*)\){_S}\){_S}$', re.I)
_RES = re.compile(
    rf'\({_S}ResourceItemTypeString{_S}={_S}"([^"]*)"{_S},{_S}BaseResourceRequirement{_S}={_S}(-?\d+(?:\.\d+)?){_S},{_S}'
    rf'bCraftingRequireExactResourceType{_S}={_S}(true|false){_S}\)', re.I)
_NPC = re.compile(
    rf'^{_S}NPCReplacements{_S}={_S}\({_S}FromClassName{_S}={_S}"([^"]*)"{_S},{_S}ToClassName{_S}={_S}"([^"]*)"{_S}\){_S}$', re.I)


def parse_line(line: str) -> StackOverride | CraftingOverride | NpcReplacement | None:
    if m := _STACK.match(line):
        return StackOverride(m[1], int(m[2]), m[3].lower() == "true")
    if m := _CRAFT.match(line):
        return CraftingOverride(m[1], [CraftingResource(r[0], float(r[1]), r[2].lower() == "true")
                                       for r in _RES.findall(m[2])])
    if m := _NPC.match(line):
        return NpcReplacement(m[1], m[2])
    return None
