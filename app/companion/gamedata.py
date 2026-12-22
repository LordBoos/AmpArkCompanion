"""Data itemů a tvorů ARK: SA (importovaná z ark.wiki.gg) a vyhledávání nad nimi."""
import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Item:
    name: str
    class_name: str
    category: str
    stack_size: int | None


@dataclass(frozen=True)
class Creature:
    name: str
    class_name: str


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).casefold().strip()


def _search(entries, q: str, limit: int):
    q = _norm(q)
    if not q:
        return []
    ranked = []
    for e, name, cls in entries:
        if name == q:
            rank = 0
        elif name.startswith(q):
            rank = 1
        elif cls.startswith(q):
            rank = 2
        elif q in name or q in cls:
            rank = 3
        else:
            continue
        ranked.append((rank, name, e))
    ranked.sort(key=lambda t: (t[0], t[1]))  # stabilní: shodné jméno drží pořadí ze souboru
    return [e for _, _, e in ranked[:limit]]


class GameData:
    def __init__(self, items: list[Item], creatures: list[Creature]):
        self._items = items
        self._creatures = creatures
        self._item_idx = [(i, _norm(i.name), _norm(i.class_name)) for i in items]
        self._creature_idx = [(c, _norm(c.name), _norm(c.class_name)) for c in creatures]
        self._items_by_class = {i.class_name: i for i in items}
        self._creatures_by_class = {c.class_name: c for c in creatures}

    @classmethod
    def load(cls, data_dir: Path) -> "GameData":
        data_dir = Path(data_dir)

        def rows(fname):
            return json.loads((data_dir / fname).read_text(encoding="utf-8"))["items"]

        items = [Item(r["name"], r["class_name"], r.get("category", ""), r.get("stack_size"))
                 for r in rows("items.json")]
        creatures = [Creature(r["name"], r["class_name"]) for r in rows("creatures.json")]
        return cls(items, creatures)

    def search_items(self, q: str, limit: int = 20) -> list[Item]:
        return _search(self._item_idx, q, limit)

    def search_creatures(self, q: str, limit: int = 20) -> list[Creature]:
        return _search(self._creature_idx, q, limit)

    def item_by_class(self, c: str) -> Item | None:
        return self._items_by_class.get(c)

    def creature_by_class(self, c: str) -> Creature | None:
        return self._creatures_by_class.get(c)
