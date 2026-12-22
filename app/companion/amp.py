"""Async klient AMP API (ADS, edice Advanced 2.8). Tvary odpovědí viz docs/amp-api-notes.md."""
import base64
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

TEMPLATE_APP_CONFIG_ID = "d17783b1-085c-4053-91c7-8599005ea3b5"
TEMPLATE_CONFIG_MANIFEST = "ark-sa-companionconfig.json"
# AppState z ADS GetInstances: 10 Starting, 20 Ready (shortcut: ostatní stavy bereme jako neběžící)
RUNNING_STATES = {10, 20}
FILE_CHUNK = 4 * 1024 * 1024
log = logging.getLogger(__name__)


class AmpError(Exception):
    pass


class AmpAuthError(AmpError):
    """Neplatná / vypršelá session (nebo HTTP 401). Volající se smí přihlásit znovu nejvýše jednou."""


class AmpPermissionError(AmpError):
    """Session je platná, ale chybí oprávnění (nepřihlašovat znovu)."""


class AmpInstanceUnavailable(AmpError):
    """Instance je zastavená / nedostupná pro proxy."""


@dataclass(frozen=True)
class AmpSession:
    session_id: str
    username: str
    # session instancí (InstanceID -> SESSIONID): ADS session instance přes proxy nepřijímají
    instances: dict[str, str] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class Instance:
    instance_id: str
    friendly_name: str
    running: bool


@dataclass(frozen=True)
class InstanceStatus:
    running: bool
    started_at: datetime | None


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

    async def _call(self, path: str, body: dict | None = None, s: AmpSession | None = None):
        payload = dict(body or {})
        if s:
            payload["SESSIONID"] = s.session_id
        try:
            r = await self.http.post(self.base + "/API/" + path, json=payload, headers={"Accept": "text/javascript"})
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

    async def _icall(self, s: AmpSession, iid: str, api: str, body: dict | None = None):
        """Volání instance se session instance; neplatnou (restart procesu instance) obnoví nejvýše jednou."""
        for retry in (False, True):
            if iid not in s.instances:
                s.instances[iid] = await self._instance_login(s, iid)
            try:
                return await self._call(self._inst(iid, api), body, AmpSession(s.instances[iid], s.username))
            except AmpAuthError:
                s.instances.pop(iid, None)
                if retry:
                    raise

    async def login(self, username: str, password: str) -> AmpSession:
        d = await self._call("Core/Login", {"username": username, "password": password, "token": "", "rememberMe": False})
        if not d or not d.get("success") or not d.get("sessionID"):
            raise AmpAuthError("Přihlášení do AMP selhalo")
        return AmpSession(d["sessionID"], username)

    async def logout(self, s: AmpSession) -> None:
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
        data = {m[f]["Node"]: json.dumps(v.splitlines()) if str(m[f].get("ValType", "")).startswith("List") else v
                for f, v in values.items()}
        if await self._icall(s, iid, "Core/SetConfigs", {"data": data}) is False:
            raise AmpError("SetConfigs selhalo")

    async def read_file(self, s: AmpSession, iid: str, rel_path: str) -> str | None:
        out, off = b"", 0
        while True:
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
            out += chunk
            if len(chunk) < FILE_CHUNK:
                return out.decode("utf-8-sig", errors="replace")
            off += len(chunk)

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

    async def restart(self, s: AmpSession, iid: str) -> None:
        d = await self._icall(s, iid, "Core/Restart")
        if isinstance(d, dict) and d.get("Status") is False:
            raise AmpError(f"Restart selhal: {d.get('Reason') or d}")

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
        return InstanceStatus(running, datetime.now(timezone.utc) - up if up is not None else None)
