"""Tři stavy módů nad poli AMP šablony. Čistý modul bez I/O."""
from dataclasses import dataclass, replace
from typing import Literal

State = Literal["enabled", "passive", "disabled"]

FIELD_ENABLED = "modslist"
FIELD_PASSIVE = "passivemodslist"
FIELD_DISABLED = "disabledmodslist"
FLAG_ENABLED = "mods"
FLAG_PASSIVE = "passivemods"

_FIELDS: list[tuple[State, str]] = [
    ("enabled", FIELD_ENABLED),
    ("passive", FIELD_PASSIVE),
    ("disabled", FIELD_DISABLED),
]


@dataclass(frozen=True)
class ModEntry:
    mod_id: int
    state: State


def read_mods(settings: dict[str, str]) -> list[ModEntry]:
    out: list[ModEntry] = []
    seen: set[int] = set()
    for state, field in _FIELDS:
        for part in settings.get(field, "").split(","):
            part = part.strip()
            # neplatná ID se zahodí; při duplicitě vyhrává první výskyt (enabled > passive > disabled)
            if not (part.isascii() and part.isdigit()) or int(part) in seen:
                continue
            seen.add(int(part))
            out.append(ModEntry(int(part), state))
    return out


def write_mods(entries: list[ModEntry]) -> dict[str, str]:
    lists = {s: ",".join(str(e.mod_id) for e in entries if e.state == s) for s, _ in _FIELDS}
    return {
        FIELD_ENABLED: lists["enabled"],
        FIELD_PASSIVE: lists["passive"],
        FIELD_DISABLED: lists["disabled"],
        # checkbox v šabloně má EnumValues s klíči "True" / "False", zapisuje se přesně tento tvar
        FLAG_ENABLED: "True" if lists["enabled"] else "False",
        FLAG_PASSIVE: "True" if lists["passive"] else "False",
    }


def set_state(entries: list[ModEntry], mod_id: int, state: State) -> list[ModEntry]:
    return [replace(e, state=state) if e.mod_id == mod_id else e for e in entries]


def add_mod(entries: list[ModEntry], mod_id: int) -> list[ModEntry]:
    if any(e.mod_id == mod_id for e in entries):
        return list(entries)
    return [*entries, ModEntry(mod_id, "enabled")]


def remove_mod(entries: list[ModEntry], mod_id: int) -> list[ModEntry]:
    return [e for e in entries if e.mod_id != mod_id]


def move_mod(entries: list[ModEntry], mod_id: int, new_index: int) -> list[ModEntry]:
    moved = [e for e in entries if e.mod_id == mod_id]
    rest = [e for e in entries if e.mod_id != mod_id]
    if not moved:
        return list(entries)
    rest.insert(max(0, new_index), moved[0])
    return rest
