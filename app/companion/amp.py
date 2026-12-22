"""Async klient AMP API (ADS, edice Advanced 2.8). Tvary odpovědí viz docs/amp-api-notes.md."""
import asyncio
import base64
import contextlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

TEMPLATE_APP_CONFIG_ID = "d17783b1-085c-4053-91c7-8599005ea3b5"
TEMPLATE_CONFIG_MANIFEST = "ark-sa-companionconfig.json"
# AppState z ADS GetInstances: 10 Starting, 20 Ready (shortcut: ostatní stavy bereme jako neběžící)
RUNNING_STATES = {10, 20}
RESTART_TIMEOUT = httpx.Timeout(30.0, read=45.0)  # read longer than ADS's own 30 s
FILE_CHUNK = 4 * 1024 * 1024
MAX_CHUNKS = 256  # guard against a server that never returns an empty chunk (1 GiB at the default chunk size)
log = logging.getLogger(__name__)


UNKNOWN = object()


class AmpError(Exception):
    pass


class AmpAuthError(AmpError):
    """Neplatná / vypršelá session (nebo HTTP 401). Volající se smí přihlásit znovu nejvýše jednou."""


class AmpPermissionError(AmpError):
    """Session je platná, ale chybí oprávnění (nepřihlašovat znovu)."""


class AmpTimeout(AmpError):
    """Read timeout: the request was sent, the outcome of the call is unknown."""


class AmpInstanceUnavailable(AmpError):
    """Instance je zastavená / nedostupná pro proxy."""


@dataclass(frozen=True)
class AmpSession:
    session_id: str
    username: str
    # session instancí (InstanceID -> SESSIONID): ADS session instance přes proxy nepřijímají
    instances: dict[str, str] = field(default_factory=dict, compare=False, repr=False)
    # per-instance locks so concurrent first calls do not create duplicate instance sessions
    locks: dict[str, asyncio.Lock] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class Instance:
    instance_id: str
    friendly_name: str
    running: bool


@dataclass(frozen=True)
class InstanceStatus:
    running: bool
    started_at: datetime | None
    state: int | None = None  # raw AMP State (30 Restarting, 40 Stopping, 100 Failed ...); running collapses it


def _parse_uptime(s: str) -> timedelta | None:
    # "d:hh:mm:ss" (AMP vynechává vedoucí nulové složky nespolehlivě, proto zprava)
    try:
        parts = [int(p) for p in s.split(":")]
    except (ValueError, AttributeError):
        return None
    parts = [0] * (4 - len(parts)) + parts[-4:]
    d, h, m, sec = parts
    return timedelta(days=d, hours=h, minutes=m, seconds=sec)


def _str(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):  # list pole (listfile) může přijít jako pole řádků
        return "\n".join(_str(x) for x in v)
    return "" if v is None else str(v)


class AmpClient:
    def __init__(self, base_url: str, http: httpx.AsyncClient):
        self.base = base_url.rstrip("/")
        self.http = http

    async def _call(self, path: str, body: dict | None = None, s: AmpSession | None = None, timeout=httpx.USE_CLIENT_DEFAULT):
        payload = dict(body or {})
        if s:
            payload["SESSIONID"] = s.session_id
        try:
            r = await self.http.post(self.base + "/API/" + path, json=payload, headers={"Accept": "text/javascript"},
                                   timeout=timeout)
        except httpx.ReadTimeout as e:  # request was sent; other timeouts mean it never reached AMP
            raise AmpTimeout(f"AMP nedostupné: {e}") from e
        except httpx.HTTPError as e:
            raise AmpError(f"AMP nedostupné: {e}") from e
        if r.status_code == 401:
            raise AmpAuthError(f"AMP {path}: HTTP 401")
        if r.status_code == 403:
            raise AmpPermissionError(f"AMP {path}: HTTP 403")
        if r.status_code != 200:
            raise AmpError(f"AMP {path}: HTTP {r.status_code}")
        try:
            data = r.json() if r.content else None
        except ValueError as e:
            raise AmpError(f"AMP {path}: odpověď není JSON") from e
        # chyby chodí s HTTP 200 jako {"Title","Message","StackTrace"}
        if isinstance(data, dict) and "Title" in data and "Message" in data:
            title, msg = data["Title"], str(data["Message"] or "")
            if title == "Unauthorized Access":
                # chybějící Session.Exists = vypršelá session; jiné oprávnění = platná session bez práva
                if "Session.Exists" in msg:
                    raise AmpAuthError(msg)
                raise AmpPermissionError(msg)
            if title == "Instance Unavailable":
                raise AmpInstanceUnavailable(msg)
            raise AmpError(f"{title}: {msg}")
        return data

    def _inst(self, iid: str, api: str) -> str:
        return f"ADSModule/Servers/{iid}/API/{api}"

    async def _instance_login(self, s: AmpSession, iid: str) -> str:
        """Session instance jako v ADS UI: ADSModule/ManageInstance dá token, s ním Core/Login přes proxy."""
        d = await self._call("ADSModule/ManageInstance", {"InstanceId": iid}, s)
        if not isinstance(d, dict) or not d.get("Status") or not isinstance(d.get("Result"), str):
            reason = str(d.get("Reason") if isinstance(d, dict) else d)
            # shortcut: classified by English substrings of AMP's Reason text, so a localized or reworded AMP falls
            # through to a generic AmpError; upgrade when AMP offers a machine-readable code
            if "not running" in reason:
                raise AmpInstanceUnavailable(reason)
            if "permission" in reason:
                raise AmpPermissionError(reason)
            raise AmpError(f"ManageInstance: {reason}")
        r = await self._call(self._inst(iid, "Core/Login"),
                             {"username": s.username, "password": "", "token": d["Result"], "rememberMe": False}, s)
        if not isinstance(r, dict) or not r.get("success") or not r.get("sessionID"):
            raise AmpPermissionError(f"Přihlášení do instance {iid} selhalo")
        return r["sessionID"]

    async def _icall(self, s: AmpSession, iid: str, api: str, body: dict | None = None, timeout=httpx.USE_CLIENT_DEFAULT,
                    unknown: tuple = ()):
        """Volání instance se session instance; neplatnou (restart procesu instance) obnoví nejvýše jednou."""
        for retry in (False, True):
            sid = s.instances.get(iid)
            if sid is None:
                async with s.locks.setdefault(iid, asyncio.Lock()):
                    sid = s.instances.get(iid)
                    if sid is None:
                        sid = s.instances[iid] = await self._instance_login(s, iid)
            try:
                return await self._call(self._inst(iid, api), body, AmpSession(sid, s.username), timeout)
            except unknown:  # only the call itself, never the instance login above
                return UNKNOWN
            except AmpAuthError:
                if s.instances.get(iid) == sid:  # a concurrent caller may already have renewed it
                    del s.instances[iid]
                if retry:
                    raise

    async def login(self, username: str, password: str) -> AmpSession:
        d = await self._call("Core/Login", {"username": username, "password": password, "token": "", "rememberMe": False})
        if not d or not d.get("success") or not d.get("sessionID"):
            raise AmpAuthError("Přihlášení do AMP selhalo")
        return AmpSession(d["sessionID"], username)

    async def logout(self, s: AmpSession) -> None:
        for iid, sid in list(s.instances.items()):  # best effort, the ADS logout must still happen
            with contextlib.suppress(AmpError):
                await self._call(self._inst(iid, "Core/Logout"), {}, AmpSession(sid, s.username))
        s.instances.clear()
        await self._call("Core/Logout", {}, s)

    async def list_ark_instances(self, s: AmpSession) -> list[Instance]:
        targets = await self._call("ADSModule/GetInstances", {}, s)
        out = []
        for t in targets or []:
            for i in t.get("AvailableInstances", []):
                a = i.get("DeploymentArgs") or {}
                if (a.get("GenericModule.Meta.AppConfigId") == TEMPLATE_APP_CONFIG_ID
                        or a.get("GenericModule.Meta.ConfigManifest") == TEMPLATE_CONFIG_MANIFEST):
                    out.append(Instance(i["InstanceID"], i["FriendlyName"],
                                        bool(i.get("Running")) and i.get("AppState") in RUNNING_STATES))
        return out

    async def _resolve_nodes(self, s: AmpSession, iid: str, fields: list[str]) -> dict[str, dict]:
        """FieldName -> položka spec (bez pole = chybí). Shoda podle poslední části Node (bez ohledu na velikost
        písmen), při více shodách vyhrává uzel pod Generic/Meta prefixem, jinak AmpError."""
        spec = await self._icall(s, iid, "Core/GetSettingsSpec")
        items = [it for v in (spec or {}).values() for it in v]
        out = {}
        for f in fields:
            c = [it for it in items if it["Node"].rsplit(".", 1)[-1].lower() == f.lower()]
            if len(c) > 1:
                c = [it for it in c if it["Node"].startswith(("Meta.GenericModule.", "GenericModule."))] or c
            if len(c) > 1:
                raise AmpError(f"Pole {f} odpovídá více uzlům: {', '.join(it['Node'] for it in c)}")
            if c:
                out[f] = c[0]
        return out

    async def get_settings(self, s: AmpSession, iid: str, fields: list[str]) -> dict[str, str]:
        m = await self._resolve_nodes(s, iid, fields)
        return {f: _str(it.get("CurrentValue")) for f, it in m.items()}

    async def set_settings(self, s: AmpSession, iid: str, values: dict[str, str]) -> None:
        m = await self._resolve_nodes(s, iid, list(values))
        missing = [f for f in values if f not in m]
        if missing:
            raise AmpError(f"Instance nemá nastavení: {', '.join(missing)}")
        # list pole (ValType List<string>) AMP přijme jen jako JSON pole, řetězec s \n odmítne
        def is_list(it):
            return str(it.get("ValType", "")).startswith("List") or isinstance(it.get("CurrentValue"), list)
        data = {m[f]["Node"]: json.dumps(v.splitlines()) if is_list(m[f]) else v for f, v in values.items()}
        if await self._icall(s, iid, "Core/SetConfigs", {"data": data}) is False:
            raise AmpError("SetConfigs selhalo")

    async def read_file(self, s: AmpSession, iid: str, rel_path: str) -> str | None:
        out, off = b"", 0
        for _ in range(MAX_CHUNKS):
            d = await self._icall(s, iid, "FileManagerPlugin/ReadFileChunk",
                                  {"Filename": rel_path, "Offset": off, "ChunkSize": FILE_CHUNK})
            if not isinstance(d, dict) or d.get("Status") is False:
                if off == 0:
                    return None
                raise AmpError(f"Čtení souboru {rel_path} selhalo")
            try:  # Result je base64 surových bajtů, Offset/ChunkSize v bajtech
                chunk = base64.b64decode(d.get("Result") or "", validate=True)
            except ValueError as e:
                raise AmpError(f"Čtení souboru {rel_path}: odpověď není base64") from e
            if not chunk:  # a server may return fewer bytes than requested, only an empty chunk means EOF
                return out.decode("utf-8-sig", errors="replace")
            out += chunk
            off += len(chunk)
        raise AmpError(f"Čtení souboru {rel_path}: příliš mnoho bloků")

    async def has_permission(self, s: AmpSession, iid: str, node: str) -> bool | None:
        """Má session na instanci oprávnění node? None = AMP odpověď nedal (volající rozhodne).
        Wildcardy a záporná oprávnění vyhodnocuje AMP sám (Core/CurrentSessionHasPermission)."""
        try:
            d = await self._icall(s, iid, "Core/CurrentSessionHasPermission", {"PermissionNode": node})
        except AmpAuthError:
            raise  # vypršelá session: 401, ne "povoleno s varováním"
        except AmpPermissionError:
            return False
        except AmpError as e:
            log.warning("Oprávnění %s na instanci %s nelze ověřit: %s", node, iid, e)
            return None
        if isinstance(d, bool):
            return d
        log.warning("Oprávnění %s na instanci %s: neočekávaná odpověď %r", node, iid, d)
        return None

    async def send_console(self, s: AmpSession, iid: str, command: str) -> None:
        await self._icall(s, iid, "Core/SendConsoleMessage", {"message": command})

    async def _app_action(self, s: AmpSession, iid: str, api: str) -> bool:
        """True = AMP accepted it (callers still verify); False = requested, outcome unknown (the ADS proxy answers
        "Instance Unavailable" after its own 30 s timeout, or our call timed out), verify via get_status."""
        d = await self._icall(s, iid, api, timeout=RESTART_TIMEOUT, unknown=(AmpInstanceUnavailable, AmpTimeout))
        if d is UNKNOWN:
            return False
        if isinstance(d, dict) and d.get("Status") is False:
            raise AmpError(f"{api} selhal: {d.get('Reason') or d}")
        return True

    async def restart(self, s: AmpSession, iid: str) -> bool:
        return await self._app_action(s, iid, "Core/Restart")

    async def start(self, s: AmpSession, iid: str) -> bool:
        return await self._app_action(s, iid, "Core/Start")

    async def kill(self, s: AmpSession, iid: str) -> None:
        await self._icall(s, iid, "Core/Kill")

    async def rcon_target(self, s: AmpSession, iid: str) -> tuple[int, str]:
        """(RCON port, admin password): port from GetStatus Ports, password from App.RemoteAdminPassword (AMP keeps the
        current one there, the random one too); reading it needs Settings.GenericModule.App.RemoteAdminPassword."""
        d = await self._icall(s, iid, "Core/GetStatus")
        ports = d.get("Ports") if isinstance(d, dict) else None
        port = next((p.get("Port") for p in ports or [] if isinstance(p, dict) and p.get("Name") == "RCON Port"), None)
        pw = (await self.get_settings(s, iid, ["RemoteAdminPassword"])).get("RemoteAdminPassword")
        if not isinstance(port, int) or not pw:
            raise AmpError("RCON port or admin password not available (missing permission?)")
        return port, pw

    async def get_status(self, s: AmpSession, iid: str) -> InstanceStatus:
        try:
            d = await self._icall(s, iid, "Core/GetStatus")
        except AmpInstanceUnavailable:
            return InstanceStatus(False, None)
        if not isinstance(d, dict):
            raise AmpError("GetStatus: neočekávaná odpověď")
        state = d.get("State")
        running = state in RUNNING_STATES or state in ("Starting", "Ready")
        up = _parse_uptime(d.get("Uptime", "")) if running else None
        return InstanceStatus(running, datetime.now(timezone.utc) - up if up is not None else None,
                              state if isinstance(state, int) else None)
