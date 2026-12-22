import pytest
from fastapi.testclient import TestClient

from companion.config import Settings
from companion.fakes import FakeAmp, FakeCF, FakeUpdates, fake_gamedata
from companion.web import create_app

FULL = {"stacks": [], "crafting": [], "npc": [], "stats": {}}
STACK = 'ConfigOverrideItemMaxQuantity=(ItemClassString="A_C",Quantity=(MaxItemQuantity=5,bIgnoreMultiplier=true))'
INI = "ShooterGame/Saved/Config/WindowsServer/GameUserSettings.ini"


@pytest.fixture
def fake_amp():
    return FakeAmp()


@pytest.fixture
def fake_cf():
    return FakeCF()


@pytest.fixture
def fake_updates():
    return FakeUpdates()


@pytest.fixture
def client(tmp_path, fake_amp, fake_cf, fake_updates):
    st = Settings("http://amp", "svc", "x", "k", str(tmp_path))
    return TestClient(create_app(st, fake_amp, fake_cf, fake_updates, fake_gamedata(), start_background=False))


@pytest.fixture
def logged_client(client):
    assert client.post("/api/login", json={"username": "u", "password": "pw"}).status_code == 200
    return client


def test_requires_login(client):
    assert client.get("/api/instances").status_code == 401


def test_login_bad_password_and_cookie_flags(client):
    assert client.post("/api/login", json={"username": "u", "password": "zle"}).status_code == 401
    r = client.post("/api/login", json={"username": "u", "password": "pw"})
    c = r.headers["set-cookie"].lower()
    assert "httponly" in c and "samesite=lax" in c
    assert client.get("/api/instances").json()[0]["instance_id"] == "inst1"
    client.post("/api/logout")
    assert client.get("/api/instances").status_code == 401


def test_expired_amp_session_drops_session(logged_client, fake_amp):
    fake_amp.sessions.clear()
    r = logged_client.get("/api/instances")
    assert r.status_code == 401 and r.json()["detail"]
    assert logged_client.get("/api/instances").status_code == 401


def test_unknown_instance_404(logged_client):
    assert logged_client.get("/api/instances/other/mods").status_code == 404
    assert logged_client.post("/api/instances/other/restart").status_code == 404


def test_toggle_state_writes_all_fields(logged_client, fake_amp):
    fake_amp.settings["inst1"]["modslist"] = "893657"
    r = logged_client.put("/api/instances/inst1/mods/893657", json={"state": "passive"})
    assert r.status_code == 200
    w = fake_amp.written["inst1"]
    assert w["passivemodslist"] == "893657" and w["passivemods"] == "True" and w["mods"] == "False"


def test_mod_validation_and_unknown(logged_client, fake_amp):
    fake_amp.settings["inst1"]["modslist"] = "1,2"
    assert logged_client.put("/api/instances/inst1/mods/1", json={"state": "x"}).status_code == 422
    assert logged_client.put("/api/instances/inst1/mods/9", json={"state": "passive"}).status_code == 404
    assert logged_client.delete("/api/instances/inst1/mods/9").status_code == 404


def test_mods_list_survives_curseforge_down(logged_client, fake_amp, fake_cf, fake_updates):
    fake_amp.settings["inst1"]["modslist"] = "893657"
    fake_updates.statuses["inst1"] = {893657: "pending_restart"}
    m = logged_client.get("/api/instances/inst1/mods").json()[0]
    assert m["name"] == "Test Mod" and m["status"] == "pending_restart" and m["state"] == "enabled"
    fake_cf.fail = True
    m = logged_client.get("/api/instances/inst1/mods").json()[0]
    assert m["name"] is None and m["logo_url"] is None


def test_add_and_order(logged_client, fake_amp):
    logged_client.post("/api/instances/inst1/mods", json={"mod_id": 5})
    logged_client.post("/api/instances/inst1/mods", json={"mod_id": 6})
    assert fake_amp.written["inst1"]["modslist"] == "5,6"
    assert logged_client.put("/api/instances/inst1/mods/order", json={"mod_ids": [6]}).status_code == 400
    assert logged_client.put("/api/instances/inst1/mods/order", json={"mod_ids": [6, 5]}).status_code == 200
    assert fake_amp.written["inst1"]["modslist"] == "6,5"


def test_delete_mod_with_settings(logged_client, fake_amp):
    fake_amp.settings["inst1"]["modslist"] = "7"
    url = "/api/instances/inst1/modsettings/7?file=gus"
    assert logged_client.put(url, json={"section": "Mod7", "lines": ["A=1"]}).status_code == 200
    assert logged_client.get(url).json() == {"section": "Mod7", "lines": ["A=1"], "source": "amp"}
    logged_client.delete("/api/instances/inst1/mods/7?delete_settings=true")
    assert fake_amp.written["inst1"]["modslist"] == "" and "Mod7" not in fake_amp.written["inst1"]["modsettingsgus"]
    assert logged_client.get(url).json()["source"] == "none"


def test_modsettings_server_fallback_and_none(logged_client, fake_amp):
    fake_amp.files[("inst1", INI)] = "[Other]\nx=1\n[ModS]\nb=2\n"
    r = logged_client.get("/api/instances/inst1/modsettings/7?file=gus&section=ModS").json()
    assert r == {"section": "ModS", "lines": ["b=2"], "source": "server"}
    assert logged_client.get("/api/instances/inst1/modsettings/7?file=game&section=Nope").json()["source"] == "none"
    assert logged_client.get("/api/instances/inst1/modsettings/7").json()["section"] is None
    assert logged_client.get("/api/instances/inst1/modsettings/7?file=zzz").status_code == 400


@pytest.mark.parametrize("sec", ["ServerSettings", "[serversettings]", "/script/shootergame.shootergamemode",
                                 "", "a]b", "a\nb"])
def test_modsettings_rejects_bad_sections(logged_client, sec):
    r = logged_client.put("/api/instances/inst1/modsettings/7?file=game", json={"section": sec, "lines": []})
    assert r.status_code == 400


def test_modsettings_rejects_bad_lines(logged_client):
    for line in ["a\nb", "[Hack]"]:
        r = logged_client.put("/api/instances/inst1/modsettings/7", json={"section": "M", "lines": [line]})
        assert r.status_code == 400


def test_overrides_roundtrip_keeps_unparsed_lines(logged_client, fake_amp):
    fake_amp.settings["inst1"]["stacks"] = "nesmysl\n" + STACK
    body = logged_client.get("/api/instances/inst1/overrides").json()
    assert body["unparsed"] == ["nesmysl"] and body["stacks"][0]["max_quantity"] == 5
    assert logged_client.put("/api/instances/inst1/overrides", json=body).status_code == 200
    body["stacks"][0]["max_quantity"] = 9
    logged_client.put("/api/instances/inst1/overrides", json=body)
    assert "nesmysl" in fake_amp.written["inst1"]["stacks"] and "MaxItemQuantity=9" in fake_amp.written["inst1"]["stacks"]


def test_overrides_unparsed_deletion_and_stats(logged_client, fake_amp):
    fake_amp.settings["inst1"]["npc"] = "nesmysl"
    body = logged_client.get("/api/instances/inst1/overrides").json()
    body["unparsed"] = []
    body["stats"] = {"PlayerBaseStatMultipliers[0]": "1.5"}
    body["npc"] = [{"from_class": "A_C", "to_class": ""}]
    assert logged_client.put("/api/instances/inst1/overrides", json=body).status_code == 200
    w = fake_amp.written["inst1"]
    assert w["npc"] == 'NPCReplacements=(FromClassName="A_C",ToClassName="")' and w["PlayerBaseStatMultipliers[0]"] == "1.5"
    assert logged_client.get("/api/instances/inst1/overrides").json()["stats"] == {"PlayerBaseStatMultipliers[0]": "1.5"}
    body["stats"] = {"PlayerBaseStatMultipliers[0]": ""}
    logged_client.put("/api/instances/inst1/overrides", json=body)
    assert fake_amp.written["inst1"]["PlayerBaseStatMultipliers[0]"] == "1"  # vymazání = výchozí hodnota hry


def test_overrides_stats_defaults(logged_client, fake_amp):
    url = "/api/instances/inst1/overrides"
    s = fake_amp.settings["inst1"]
    s.update({"PerLevelStatsMultiplier_DinoTamed[0]": "0.20", "PerLevelStatsMultiplier_DinoTamed[8]": "1",
              "PlayerBaseStatMultipliers[1]": "1.0"})
    body = logged_client.get(url).json()
    # výchozí (i prázdné a "1.0" vs "1") se nevrací; stará hodnota 1 u ochočeného útoku je odchylka
    assert body["stats"] == {"PerLevelStatsMultiplier_DinoTamed[8]": "1"}
    assert body["stat_defaults"]["PerLevelStatsMultiplier_DinoTamed[8]"] == "0.17"
    assert logged_client.put(url, json=body).status_code == 200
    assert "inst1" not in fake_amp.written  # nic se nezměnilo, nic se nezapisuje
    body["stats"] = {}
    assert logged_client.put(url, json=body).status_code == 200
    assert fake_amp.written["inst1"] == {"PerLevelStatsMultiplier_DinoTamed[8]": "0.17"}


@pytest.mark.parametrize("value", ["0", "0.0", "0e3"])
def test_overrides_rejects_zero_per_level(logged_client, value):
    r = logged_client.put("/api/instances/inst1/overrides",
                          json={**FULL, "stats": {"PerLevelStatsMultiplier_DinoWild[0]": value}})
    assert r.status_code == 400 and "0.01" in r.json()["detail"]


def test_overrides_allows_zero_base(logged_client, fake_amp):
    r = logged_client.put("/api/instances/inst1/overrides", json={**FULL, "stats": {"PlayerBaseStatMultipliers[0]": "0"}})
    assert r.status_code == 200 and fake_amp.written["inst1"]["PlayerBaseStatMultipliers[0]"] == "0"


@pytest.mark.parametrize("patch", [
    {"stats": {"PlayerBaseStatMultipliers[0]": "-1"}}, {"stats": {"PlayerBaseStatMultipliers[0]": "nan"}},
    {"stats": {"PlayerBaseStatMultipliers[0]": "abc"}}, {"stats": {"PlayerBaseStatMultipliers[0]": "1_0"}},
    {"stats": {"PlayerBaseStatMultipliers[0]": "\u0661"}},
    {"npc": [{"from_class": "A", "to_class": "B\n[Evil]"}]},
    {"crafting": [{"item_class": "A", "resources": [{"resource_class": "R\nX", "amount": 1, "exact_type": False}]}]},
    {"stacks": [{"item_class": "A\n[/Script/Engine.GameSession]\nMaxPlayers=999\nX", "max_quantity": 1,
                 "ignore_multiplier": True}]}, {"stats": {"Neznamy[0]": "1"}},
    {"stacks": [{"item_class": 'A"', "max_quantity": 1, "ignore_multiplier": True}]},
    {"stacks": [{"item_class": "A", "max_quantity": "x", "ignore_multiplier": True}]},
    {"crafting": [{"item_class": "A"}]}, {"stacks": ["x"]},
])
def test_overrides_put_validation(logged_client, patch):
    r = logged_client.put("/api/instances/inst1/overrides", json={**FULL, **patch})
    assert r.status_code == 400 and "Neplatn" in r.json()["detail"]


def test_curseforge_down_returns_502(logged_client, fake_cf):
    fake_cf.fail = True
    r = logged_client.get("/api/curseforge/search?q=x")
    assert r.status_code == 502 and r.json()["detail"]


def test_curseforge_routes(logged_client):
    assert logged_client.get("/api/curseforge/search?q=test").json()["total"] == 1
    assert logged_client.get("/api/curseforge/categories").json() == [{"id": 1, "name": "Misc"}]
    d = logged_client.get("/api/curseforge/mods/893657").json()
    assert d["description_html"] and d["files"]
    assert logged_client.get("/api/curseforge/mods/1").status_code == 404


def test_gamedata(logged_client):
    assert logged_client.get("/api/gamedata/items?q=metal%20ingot").json()[0]["class_name"].endswith("MetalIngot_C")
    assert logged_client.get("/api/gamedata/creatures?q=").json() == []


def test_policy_validation_and_roundtrip(logged_client):
    url = "/api/instances/inst1/policy"
    p = logged_client.get(url).json()
    assert p["interval_min"] == 60 and p["auto_restart"] is False
    p["auto_restart"], p["interval_min"], p["warn_minutes"] = True, 120, [1, 5]
    assert logged_client.put(url, json=p).json()["warn_minutes"] == [5, 1]
    for patch in [{"interval_min": 30}, {"warn_minutes": []}, {"warn_minutes": [0]}, {"warn_minutes": [61]},
                  {"message": ""}, {"message": "x" * 201}, {"auto_restart": "yes"}]:
        assert logged_client.put(url, json={**p, **patch}).status_code == 400


def test_restart_endpoints(logged_client, fake_updates):
    url = "/api/instances/inst1/restart"
    assert logged_client.get(url).json()["active"] is False
    assert logged_client.post(url).status_code == 200 and fake_updates.restarts["inst1"] == "manual"
    assert logged_client.delete(url).json() == {"cancelled": True}
    fake_updates.can_start = False
    assert logged_client.post(url).status_code == 409


def test_index_404_without_file_and_served_with_it(client, monkeypatch, tmp_path):
    from companion import web
    monkeypatch.setattr(web, "STATIC_DIR", tmp_path)
    assert client.get("/").status_code == 404
    (tmp_path / "index.html").write_text("<p>ok</p>")
    assert client.get("/").text == "<p>ok</p>"


def test_overrides_put_requires_all_keys(logged_client, fake_amp):
    fake_amp.settings["inst1"]["stacks"] = STACK
    assert logged_client.put("/api/instances/inst1/overrides", json={"stacks": []}).status_code == 400
    assert "inst1" not in fake_amp.written


def test_validation_errors_are_czech(logged_client):
    r = logged_client.put("/api/instances/inst1/mods/order", json={"mod_ids": "x"})
    assert r.status_code == 422 and r.json() == {"detail": "Neplatná data požadavku"}
    assert logged_client.post("/api/instances/inst1/mods", json={"mod_id": 0}).status_code == 422


def test_service_account_failure_keeps_user_session(logged_client, fake_updates):
    from companion.amp import AmpAuthError
    fake_updates.start_error = AmpAuthError("login")
    r = logged_client.post("/api/instances/inst1/restart")
    assert r.status_code == 502 and "Servisní účet" in r.json()["detail"]
    assert logged_client.get("/api/instances").status_code == 200


def test_restart_get_active(logged_client, fake_updates):
    from datetime import datetime, timezone
    from companion.updates import RestartState
    fake_updates.state = RestartState(datetime(2026, 1, 1, tzinfo=timezone.utc), "manual")
    r = logged_client.get("/api/instances/inst1/restart").json()
    assert r == {"active": True, "ends_at": "2026-01-01T00:00:00+00:00", "reason": "manual", "last": None}
    fake_updates.last = (datetime(2026, 1, 1, tzinfo=timezone.utc), "RCON SaveWorld -> 'World Saved'")
    r = logged_client.get("/api/instances/inst1/restart").json()
    assert r["last"] == {"at": "2026-01-01T00:00:00+00:00", "message": "RCON SaveWorld -> 'World Saved'"}


def test_fake_mode_app(monkeypatch):
    from companion.web import build_app
    monkeypatch.setenv("COMPANION_FAKE", "1")
    c = TestClient(build_app())
    assert c.post("/api/login", json={"username": "x", "password": "y"}).status_code == 200
    names = [i["friendly_name"] for i in c.get("/api/instances").json()]
    assert names == ["ARK Test", "ARK Island"]
    assert c.get("/api/instances/demo1/mods").json()[0]["name"] == "Structures Plus (S+)"


def test_restart_and_policy_require_restart_permission(logged_client, fake_amp, fake_updates):
    url = "/api/instances/inst1/restart"
    p = logged_client.get("/api/instances/inst1/policy").json()
    fake_amp.permissions["Core.AppManagement.RestartApplication"] = False
    for r in (logged_client.post(url), logged_client.delete(url), logged_client.put("/api/instances/inst1/policy", json=p)):
        assert r.status_code == 403 and "oprávnění" in r.json()["detail"]
    assert fake_updates.restarts == {} and fake_updates.policies == {}
    assert logged_client.get(url).status_code == 200  # čtení stavu zůstává
    fake_amp.permissions["Core.AppManagement.RestartApplication"] = None  # AMP odpověď nedal: povolit
    assert logged_client.post(url).status_code == 200


@pytest.mark.parametrize("msg", ["a\nb", "a\rb", "a\tb", "a|b", "x\x7f"])
def test_policy_message_rejects_control_chars_and_pipe(logged_client, msg):
    url = "/api/instances/inst1/policy"
    p = logged_client.get(url).json()
    r = logged_client.put(url, json={**p, "message": msg})
    assert r.status_code == 400 and "řídicí" in r.json()["detail"]


def test_cookie_secure_only_over_https(client):
    r = client.post("/api/login", json={"username": "u", "password": "pw"})
    assert "secure" not in r.headers["set-cookie"].lower()
    r = client.post("https://testserver/api/login", json={"username": "u", "password": "pw"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_modsettings_section_from_first_line(logged_client, fake_amp):
    fake_amp.settings["inst1"]["modslist"] = "7"
    url = "/api/instances/inst1/modsettings/7?file=gus"
    r = logged_client.put(url, json={"section": " ", "lines": ["", "[MySection]", "A=1"]})
    assert r.status_code == 200 and r.json()["section"] == "MySection"
    assert fake_amp.written["inst1"]["modsettingsgus"] == "[MySection]\nA=1\n"
    assert logged_client.get(url).json()["section"] == "MySection"
    assert logged_client.put(url, json={"section": "", "lines": ["A=1"]}).status_code == 400
    assert logged_client.put(url, json={"section": "", "lines": ["[ServerSettings]", "A=1"]}).status_code == 400


def test_build_app_fails_fast_without_config(monkeypatch):
    from companion.web import build_app
    monkeypatch.delenv("COMPANION_FAKE", raising=False)
    for k in ("AMP_URL", "AMP_SERVICE_USER", "AMP_SERVICE_PASSWORD", "CURSEFORGE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AMP_URL", "http://amp")
    with pytest.raises(SystemExit) as e:
        build_app()
    msg = str(e.value.code)
    assert "AMP_SERVICE_USER" in msg and "CURSEFORGE_API_KEY" in msg and "AMP_URL" not in msg
