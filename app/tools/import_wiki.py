"""Import itemů a tvorů ARK: SA z ark.wiki.gg do app/data/{items,creatures}.json.

Zdroj: MediaWiki API https://ark.wiki.gg/api.php, akce `cargoquery` (Cargo tabulky):
  * tabulka `Items`    (_pageName = název, Blueprint, Category, stackSize),
  * tabulka `Entities` (Name, Blueprint, Groups, InGames, InMod).
Wiki je společná pro ASE i ASA a tabulka Items nemá příznak hry, proto jsou itemy sjednocení
ASE+ASA (class name základních itemů je v obou hrách stejný). U tvorů wiki základní tvory
(Dodo, Rex, ...) značí jen jako ASE, takže se berou řádky označené ASA nebo ASE, bez módů
(InMod) a bez vozidel a lodí. Class name se bere z cesty blueprintu (poslední segment za
tečkou + `_C`). Položky bez blueprintu na wiki se přeskakují.
Data: ark.wiki.gg, CC BY-SA 4.0. Spuštění: `python tools/import_wiki.py` (z adresáře app).
Surové odpovědi se cachují do `.wiki-cache/` (git-ignorováno), mezi dotazy je pauza.
"""
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

import httpx

API = "https://ark.wiki.gg/api.php"
UA = "amp-ark-companion/0.1 (+https://github.com/LordBoos/amp-ark-companion)"
SOURCE = "ark.wiki.gg (CC BY-SA 4.0)"
PAGE = 500
ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".wiki-cache"
SKIP_GROUPS = {"Vehicles", "Ships"}
# Items nemá pole s módem; Primitive Plus (stovky položek se stejnými class name jako základní hra) se pozná podle názvu a cesty.
MOD_MARKERS = ("(Primitive Plus)", "/PrimitivePlusMod/")
# Singulár z wiki -> jednotná (plurálová) podoba kategorie; prázdná kategorie = "Other".
CATEGORY_ALIASES = {"structure": "Structures", "consumable": "Consumables", "resource": "Resources",
                    "tool": "Tools", "weapon": "Weapons"}
_INVISIBLE = dict.fromkeys(map(ord, "\u200e\u200f\u200b\u00a0\ufeff"), " ")


def clean_category(c: str) -> str:
    c = " ".join((c or "").translate(_INVISIBLE).split())
    return CATEGORY_ALIASES.get(c.casefold(), c) or "Other"


def class_from_blueprint(bp: str) -> str | None:
    """`"Blueprint'/Game/X/Y.Y'"` nebo `/Game/X/Y.Y_C` -> `Y_C`."""
    m = re.search(r"\.([A-Za-z0-9_]+)['\"]*\s*$", bp or "")
    if not m:
        return None
    c = m.group(1)
    return c if c.endswith("_C") else c + "_C"


def parse_stack(s: str) -> int | None:
    m = re.match(r"\s*(\d+)", s or "")
    return int(m.group(1)) if m else None


def _query(client: httpx.Client, tag: str, offset: int, **params) -> list[dict]:
    f = CACHE / f"{tag}-{offset}.json"
    if f.exists():
        data = json.loads(f.read_text(encoding="utf-8"))
    else:
        time.sleep(1.5)
        r = client.get(API, params={"action": "cargoquery", "format": "json", "limit": PAGE,
                                    "offset": offset, **params})
        r.raise_for_status()
        data = r.json()
        if "error" in data:
            raise RuntimeError(data["error"])
        CACHE.mkdir(exist_ok=True)
        f.write_text(json.dumps(data), encoding="utf-8")
    return [r["title"] for r in data["cargoquery"]]


def _all(client, tag, **params) -> list[dict]:
    out, offset = [], 0
    while True:
        page = _query(client, tag, offset, **params)
        out += page
        if len(page) < PAGE:
            return out
        offset += PAGE


def build_items(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        cls = class_from_blueprint(r["Blueprint"])
        if not cls or cls in seen or not r["_pageName"] or any(
                m in r["_pageName"] or m in r["Blueprint"] for m in MOD_MARKERS):
            continue
        if not cls.startswith("PrimalItem"):
            print(f"VAROVÁNÍ: neobvyklý class name {cls} ({r['_pageName']}), možná překlep na wiki", file=sys.stderr)
        seen.add(cls)
        out.append({"name": r["_pageName"], "class_name": cls, "category": clean_category(r["Category"]),
                    "stack_size": parse_stack(r["stackSize"])})
    return sorted(out, key=lambda i: i["name"].casefold())


def build_creatures(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        cls = class_from_blueprint(r["Blueprint"])
        games = r["InGames"]
        if (not cls or cls in seen or r["InMod"] or SKIP_GROUPS & set(r["Groups"].split(","))
                or not ("Ascended" in games or "Evolved" in games)):
            continue
        seen.add(cls)
        out.append({"name": r["Name"], "class_name": cls})
    return sorted(out, key=lambda c: c["name"].casefold())


def main() -> None:
    with httpx.Client(headers={"User-Agent": UA}, timeout=60) as client:
        items = build_items(_all(client, "items", tables="Items", order_by="_pageName",
                                 fields="_pageName,Blueprint,Category,stackSize"))
        creatures = build_creatures(_all(client, "entities", tables="Entities", order_by="Name,Blueprint",
                                         fields="Name,Blueprint,Groups,InGames,InMod"))
    if len(items) < 1000 or len(creatures) < 150:
        sys.exit(f"Podezřele málo dat (items={len(items)}, creatures={len(creatures)}), nezapisuji.")
    out = ROOT / "data"
    out.mkdir(exist_ok=True)
    for fname, rows in (("items.json", items), ("creatures.json", creatures)):
        doc = {"source": SOURCE, "generated": date.today().isoformat(), "items": rows}
        (out / fname).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"items={len(items)} creatures={len(creatures)}")


if __name__ == "__main__":
    main()
