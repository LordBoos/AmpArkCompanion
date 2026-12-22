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
        self.permissions: dict[str, bool | None] = {}  # uzel -> výsledek has_permission (chybí = True)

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

    async def has_permission(self, s, iid, node):
        self._check(s)
        return self.permissions.get(node, True)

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
        self.last = None

    def last_outcome(self, iid):
        return self.last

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
    return GameData([Item("Metal Ingot", "PrimalItemResource_MetalIngot_C", "Resource", 100),
                     Item("Metal", "PrimalItemResource_Metal_C", "Resource", 100),
                     Item("Stone", "PrimalItemResource_Stone_C", "Resource", 100),
                     Item("Wood", "PrimalItemResource_Wood_C", "Resource", 100),
                     Item("Hide", "PrimalItemResource_Hide_C", "Resource", 100),
                     Item("Pistol", "PrimalItemWeapon_Pistol_C", "Weapon", None),
                     Item("Metal Pickaxe", "PrimalItemToolMetalPick_C", "Tool", 1)],
                    [Creature("Rex", "Rex_Character_BP_C"), Creature("Raptor", "Raptor_Character_BP_C"),
                     Creature("Dodo", "Dodo_Character_BP_C"), Creature("Giganotosaurus", "Gigant_Character_BP_C")])


# --- ukázková data pro COMPANION_FAKE=1 (ruční zkoušení frontendu bez AMP a CurseForge) ---
def _shot(n):
    hue = 40 * n
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' width='640' height='360'><rect width='640' height='360' "
           f"fill='hsl({hue},45%,40%)'/><text x='320' y='190' font-size='36' fill='white' text-anchor='middle'>"
           f"Ukázkový snímek {n}</text></svg>")
    return "data:image/svg+xml;utf8," + svg.replace("<", "%3C").replace(">", "%3E").replace("#", "%23")


def _demo_mods():
    def mk(i, name, summary, authors, cats, dl, logo=None, shots=()):
        d = datetime(2026, 12, 1 + i % 20, tzinfo=timezone.utc)
        return Mod(i, name, summary, authors, logo, list(shots), dl, d, cats,
                   f"https://www.curseforge.com/ark-survival-ascended/mods/demo-{i}", d)
    return {m.id: m for m in [
        mk(893657, "Structures Plus (S+)", "Větší stavební kontrola, automatické pily, sběrače a třídění.",
           ["Orionsun"], ["Structures", "Quality of Life"], 5200000, shots=[_shot(1), _shot(2)]),
        mk(928708, "Super Structures", "Nové typy základů, stěn a střech s lepším vzhledem.",
           ["Mooster"], ["Structures"], 1830000),
        mk(940975, "Dino Storage v2", "Ukládání ochočených dinosaurů do přenosných nádob.",
           ["Mooster"], ["Creatures", "Quality of Life"], 940000, shots=[_shot(1)]),
        mk(930684, "Awesome Spyglass", "Dalekohled s informacemi o dinech a hráčích.",
           ["Mooster"], ["Quality of Life"], 2100000),
        mk(1008722, "Utilities Plus", "Skříň na výbavu, auto-rozmnožování a další pomůcky.",
           ["Orionsun"], ["Utilities"], 410000),
        mk(1015470, "Eco's Decor", "Dekorace pro dům: koberce, obrazy, nábytek.",
           ["Eco"], ["Decoration"], 220000, shots=[_shot(1), _shot(2), _shot(3)]),
    ]}


class DemoCF(FakeCF):
    def __init__(self):
        super().__init__()
        self.mods = _demo_mods()

    async def search(self, query, category_id, sort, page):
        self._guard()
        found = [m for m in self.mods.values() if query.lower() in (m.name + " " + m.summary).lower()
                 and (category_id is None or CATS[category_id] in m.categories)]
        key = {"popularity": lambda m: -m.download_count, "newest": lambda m: -m.id,
               "updated": lambda m: -m.date_modified.timestamp()}[sort]
        found.sort(key=key)
        return found[page * 20:(page + 1) * 20], len(found)

    async def categories(self):
        return list(CATS.items())

    async def files(self, mod_id):
        return [ModFile(f"Mod-{mod_id}-v{v}", datetime(2026, 12, 20 - 3 * v, tzinfo=timezone.utc)) for v in range(3)]

    async def description_html(self, mod_id):
        m = self.mods[mod_id]
        return (f"<h2>{m.name}</h2><p>{m.summary}</p><ul><li>Ukázkový popis módu</li><li>Druhá položka</li></ul>"
                "<p><b>Pozor:</b> toto jsou falešná data pro zkoušení.</p>")


CATS = {1: "Structures", 2: "Creatures", 3: "Quality of Life", 4: "Utilities", 5: "Decoration"}


class DemoAmp(FakeAmp):
    """Přihlášení projde s libovolným neprázdným jménem a heslem."""

    def __init__(self):
        super().__init__()
        self.instances = [Instance("demo1", "ARK Test", True), Instance("demo2", "ARK Island", False)]
        self.settings = {
            "demo1": {"modslist": "893657,940975", "passivemodslist": "928708", "disabledmodslist": "930684",
                      "modsettingsgus": "[StructuresPlus]\nPlaceInOtherMods=true\nMaxStructures=10000\n",
                      "stacks": 'ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemResource_MetalIngot_C",'
                                'Quantity=(MaxItemQuantity=500,bIgnoreMultiplier=true))\n'
                                "ConfigOverrideItemMaxQuantity=(rozbitý řádek",
                      "crafting": 'ConfigOverrideItemCraftingCosts=(ItemClassString="PrimalItemWeapon_Pistol_C",'
                                  'BaseCraftingResourceRequirements=((ResourceItemTypeString="PrimalItemResource_MetalIngot_C",'
                                  'BaseResourceRequirement=10.0,bCraftingRequireExactResourceType=false),'
                                  '(ResourceItemTypeString="PrimalItemResource_Hide_C",BaseResourceRequirement=5.0,'
                                  'bCraftingRequireExactResourceType=true)))',
                      "npc": 'NPCReplacements=(FromClassName="Rex_Character_BP_C",ToClassName="Raptor_Character_BP_C")\n'
                             'NPCReplacements=(FromClassName="Dodo_Character_BP_C",ToClassName="")',
                      "PlayerBaseStatMultipliers[0]": "1.5",
                      "PerLevelStatsMultiplier_DinoTamed[8]": "2"},
            "demo2": {"modslist": "1015470"},
        }

    async def login(self, username, password):
        if not username.strip() or not password:
            raise AmpAuthError("Přihlášení do AMP selhalo")
        self.PASSWORD = password
        return await super().login(username, password)


class DemoUpdates(FakeUpdates):
    def __init__(self):
        super().__init__()
        self.statuses = {"demo1": {893657: "pending_restart", 940975: "current", 928708: "unknown",
                                   930684: "current"}}

    async def start_restart(self, iid, reason):
        from datetime import timedelta
        from .updates import RestartState
        if self.state:
            return False
        self.state = RestartState(datetime.now(timezone.utc) + timedelta(seconds=90), reason)
        return True

    def cancel_restart(self, iid):
        was, self.state = self.state is not None, None
        return was

    def restart_state(self, iid):
        return self.state

    def last_outcome(self, iid):
        return None


def build_fake_app():
    import json
    import tempfile
    from pathlib import Path

    from .config import Settings
    from .web import create_app

    data = Path(tempfile.mkdtemp(prefix="companion-fake-"))
    (data / "modsections.json").write_text(json.dumps({"demo1": {"893657": {"gus": ["StructuresPlus"]}}}))
    return create_app(Settings("http://fake", "svc", "x", "k", str(data)), DemoAmp(), DemoCF(), DemoUpdates(),
                      fake_gamedata(), start_background=False)
