"""Klient CurseForge API v1 (jen metadata, nikdy se nestahují soubory módů)."""
import contextlib
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import httpx
import nh3

BASE_URL = "https://api.curseforge.com/v1"
GAME_ID = 83374
PAGE_SIZE = 20  # API povoluje max 50; index + pageSize musí být <= 10000
MAX_PAGE_SIZE = 50
MAX_WINDOW = 10000

# ModsSearchSortField (ověřeno živým API): 2 = Popularity, 3 = LastUpdated, 11 = ReleasedDate
SORT_FIELDS = {"popularity": 2, "updated": 3, "newest": 11}

TTL_LIST = 3600  # search, categories
TTL_DETAIL = 900  # POST /mods, files
TTL_DESC = 86400

_TAGS = {"p", "br", "hr", "b", "strong", "i", "em", "u", "s", "ul", "ol", "li", "h1", "h2",
         "h3", "h4", "h5", "h6", "blockquote", "code", "pre", "span", "div", "a", "img",
         "table", "thead", "tbody", "tr", "th", "td"}
_ATTRS = {"a": {"href", "title"}, "img": {"src", "alt", "title", "width", "height"}}


class CurseForgeError(Exception):
    pass


@dataclass
class Mod:
    id: int
    name: str
    summary: str
    authors: list[str]
    logo_url: str | None
    screenshots: list[str]
    download_count: int
    date_modified: datetime
    categories: list[str]
    website_url: str
    latest_file_date: datetime | None


@dataclass
class ModFile:
    display_name: str
    file_date: datetime


@contextlib.contextmanager
def _parsing(what: str):
    """Neočekávaný tvar odpovědi API = CurseForgeError (ne 500)."""
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise CurseForgeError(f"Neočekávaná odpověď CurseForge ({what})") from e


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _mod(d: dict) -> Mod:
    logo = d.get("logo") or {}
    dates = [_dt(f["fileDate"]) for f in d.get("latestFiles") or [] if f.get("fileDate")]
    return Mod(
        id=d["id"], name=d["name"], summary=d.get("summary", ""),
        authors=[a["name"] for a in d.get("authors") or []],
        logo_url=logo.get("url") or logo.get("thumbnailUrl") or None,
        screenshots=[s["url"] for s in d.get("screenshots") or [] if s.get("url")],
        download_count=d.get("downloadCount", 0),
        date_modified=_dt(d["dateModified"]),
        categories=[c["name"] for c in d.get("categories") or []],
        website_url=(d.get("links") or {}).get("websiteUrl") or "",
        latest_file_date=max(dates) if dates else None,
    )


class CurseForge:
    def __init__(self, api_key: str, http: httpx.AsyncClient, cache_dir: Path):
        self._key = api_key
        self._http = http
        self._cache = Path(cache_dir)

    async def _request(self, method: str, path: str, ttl: int, params: dict | None = None,
                       body: dict | None = None) -> Any:
        ident = json.dumps([method, path, params, body], sort_keys=True)
        f = self._cache / (hashlib.sha256(ident.encode()).hexdigest() + ".json")
        try:
            c = json.loads(f.read_text())
            if time.time() - c["t"] < ttl:
                return c["data"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # chybějící nebo poškozená cache
        try:
            r = await self._http.request(method, BASE_URL + path, params=params, json=body,
                                         headers={"x-api-key": self._key})
        except httpx.HTTPError as e:
            raise CurseForgeError(f"Chyba sítě: {e}") from e
        if r.status_code >= 400:
            raise CurseForgeError(f"CurseForge {r.status_code} pro {method} {path}")
        try:
            data = r.json()
        except ValueError as e:
            raise CurseForgeError("Neplatná odpověď CurseForge") from e
        try:
            self._cache.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"t": time.time(), "data": data}))
        except OSError:
            pass  # cache je jen optimalizace
        return data

    async def search(self, query: str, category_id: int | None,
                     sort: Literal["popularity", "newest", "updated"], page: int
                     ) -> tuple[list[Mod], int]:
        size = min(PAGE_SIZE, MAX_PAGE_SIZE)
        index = max(page, 0) * size
        if index + size > MAX_WINDOW:  # API okno 10000 výsledků
            index = MAX_WINDOW - size
        params: dict[str, Any] = {"gameId": GAME_ID, "sortField": SORT_FIELDS[sort],
                                  "sortOrder": "desc", "pageSize": size, "index": index}
        if query:
            params["searchFilter"] = query
        if category_id is not None:
            params["categoryId"] = category_id
        d = await self._request("GET", "/mods/search", TTL_LIST, params=params)
        with _parsing("search"):
            return ([_mod(m) for m in d["data"]],
                    d.get("pagination", {}).get("totalCount", len(d["data"])))

    async def categories(self) -> list[tuple[int, str]]:
        d = await self._request("GET", "/categories", TTL_LIST, params={"gameId": GAME_ID})
        with _parsing("categories"):
            return sorted(((c["id"], c["name"]) for c in d["data"] if not c.get("isClass")),
                          key=lambda t: t[1].lower())

    async def get_mods(self, ids: list[int]) -> dict[int, Mod]:
        if not ids:
            return {}
        d = await self._request("POST", "/mods", TTL_DETAIL, body={"modIds": sorted(set(ids))})
        with _parsing("mods"):
            return {m["id"]: _mod(m) for m in d["data"]}

    async def files(self, mod_id: int) -> list[ModFile]:
        # shortcut: jen první stránka (50) souborů, stačí pro nejnovější
        d = await self._request("GET", f"/mods/{mod_id}/files", TTL_DETAIL,
                                params={"pageSize": MAX_PAGE_SIZE})
        with _parsing("files"):
            fs = [ModFile(f["displayName"], _dt(f["fileDate"])) for f in d["data"]]
            return sorted(fs, key=lambda f: f.file_date, reverse=True)

    async def description_html(self, mod_id: int) -> str:
        d = await self._request("GET", f"/mods/{mod_id}/description", TTL_DESC)
        with _parsing("description"):
            return nh3.clean(d["data"], tags=_TAGS, attributes=_ATTRS,
                             link_rel="noopener noreferrer", url_schemes={"http", "https"})
