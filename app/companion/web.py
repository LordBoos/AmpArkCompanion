"""JSON API aplikace (prefix /api). Instance, klienti a služby se podstrkují přes create_app."""
import asyncio
import contextlib
import json
import logging
import os
import secrets
import time
import unicodedata
from dataclasses import asdict
from pathlib import Path
from typing import Literal

import httpx
from fastapi.exceptions import RequestValidationError
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import api_overrides, modsettings, modstate
from .amp import (AmpAuthError, AmpClient, AmpError, AmpInstanceUnavailable, AmpPermissionError, AmpSession)
from .config import Settings
from .curseforge import CurseForge, CurseForgeError
from .gamedata import GameData
from .updates import INTERVALS, InstancePolicy, UpdateService

COOKIE = "companion_session"
INSTANCE_CACHE_S = 30
STATIC_DIR = Path(__file__).parent / "static"
DATA_DIR = Path(__file__).parent.parent / "data"
INI_DIR = "ShooterGame/Saved/Config/WindowsServer/"
INI_FILES = {"gus": (modsettings.FIELD_GUS, INI_DIR + "GameUserSettings.ini"),
             "game": (modsettings.FIELD_GAME, INI_DIR + "Game.ini")}
MANAGED_SECTIONS = {s.lower() for s in (
    "/Script/ShooterGame.ShooterGameMode", "ServerSettings", "SessionSettings", "/Script/Engine.GameSession",
    "MessageOfTheDay", "/Script/ShooterGame.ShooterGameUserSettings")}
MOD_FIELDS = [modstate.FIELD_ENABLED, modstate.FIELD_PASSIVE, modstate.FIELD_DISABLED]
RESTART_PERMISSION = "Core.AppManagement.RestartApplication"
log = logging.getLogger(__name__)


class Login(BaseModel):
    username: str
    password: str


class ModAdd(BaseModel):
    mod_id: int = Field(gt=0)


class ModState(BaseModel):
    state: Literal["enabled", "passive", "disabled"]


class ModOrder(BaseModel):
    mod_ids: list[int]


class SectionBody(BaseModel):
    section: str
    lines: list[str]


def _bad(msg: str):
    return HTTPException(400, msg)


def _section_name(name: str) -> str:
    name = name.strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1].strip()
    if not name or any(c in name for c in "[]\r\n"):
        raise _bad("Neplatný název sekce")
    if name.lower() in MANAGED_SECTIONS:
        raise _bad(f"Sekci [{name}] spravuje AMP, upravuj ji v nastavení instance")
    return name


def create_app(settings: Settings, amp: AmpClient, cf: CurseForge, updates: UpdateService, gamedata: GameData,
               *, start_background: bool = True, closers=()) -> FastAPI:
    sessions: dict[str, AmpSession] = {}
    inst_cache: dict[str, tuple[float, set[str]]] = {}
    locks: dict[str, asyncio.Lock] = {}

    def lock(iid: str) -> asyncio.Lock:  # zamezí ztraceným aktualizacím při read-modify-write
        return locks.setdefault(iid, asyncio.Lock())

    sections_file = Path(settings.data_dir) / "modsections.json"

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(updates.run_forever()) if start_background else None
        yield
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        for c in closers:
            await c()

    app = FastAPI(lifespan=lifespan)

    def err(code: int, msg: str):
        return JSONResponse({"detail": msg}, status_code=code)

    @app.exception_handler(AmpAuthError)
    async def _auth(request: Request, exc):
        tok = request.cookies.get(COOKIE)
        sessions.pop(tok, None)
        inst_cache.pop(tok, None)
        r = err(401, "Přihlášení vypršelo, přihlas se znovu")
        r.delete_cookie(COOKIE, path="/")
        return r

    @app.exception_handler(RequestValidationError)
    async def _invalid(request, exc):
        return err(422, "Neplatná data požadavku")

    @app.exception_handler(AmpPermissionError)
    async def _perm(request, exc):
        return err(403, "Na tuto akci nemáš v AMP oprávnění")

    @app.exception_handler(AmpInstanceUnavailable)
    async def _unavail(request, exc):
        return err(409, "Instance je zastavená nebo nedostupná")

    @app.exception_handler(AmpError)
    async def _amp_err(request, exc):
        return err(502, "AMP neodpovídá nebo požadavek selhal")

    @app.exception_handler(CurseForgeError)
    async def _cf_err(request, exc):
        return err(502, "CurseForge je nedostupný, zkus to později")

    def user(request: Request) -> AmpSession:
        s = sessions.get(request.cookies.get(COOKIE, ""))
        if not s:
            raise HTTPException(401, "Nejsi přihlášen")
        return s

    async def instance(id: str, request: Request, s: AmpSession = Depends(user)) -> tuple[AmpSession, str]:
        tok = request.cookies[COOKIE]
        hit = inst_cache.get(tok)
        if not hit or time.monotonic() - hit[0] > INSTANCE_CACHE_S:
            ids = {i.instance_id for i in await amp.list_ark_instances(s)}
            hit = inst_cache[tok] = (time.monotonic(), ids)
        if id not in hit[1]:
            raise HTTPException(404, "Instance neexistuje")
        return s, id

    async def can_restart(si=Depends(instance)) -> tuple[AmpSession, str]:
        """Restart a policy běží pod servisním účtem, proto se ověří právo přihlášeného uživatele na instanci."""
        s, iid = si
        ok = await amp.has_permission(s, iid, RESTART_PERMISSION)
        if ok is False:
            raise HTTPException(403, "Na restart této instance nemáš v AMP oprávnění")
        if ok is None:
            log.warning("Oprávnění %s pro %s na %s nelze ověřit, akce povolena", RESTART_PERMISSION, s.username, iid)
        return si

    # --- přihlášení ---
    @app.post("/api/login")
    async def login(body: Login, request: Request):
        try:
            s = await amp.login(body.username, body.password)
        except AmpAuthError:
            return err(401, "Neplatné přihlašovací údaje")
        tok = secrets.token_urlsafe(32)
        sessions[tok] = s
        r = JSONResponse({"username": s.username})
        # za reverzní proxy určuje schéma X-Forwarded-Proto (uvicorn --proxy-headers)
        r.set_cookie(COOKIE, tok, httponly=True, samesite="lax", path="/", secure=request.url.scheme == "https")
        return r

    @app.post("/api/logout")
    async def logout(request: Request):
        tok = request.cookies.get(COOKIE, "")
        s = sessions.pop(tok, None)
        inst_cache.pop(tok, None)
        if s:
            with contextlib.suppress(AmpError):
                await amp.logout(s)
        r = JSONResponse({"ok": True})
        r.delete_cookie(COOKIE, path="/")
        return r

    @app.get("/api/instances")
    async def instances(s: AmpSession = Depends(user)):
        return [asdict(i) for i in await amp.list_ark_instances(s)]

    # --- módy ---
    async def read_entries(s, iid):
        return modstate.read_mods(await amp.get_settings(s, iid, MOD_FIELDS))

    @app.get("/api/instances/{id}/mods")
    async def mods_list(si=Depends(instance)):
        s, iid = si
        entries = await read_entries(s, iid)
        try:
            info = await cf.get_mods([e.mod_id for e in entries])
        except CurseForgeError:
            info = {}
        status = updates.last_status(iid) or {}
        return [{"mod_id": e.mod_id, "state": e.state, "status": status.get(e.mod_id, "unknown"),
                 "name": info[e.mod_id].name if e.mod_id in info else None,
                 "logo_url": info[e.mod_id].logo_url if e.mod_id in info else None} for e in entries]

    @app.post("/api/instances/{id}/mods")
    async def mods_add(body: ModAdd, si=Depends(instance)):
        s, iid = si
        async with lock(iid):
            entries = modstate.add_mod(await read_entries(s, iid), body.mod_id)
            await amp.set_settings(s, iid, modstate.write_mods(entries))
            return {"ok": True}

    @app.put("/api/instances/{id}/mods/order")
    async def mods_order(body: ModOrder, si=Depends(instance)):
        s, iid = si
        async with lock(iid):
            entries = await read_entries(s, iid)
            by_id = {e.mod_id: e for e in entries}
            if sorted(body.mod_ids) != sorted(by_id):
                raise _bad("Pořadí musí obsahovat přesně všechny nainstalované módy")
            await amp.set_settings(s, iid, modstate.write_mods([by_id[i] for i in body.mod_ids]))
            return {"ok": True}

    @app.put("/api/instances/{id}/mods/{mod_id}")
    async def mods_state(mod_id: int, body: ModState, si=Depends(instance)):
        s, iid = si
        async with lock(iid):
            entries = await read_entries(s, iid)
            if mod_id not in {e.mod_id for e in entries}:
                raise HTTPException(404, "Mód není na instanci")
            await amp.set_settings(s, iid, modstate.write_mods(modstate.set_state(entries, mod_id, body.state)))
            return {"ok": True}

    def load_sections() -> dict:
        try:
            d = json.loads(sections_file.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_sections(d: dict) -> None:
        sections_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = sections_file.with_name(sections_file.name + ".tmp")
        tmp.write_text(json.dumps(d, indent=2))
        os.replace(tmp, sections_file)

    @app.delete("/api/instances/{id}/mods/{mod_id}")
    async def mods_delete(mod_id: int, delete_settings: bool = False, si=Depends(instance)):
        s, iid = si
        async with lock(iid):
            entries = await read_entries(s, iid)
            if mod_id not in {e.mod_id for e in entries}:
                raise HTTPException(404, "Mód není na instanci")
            values = modstate.write_mods(modstate.remove_mod(entries, mod_id))
            mem = load_sections()
            if delete_settings:
                rec = mem.get(iid, {}).get(str(mod_id), {})
                for key, (field, _) in INI_FILES.items():
                    names = rec.get(key) or []
                    if names:
                        text = (await amp.get_settings(s, iid, [field])).get(field, "")
                        for n in names:
                            text = modsettings.delete_section(text, n)
                        values[field] = text
            await amp.set_settings(s, iid, values)
            if delete_settings and mem.get(iid, {}).pop(str(mod_id), None) is not None:
                save_sections(mem)
            return {"ok": True}

    # --- nastavení módů ---
    def ini_choice(file: str):
        if file not in INI_FILES:
            raise _bad("Parametr file musí být gus nebo game")
        return file, *INI_FILES[file]

    @app.get("/api/instances/{id}/modsettings/{mod_id}")
    async def modsettings_get(mod_id: int, file: str = "gus", section: str | None = None, si=Depends(instance)):
        s, iid = si
        key, field, path = ini_choice(file)
        if not section:
            known = load_sections().get(iid, {}).get(str(mod_id), {}).get(key) or []
            section = known[0] if known else None
        if not section:
            return {"section": None, "lines": [], "source": "none"}
        lines = modsettings.get_section((await amp.get_settings(s, iid, [field])).get(field, ""), section)
        if lines is not None:
            return {"section": section, "lines": lines, "source": "amp"}
        text = await amp.read_file(s, iid, path)
        lines = modsettings.get_section(text, section) if text else None
        if lines is None:
            return {"section": section, "lines": [], "source": "none"}
        return {"section": section, "lines": lines, "source": "server"}

    @app.put("/api/instances/{id}/modsettings/{mod_id}")
    async def modsettings_put(mod_id: int, body: SectionBody, file: str = "gus", si=Depends(instance)):
        s, iid = si
        async with lock(iid):
            key, field, _ = ini_choice(file)
            section, lines = body.section, list(body.lines)
            first = next((i for i, l in enumerate(lines) if l.strip()), None)
            if not section.strip() and first is not None and lines[first].strip().startswith("["):
                section = lines.pop(first)  # prázdný název: převezme se z hlavičky [Název] na prvním řádku
            name = _section_name(section)
            for l in lines:
                if "\n" in l or "\r" in l or l.strip().startswith("["):
                    raise _bad("Řádek nesmí obsahovat zalomení ani začínat znakem [")
            text = (await amp.get_settings(s, iid, [field])).get(field, "")
            await amp.set_settings(s, iid, {field: modsettings.put_section(text, name, lines)})
            mem = load_sections()
            known = mem.setdefault(iid, {}).setdefault(str(mod_id), {}).setdefault(key, [])
            if name.lower() not in {k.lower() for k in known}:
                known.append(name)
                save_sections(mem)
            return {"ok": True, "section": name}

    # --- overrides ---
    @app.get("/api/instances/{id}/overrides")
    async def overrides_get(si=Depends(instance)):
        s, iid = si
        return api_overrides.to_body(await amp.get_settings(s, iid, api_overrides.ALL_FIELDS))

    @app.put("/api/instances/{id}/overrides")
    async def overrides_put(body: dict, si=Depends(instance)):
        s, iid = si
        async with lock(iid):
            current = await amp.get_settings(s, iid, api_overrides.ALL_FIELDS)
            try:
                changes = api_overrides.plan_put(current, body)
            except ValueError as e:
                raise _bad(str(e)) from e
            if changes:
                await amp.set_settings(s, iid, changes)
            return {"ok": True}

    # --- CurseForge ---
    @app.get("/api/curseforge/search")
    async def cf_search(q: str = "", category: int | None = None, sort: Literal["popularity", "newest", "updated"]
                        = "popularity", page: int = 0, _=Depends(user)):
        mods, total = await cf.search(q, category, sort, page)
        return {"mods": [asdict(m) for m in mods], "total": total}

    @app.get("/api/curseforge/categories")
    async def cf_categories(_=Depends(user)):
        return [{"id": i, "name": n} for i, n in await cf.categories()]

    @app.get("/api/curseforge/mods/{mod_id}")
    async def cf_mod(mod_id: int, _=Depends(user)):
        m = (await cf.get_mods([mod_id])).get(mod_id)
        if not m:
            raise HTTPException(404, "Mód nenalezen")
        return {**asdict(m), "description_html": await cf.description_html(mod_id),
                "files": [asdict(f) for f in await cf.files(mod_id)]}

    # --- herní data ---
    @app.get("/api/gamedata/items")
    async def gd_items(q: str = "", _=Depends(user)):
        return [asdict(i) for i in gamedata.search_items(q, 50)]

    @app.get("/api/gamedata/creatures")
    async def gd_creatures(q: str = "", _=Depends(user)):
        return [asdict(c) for c in gamedata.search_creatures(q, 50)]

    # --- aktualizace a restart ---
    @app.get("/api/instances/{id}/policy")
    async def policy_get(si=Depends(instance)):
        return asdict(updates.get_policy(si[1]))

    @app.put("/api/instances/{id}/policy")
    async def policy_put(body: dict, si=Depends(can_restart)):
        w, m = body.get("warn_minutes"), body.get("message")
        if (not isinstance(body.get("auto_restart"), bool) or body.get("interval_min") not in INTERVALS
                or not isinstance(w, list) or not w
                or not all(isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= 60 for x in w)
                or not isinstance(m, str) or not 1 <= len(m) <= 200):
            raise _bad("Neplatné nastavení aktualizací")
        if "|" in m or any(unicodedata.category(c) == "Cc" for c in m):  # text jde do příkazu konzole
            raise _bad("Text varování nesmí obsahovat znak | ani řídicí znaky (např. zalomení řádku)")
        return asdict(updates.set_policy(si[1], InstancePolicy(body["auto_restart"], body["interval_min"],
                                                              sorted(set(w), reverse=True), m)))

    @app.get("/api/instances/{id}/restart")
    async def restart_get(si=Depends(instance)):
        r, last = updates.restart_state(si[1]), updates.last_outcome(si[1])
        return {"active": r is not None, "ends_at": r.ends_at.isoformat() if r else None,
                "reason": r.reason if r else None,
                "last": {"at": last[0].isoformat(), "message": last[1]} if last else None}

    @app.post("/api/instances/{id}/restart")
    async def restart_post(si=Depends(can_restart)):
        try:
            started = await updates.start_restart(si[1], "manual")
        except AmpError as e:  # servisní účet, ne session uživatele: nesmí ji shodit
            raise HTTPException(502, f"Servisní účet AMP selhal: {e}") from e
        if not started:
            raise HTTPException(409, "Restart nelze spustit (instance neběží nebo odpočet už probíhá)")
        return {"ok": True}

    @app.delete("/api/instances/{id}/restart")
    async def restart_delete(si=Depends(can_restart)):
        return {"cancelled": updates.cancel_restart(si[1])}

    # --- statika ---
    @app.get("/")
    async def index():
        f = STATIC_DIR / "index.html"
        if not f.is_file():
            raise HTTPException(404, "Nenalezeno")
        return FileResponse(f)

    app.mount("/static", StaticFiles(directory=STATIC_DIR, check_dir=False), name="static")
    return app


def build_app() -> FastAPI:
    if os.environ.get("COMPANION_FAKE") == "1":  # jen přesně "1": ukázková data bez AMP a CurseForge
        from .fakes import build_fake_app
        return build_fake_app()
    st = Settings.from_env()
    if missing := st.missing():  # selže hned při startu, ne až za běhu
        raise SystemExit(f"companion: chybí konfigurace v prostředí: {', '.join(missing)}")
    http = httpx.AsyncClient(timeout=30)
    data = Path(st.data_dir)
    amp = AmpClient(st.amp_url, http)
    cf = CurseForge(st.curseforge_api_key, http, data / "cf-cache")
    upd = UpdateService(amp, cf, lambda: amp.login(st.amp_service_user, st.amp_service_password),
                        data / "policies.json", rcon_host=st.rcon_host)
    return create_app(st, amp, cf, upd, GameData.load(DATA_DIR), closers=[http.aclose])


def __getattr__(name):  # `uvicorn companion.web:app` staví z env až při prvním přístupu
    if name == "app":
        return build_app()
    raise AttributeError(name)
