"""Falešné klienty pro testy a režim COMPANION_FAKE=1 (žádná síť)."""
from datetime import datetime, timezone

from .amp import AmpAuthError, AmpSession, Instance
from .curseforge import CurseForgeError, Mod, ModFile
from .gamedata import Creature, GameData, Item


class FakeAmp:
    PASSWORD = "pw"

    def __init__(self):
        self.instances = [Instance("inst1", "ARK Test", False)]
        self.settings: dict[str, dict[str, str]] = {"inst1": {}}
        self.written: dict[str, dict[str, str]] = {}
        self.files: dict[tuple[str, str], str] = {}
        self.sessions: set[str] = set()

    async def login(self, username, password):
        if password != self.PASSWORD:
            raise AmpAuthError("Přihlášení do AMP selhalo")
        sid = f"sid-{len(self.sessions)}"
        self.sessions.add(sid)
        return AmpSession(sid, username)

    async def logout(self, s):
        self.sessions.discard(s.session_id)

    def _check(self, s):
        if s.session_id not in self.sessions:
            raise AmpAuthError("Session.Exists")

    async def list_ark_instances(self, s):
        self._check(s)
        return list(self.instances)

    async def get_settings(self, s, iid, fields):
        self._check(s)
        return {f: self.settings.get(iid, {}).get(f, "") for f in fields}

    async def set_settings(self, s, iid, values):
        self._check(s)
        self.settings.setdefault(iid, {}).update(values)
        self.written.setdefault(iid, {}).update(values)

    async def read_file(self, s, iid, rel_path):
        self._check(s)
        return self.files.get((iid, rel_path))


class FakeCF:
    def __init__(self):
        self.fail = False
        self.mods = {893657: _mod(893657, "Test Mod")}

    def _guard(self):
        if self.fail:
            raise CurseForgeError("CurseForge nedostupný")

    async def search(self, query, category_id, sort, page):
        self._guard()
        found = [m for m in self.mods.values() if query.lower() in m.name.lower()]
        return found, len(found)

    async def categories(self):
        self._guard()
        return [(1, "Misc")]

    async def get_mods(self, ids):
        self._guard()
        return {i: self.mods[i] for i in ids if i in self.mods}

    async def files(self, mod_id):
        self._guard()
        return [ModFile("v1", datetime(2026, 1, 1, tzinfo=timezone.utc))]

    async def description_html(self, mod_id):
        self._guard()
        return "<p>Popis</p>"


def _mod(i, name):
    d = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Mod(i, name, "", ["a"], f"https://x/{i}.png", [], 1, d, [], "", d)


class FakeUpdates:
    def __init__(self):
        self.statuses: dict[str, dict[int, str]] = {}
        self.policies: dict[str, object] = {}
        self.restarts: dict[str, object] = {}
        self.can_start = True
        self.start_error = None
        self.state = None

    def last_status(self, iid):
        return self.statuses.get(iid)

    def get_policy(self, iid):
        from .updates import InstancePolicy
        return self.policies.get(iid) or InstancePolicy()

    def set_policy(self, iid, p):
        self.policies[iid] = p
        return p

    async def start_restart(self, iid, reason):
        if self.start_error:
            raise self.start_error
        if not self.can_start:
            return False
        self.restarts[iid] = reason
        return True

    def cancel_restart(self, iid):
        return self.restarts.pop(iid, None) is not None

    def restart_state(self, iid):
        return self.state

    async def run_forever(self):
        pass


def fake_gamedata():
    return GameData([Item("Metal Ingot", "PrimalItemResource_MetalIngot_C", "Resource", 100)],
                    [Creature("Rex", "Rex_Character_BP_C")])
