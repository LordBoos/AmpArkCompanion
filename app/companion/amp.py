"""Async klient AMP API (ADS, edice Advanced 2.8). Tvary odpovědí viz docs/amp-api-notes.md."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

TEMPLATE_APP_CONFIG_ID = "d17783b1-085c-4053-91c7-8599005ea3b5"
TEMPLATE_CONFIG_MANIFEST = "ark-sa-companionconfig.json"
# AppState z ADS GetInstances: 10 Starting, 20 Ready (shortcut: ostatní stavy bereme jako neběžící)
RUNNING_STATES = {10, 20}
FILE_CHUNK = 4 * 1024 * 1024


class AmpError(Exception):
    pass


class AmpAuthError(AmpError):
    pass


@dataclass(frozen=True)
class AmpSession:
    session_id: str
    username: str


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
        if r.status_code != 200:
            raise AmpError(f"AMP {path}: HTTP {r.status_code}")
        data = r.json() if r.content else None
        # chyby chodí s HTTP 200 jako {"Title","Message","StackTrace"}
        if isinstance(data, dict) and "Title" in data and "Message" in data:
            if data["Title"] == "Unauthorized Access":
                raise AmpAuthError(data["Message"])
            raise AmpError(f"{data['Title']}: {data['Message']}")
        return data

    def _inst(self, iid: str, api: str) -> str:
        return f"ADSModule/Servers/{iid}/API/{api}"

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

    async def _spec_nodes(self, s: AmpSession, iid: str) -> dict[str, dict]:
        """FieldName (lowercase) -> položka spec. Shoda podle poslední části Node, nezávisle na prefixu."""
        spec = await self._call(self._inst(iid, "Core/GetSettingsSpec"), {}, s)
        m = {}
        for items in (spec or {}).values():
            for it in items:
                m[it["Node"].rsplit(".", 1)[-1].lower()] = it
        return m

    async def get_settings(self, s: AmpSession, iid: str, fields: list[str]) -> dict[str, str]:
        m = await self._spec_nodes(s, iid)
        return {f: _str(m[f.lower()].get("CurrentValue")) for f in fields if f.lower() in m}

    async def set_settings(self, s: AmpSession, iid: str, values: dict[str, str]) -> None:
        m = await self._spec_nodes(s, iid)
        missing = [f for f in values if f.lower() not in m]
        if missing:
            raise AmpError(f"Instance nemá nastavení: {', '.join(missing)}")
        data = {m[f.lower()]["Node"]: v for f, v in values.items()}
        if await self._call(self._inst(iid, "Core/SetConfigs"), {"data": data}, s) is False:
            raise AmpError("SetConfigs selhalo")

    async def read_file(self, s: AmpSession, iid: str, rel_path: str) -> str | None:
        out, off = "", 0
        while True:
            try:
                d = await self._call(self._inst(iid, "FileManagerPlugin/ReadFileChunk"),
                                     {"Filename": rel_path, "Offset": off, "ChunkSize": FILE_CHUNK}, s)
            except AmpAuthError:
                raise
            except AmpError:
                if off == 0:
                    return None  # shortcut: chyba čtení = soubor neexistuje; zpřesnit v E2E
                raise
            if not isinstance(d, dict) or d.get("Status") is False:
                if off == 0:
                    return None
                raise AmpError(f"Čtení souboru {rel_path} selhalo")
            chunk = d.get("Result") or ""
            out += chunk
            if len(chunk.encode()) < FILE_CHUNK:
                return out
            off += len(chunk.encode())

    async def send_console(self, s: AmpSession, iid: str, command: str) -> None:
        await self._call(self._inst(iid, "Core/SendConsoleMessage"), {"message": command}, s)

    async def restart(self, s: AmpSession, iid: str) -> None:
        d = await self._call(self._inst(iid, "Core/Restart"), {}, s)
        if isinstance(d, dict) and d.get("Status") is False:
            raise AmpError(f"Restart selhal: {d.get('Reason') or d}")

    async def get_status(self, s: AmpSession, iid: str) -> InstanceStatus:
        d = await self._call(self._inst(iid, "Core/GetStatus"), {}, s)
        state = d.get("State")
        running = state in RUNNING_STATES or state in ("Starting", "Ready")
        up = _parse_uptime(d.get("Uptime", "")) if running else None
        return InstanceStatus(running, datetime.now(timezone.utc) - up if up is not None else None)
