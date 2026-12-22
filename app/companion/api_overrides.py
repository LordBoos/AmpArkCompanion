"""Převod mezi poli AMP šablony a JSON tvarem overrides (bez I/O)."""
import math
import re
from dataclasses import asdict

from .overrides import (STAT_DEFAULTS, STAT_FIELD_PREFIXES, STAT_NAMES, CraftingOverride, CraftingResource, NpcReplacement,
                        StackOverride, format_line, parse_line, stat_field_name)

_CLASS = re.compile(r"[A-Za-z0-9_./-]+")  # nic jiného nesmí do ini (zalomení = injekce sekce)
_NUM = re.compile(r"[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?")
LIST_FIELDS = {"stacks": StackOverride, "crafting": CraftingOverride, "npc": NpcReplacement}
STAT_FIELDS = [stat_field_name(p, i) for p in STAT_FIELD_PREFIXES for i in range(len(STAT_NAMES))]
ALL_FIELDS = [*LIST_FIELDS, *STAT_FIELDS]


def _lines(text: str) -> list[str]:
    return [l.strip() for l in (text or "").replace("\r", "").split("\n") if l.strip()]


def to_body(settings: dict[str, str]) -> dict:
    body: dict = {"stacks": [], "crafting": [], "npc": [], "unparsed": []}
    for name, cls in LIST_FIELDS.items():
        for line in _lines(settings.get(name, "")):
            o = parse_line(line)
            if isinstance(o, cls):
                body[name].append(asdict(o))
            else:  # nerozpoznané, nebo patří do jiného pole
                body["unparsed"].append(line)
    # jen hodnoty odlišné od výchozí; výchozí zobrazí UI jako nápovědu
    body["stats"] = {f: v for f in STAT_FIELDS if not _same(v := settings.get(f, "").strip(), STAT_DEFAULTS[f])}
    body["stat_defaults"] = STAT_DEFAULTS
    return body


def _same(value: str, default: str) -> bool:
    """Prázdná hodnota = výchozí; čísla se porovnávají numericky ("1.0" == "1")."""
    if not value:
        return True
    try:
        return float(value) == float(default)
    except ValueError:
        return False


def _build(name: str, n: int, item):
    label = f"{name}, položka {n}"
    try:
        if not isinstance(item, dict):
            raise TypeError("není objekt")
        if name == "crafting":
            res = item.get("resources")
            if not isinstance(res, list):
                raise TypeError("chybí resources")
            o = CraftingOverride(item["item_class"], [CraftingResource(**r) for r in res])
        else:
            o = LIST_FIELDS[name](**item)
        _typecheck(o)
        line = format_line(o)
    except (TypeError, KeyError, ValueError) as e:
        raise ValueError(f"Neplatná položka ({label}): {e}") from e
    if type(parse_line(line)) is not type(o):  # např. uvozovka uvnitř názvu třídy
        raise ValueError(f"Neplatná položka ({label}): hodnotu nelze zapsat do Game.ini")
    return line


def _typecheck(o) -> None:
    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    def cls(v, empty=False):
        return isinstance(v, str) and (bool(_CLASS.fullmatch(v)) or (empty and v == ""))
    if isinstance(o, StackOverride):
        ok = (cls(o.item_class) and isinstance(o.max_quantity, int)
              and not isinstance(o.max_quantity, bool) and o.max_quantity >= 0 and isinstance(o.ignore_multiplier, bool))
    elif isinstance(o, CraftingOverride):
        ok = (cls(o.item_class) and all(
            cls(r.resource_class) and num(r.amount) and r.amount >= 0
            and isinstance(r.exact_type, bool) for r in o.resources))
    else:
        ok = cls(o.from_class) and cls(o.to_class, empty=True)
    if not ok:
        raise TypeError("neplatné hodnoty")


def _stat(field: str, v) -> str:
    if v is None or (isinstance(v, str) and not v.strip()):
        return STAT_DEFAULTS[field]  # prázdné políčko = výchozí hodnota hry
    try:
        if isinstance(v, bool) or not _NUM.fullmatch(str(v).strip()):
            raise ValueError
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"Neplatná hodnota statistiky {field}") from None
    if not math.isfinite(f) or f < 0:
        raise ValueError(f"Neplatná hodnota statistiky {field}")
    if f == 0 and field.startswith("PerLevelStatsMultiplier_"):
        raise ValueError(f"Neplatná hodnota statistiky {field}: hra bere 0 jako 1.0, pro téměř nulový růst použij např. 0.01")
    return str(v).strip()


def plan_put(current: dict[str, str], body: dict) -> dict[str, str]:
    """Pole AMP, která se mají zapsat (jen změněná). ValueError = chybná vstupní data."""
    if not isinstance(body, dict):
        raise ValueError("Neplatné tělo požadavku")
    if any(k not in body for k in ("stacks", "crafting", "npc", "stats")):
        raise ValueError("Chybí pole stacks, crafting, npc nebo stats")
    keep = set(body.get("unparsed") or [])
    out: dict[str, str] = {}
    for name, cls in LIST_FIELDS.items():
        items = body.get(name) or []
        if not isinstance(items, list):
            raise ValueError(f"Neplatné pole {name}")
        lines = [_build(name, n, it) for n, it in enumerate(items, 1)]
        old = _lines(current.get(name, ""))
        lines += [l for l in old if not isinstance(parse_line(l), cls) and l in keep]
        if lines != old:
            out[name] = "\n".join(lines)
    stats = body.get("stats") or {}
    if not isinstance(stats, dict) or set(stats) - set(STAT_FIELDS):
        raise ValueError("Neplatná pole statistik")
    for f in STAT_FIELDS:
        new, old = _stat(f, stats.get(f)), current.get(f, "").strip()
        if not _same(old or STAT_DEFAULTS[f], new):
            out[f] = new
    return out
