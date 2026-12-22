"""Ini sekce nastavení módů (bez I/O). Řádky se drží doslovně, bez parsování klíčů."""
FIELD_GUS = "modsettingsgus"
FIELD_GAME = "modsettingsgame"


def _split(text: str) -> tuple[list[str], list[list]]:
    """(řádky před první hlavičkou, [[název, řádky], ...]); sekce = hlavička + řádky do další."""
    pre: list[str] = []
    secs: list[list] = []
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            secs.append([line[1:-1], []])
        else:
            (secs[-1][1] if secs else pre).append(line)
    return pre, secs


def _join(pre: list[str], secs: list[list]) -> str:
    out = list(pre)
    for name, lines in secs:
        out += [f"[{name}]", *lines]
    return "\n".join(out) + "\n" if out else ""


def parse_sections(text: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for name, lines in _split(text)[1]:
        result.setdefault(name, lines)
    return result


def format_sections(sections: dict[str, list[str]]) -> str:
    return _join([], [[n, l] for n, l in sections.items()])


def get_section(text: str, name: str) -> list[str] | None:
    for n, lines in _split(text)[1]:
        if n.lower() == name.lower():
            return lines
    return None


def put_section(text: str, name: str, lines: list[str]) -> str:
    pre, secs = _split(text)
    new, placed = [], False
    for n, old in secs:
        if n.lower() != name.lower():
            new.append([n, old])
        elif not placed:
            new.append([name, [l.strip() for l in lines if l.strip()]])
            placed = True
    if not placed:
        new.append([name, [l.strip() for l in lines if l.strip()]])
    return _join(pre, new)


def delete_section(text: str, name: str) -> str:
    pre, secs = _split(text)
    return _join(pre, [s for s in secs if s[0].lower() != name.lower()])
