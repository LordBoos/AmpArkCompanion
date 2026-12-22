import asyncio
import base64
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from companion import amp as amp_mod
from companion.amp import AmpAuthError, AmpClient, AmpError, AmpInstanceUnavailable, AmpPermissionError, AmpSession, TEMPLATE_APP_CONFIG_ID
from companion.config import Settings

BASE = "http://ads.test:8080"
EXPIRED = {"Title": "Unauthorized Access", "Message": "You do not have permission to use this method (Core.GetSettingsSpec) at this time. This method requires the Session.Exists permission.", "StackTrace": "..."}


def inst(iid, name, app_id, running=False, state=0, manifest="x"):
    return {"InstanceID": iid, "FriendlyName": name, "Module": "GenericModule", "Running": running, "AppState": state,
            "DeploymentArgs": {"GenericModule.Meta.AppConfigId": app_id, "GenericModule.Meta.ConfigManifest": manifest}}


INSTANCES = [{"AvailableInstances": [
    {"InstanceID": "ads", "FriendlyName": "ADS01", "Module": "ADS", "Running": True, "AppState": -1, "DeploymentArgs": {}},
    inst("p1", "Palworld", "afacd4b2-eb92-4668-8068-9a9975651f54", True, 20),
    inst("a1", "ARK Test", TEMPLATE_APP_CONFIG_ID, True, 20, "ark-sa-companionconfig.json"),
    inst("a2", "ARK Off", "other-id", False, 0, "ark-sa-companionconfig.json"),
]}]
SPEC = {"ARK SA": [
    {"Name": "Mods", "Node": "Meta.GenericModule.modslist", "CurrentValue": "1,2", "ValType": "String"},
    {"Name": "Use mods", "Node": "Meta.GenericModule.mods", "CurrentValue": True, "ValType": "Boolean"},
]}


@pytest.fixture
async def amp():
    async with httpx.AsyncClient() as http:
        yield AmpClient(BASE, http)


@pytest.fixture
def mock():
    with respx.mock(base_url=BASE, assert_all_called=False) as m:
        m.post("/API/Core/Login").respond(json={"result": 10, "success": True, "sessionID": "sid-1", "userInfo": {}})
        m.post("/API/ADSModule/GetInstances").respond(json=INSTANCES)
        m.post("/API/ADSModule/ManageInstance", name="manage").respond(json={"Status": True, "Result": "tok-1"})
        m.post(url__regex=r"/API/ADSModule/Servers/[^/]+/API/Core/Login$", name="ilogin").respond(
            json={"result": 10, "success": True, "sessionID": "isid-1"})
        yield m


@pytest.fixture
def session():
    return AmpSession("sid-1", "svc")


def body(call):
    return json.loads(call.request.content)


def b64(text):
    return base64.b64encode(text.encode()).decode()


async def test_login_and_list_filters_template(amp, mock):
    s = await amp.login("svc", "pw")
    assert s == AmpSession("sid-1", "svc")
    assert body(mock.calls.last)["password"] == "pw"
    instances = await amp.list_ark_instances(s)
    assert [(i.instance_id, i.running) for i in instances] == [("a1", True), ("a2", False)]
    assert body(mock.calls.last)["SESSIONID"] == "sid-1"


async def test_list_only_matches_app_config_id_or_manifest(amp, mock, session):
    names = [i.friendly_name for i in await amp.list_ark_instances(session)]
    assert "Palworld" not in names and "ADS01" not in names


async def test_login_failure(amp, mock):
    mock.post("/API/Core/Login").respond(json={"result": 0, "success": False, "sessionID": None})
    with pytest.raises(AmpAuthError):
        await amp.login("svc", "bad")


async def test_get_settings(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=SPEC)
    assert await amp.get_settings(session, "a1", ["modslist", "mods", "nope"]) == {"modslist": "1,2", "mods": "true"}


async def test_set_settings_sends_node_names(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=SPEC)
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/SetConfigs").respond(json=True)
    await amp.set_settings(session, "a1", {"modslist": "1,2,3"})
    assert body(r.calls.last) == {"data": {"Meta.GenericModule.modslist": "1,2,3"}, "SESSIONID": "isid-1"}


async def test_set_unknown_field_raises(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=SPEC)
    with pytest.raises(AmpError):
        await amp.set_settings(session, "a1", {"zzz": "1"})


async def test_expired_session_raises_auth_error(amp, mock, session):
    mock.post("/API/ADSModule/Servers/inst1/API/Core/GetSettingsSpec").respond(json=EXPIRED)
    with pytest.raises(AmpAuthError):
        await amp.get_settings(session, "inst1", ["modslist"])


UNAVAILABLE = {"Title": "Instance Unavailable", "Message": "The requested instance is not available at this time.", "StackTrace": None}


async def test_stopped_instance_status_is_not_running(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json=UNAVAILABLE)
    st = await amp.get_status(session, "a1")
    assert not st.running and st.started_at is None


async def test_status_non_dict_body_raises(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json=None)
    with pytest.raises(AmpError):
        await amp.get_status(session, "a1")


async def test_read_file_on_stopped_instance_raises_unavailable(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/FileManagerPlugin/ReadFileChunk").respond(json=UNAVAILABLE)
    with pytest.raises(AmpInstanceUnavailable):
        await amp.read_file(session, "a1", "Game.ini")


async def test_permission_denied_is_not_auth_error(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/Restart").respond(json={
        "Title": "Unauthorized Access",
        "Message": "You do not have permission to use this method (Core.Restart). This method requires the Core.AppManagement.RestartApplication permission.",
        "StackTrace": None})
    with pytest.raises(AmpPermissionError) as e:
        await amp.restart(session, "a1")
    assert not isinstance(e.value, AmpAuthError)


@pytest.mark.parametrize("status,exc", [(401, AmpAuthError), (403, AmpPermissionError), (500, AmpError)])
async def test_http_status_mapping(amp, mock, session, status, exc):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(status)
    with pytest.raises(exc):
        await amp.get_settings(session, "a1", ["modslist"])


async def test_non_json_body_is_amp_error(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(200, text="<html>proxy</html>")
    with pytest.raises(AmpError):
        await amp.get_settings(session, "a1", ["modslist"])


async def test_suffix_collision_prefers_generic_node(amp, mock, session):
    spec = {"A": [{"Node": "RCONPlugin.Server.Port", "CurrentValue": 1}, {"Node": "Meta.GenericModule.Port", "CurrentValue": 2}]}
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=spec)
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/SetConfigs").respond(json=True)
    assert await amp.get_settings(session, "a1", ["Port"]) == {"Port": "2"}
    await amp.set_settings(session, "a1", {"Port": "5"})
    assert body(r.calls.last)["data"] == {"Meta.GenericModule.Port": "5"}


async def test_ambiguous_suffix_raises(amp, mock, session):
    spec = {"A": [{"Node": "Foo.Bar.Name", "CurrentValue": 1}, {"Node": "Baz.Name", "CurrentValue": 2}]}
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=spec)
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/SetConfigs").respond(json=True)
    with pytest.raises(AmpError):
        await amp.set_settings(session, "a1", {"Name": "x"})
    assert not r.called


async def test_read_file_multi_chunk_and_exact_boundary(amp, mock, session, monkeypatch):
    monkeypatch.setattr(amp_mod, "FILE_CHUNK", 4)
    r = mock.post("/API/ADSModule/Servers/a1/API/FileManagerPlugin/ReadFileChunk")
    r.side_effect = [httpx.Response(200, json={"Status": True, "Result": b64(x)}) for x in ("abcd", "efgh", "ij", "")]
    assert await amp.read_file(session, "a1", "f") == "abcdefghij"
    assert [body(c)["Offset"] for c in r.calls] == [0, 4, 8, 10]
    n = len(r.calls)
    r.side_effect = [httpx.Response(200, json={"Status": True, "Result": b64(x)}) for x in ("abcd", "")]
    assert await amp.read_file(session, "a1", "f") == "abcd"
    assert [body(c)["Offset"] for c in list(r.calls)[n:]] == [0, 4]


async def test_read_file(amp, mock, session):
    r = mock.post("/API/ADSModule/Servers/a1/API/FileManagerPlugin/ReadFileChunk")
    r.side_effect = [httpx.Response(200, json={"Status": True, "Result": b64(x)}) for x in ("[x]\nA=ěš\n", "")]
    assert await amp.read_file(session, "a1", "ShooterGame/Saved/Config/WindowsServer/Game.ini") == "[x]\nA=ěš\n"
    assert body(r.calls[0])["Filename"].endswith("Game.ini") and body(r.calls[0])["Offset"] == 0


async def test_read_missing_file_returns_none(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/FileManagerPlugin/ReadFileChunk").respond(json={"Status": False, "Reason": "not found"})
    assert await amp.read_file(session, "a1", "nope.ini") is None


async def test_console_and_restart(amp, mock, session):
    c = mock.post("/API/ADSModule/Servers/a1/API/Core/SendConsoleMessage").respond(json=None)
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/Restart").respond(json={"Status": True, "Reason": "", "Result": None})
    await amp.send_console(session, "a1", "saveworld")
    await amp.restart(session, "a1")
    assert body(c.calls.last)["message"] == "saveworld" and r.called


async def test_restart_failure(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/Restart").respond(json={"Status": False, "Reason": "busy"})
    with pytest.raises(AmpError):
        await amp.restart(session, "a1")


async def test_restart_proxy_timeout_is_unknown_outcome(amp, mock, session):
    unavailable = {"Title": "Instance Unavailable", "Message": "The instance is unavailable", "StackTrace": ""}
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/Restart").respond(json=unavailable)
    assert await amp.restart(session, "a1") is False
    r.side_effect = httpx.ReadTimeout("slow")
    assert await amp.restart(session, "a1") is False
    for exc in (httpx.ConnectError("down"), httpx.ConnectTimeout("no route")):
        r.side_effect = exc
        with pytest.raises(AmpError):
            await amp.restart(session, "a1")


async def test_restart_errors_in_instance_login_propagate(amp, mock, session):
    mock.routes["manage"].respond(json={"Status": False, "Reason": "Instance is not running"})
    with pytest.raises(AmpInstanceUnavailable):
        await amp.restart(session, "a1")
    mock.routes["manage"].side_effect = httpx.ReadTimeout("slow")
    with pytest.raises(AmpError):
        await amp.restart(AmpSession("sid-1", "u"), "a1")


async def test_restart_uses_long_timeout(amp, mock, session):
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/Restart").respond(json={"Status": True})
    assert await amp.restart(session, "a1") is True
    assert r.calls.last.request.extensions["timeout"]["read"] == 45.0


async def test_status_uptime(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json={"State": 20, "Uptime": "1:19:08:44", "Metrics": {}})
    st = await amp.get_status(session, "a1")
    assert st.running
    expected = datetime.now(timezone.utc) - timedelta(days=1, hours=19, minutes=8, seconds=44)
    assert abs(st.started_at - expected) < timedelta(seconds=5)


async def test_status_stopped(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json={"State": 0, "Uptime": "0:00:00:00"})
    st = await amp.get_status(session, "a1")
    assert not st.running and st.started_at is None


def test_settings_from_env():
    s = Settings.from_env({"AMP_URL": "http://x/", "AMP_SERVICE_USER": "u", "AMP_SERVICE_PASSWORD": "p", "CURSEFORGE_API_KEY": "k"})
    assert s.amp_url == "http://x" and s.data_dir == "/mnt/storage/ark-companion"


async def test_null_message_does_not_crash(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(
        json={"Title": "Unauthorized Access", "Message": None, "StackTrace": None})
    with pytest.raises(AmpPermissionError):
        await amp.get_settings(session, "a1", ["modslist"])
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json={"Title": "Oops", "Message": None})
    with pytest.raises(AmpError, match="Oops"):
        await amp.get_settings(session, "a1", ["modslist"])


async def test_list_current_value_joined(amp, mock, session):
    spec = {"A": [{"Node": "Meta.GenericModule.stacks", "CurrentValue": ["a", "b"]}]}
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=spec)
    assert await amp.get_settings(session, "a1", ["stacks"]) == {"stacks": "a\nb"}


PERM = "/API/ADSModule/Servers/a1/API/Core/CurrentSessionHasPermission"
DENIED = {"Title": "Unauthorized Access", "Message": "requires X", "StackTrace": None}


@pytest.mark.parametrize("resp,expected", [
    ({"json": True}, True), ({"json": False}, False), ({"json": DENIED}, False),
    ({"json": None}, None), ({"json": UNAVAILABLE}, None), ({"status_code": 404}, None),
])
async def test_has_permission(amp, mock, session, resp, expected):
    r = mock.post(PERM).respond(**resp)
    assert await amp.has_permission(session, "a1", "Core.AppManagement.RestartApplication") is expected
    assert body(r.calls.last)["PermissionNode"] == "Core.AppManagement.RestartApplication"


async def test_has_permission_expired_session_raises(amp, mock, session):
    mock.post(PERM).respond(json=EXPIRED)
    with pytest.raises(AmpAuthError):
        await amp.has_permission(session, "a1", "x")


async def test_instance_session_via_manage_instance(amp, mock, session):
    st = mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json={"State": 0, "Uptime": "0:00:00:00"})
    await amp.get_status(session, "a1")
    await amp.get_status(session, "a1")
    assert body(mock["manage"].calls.last) == {"InstanceId": "a1", "SESSIONID": "sid-1"}
    assert body(mock["ilogin"].calls.last) == {"username": "svc", "password": "", "token": "tok-1", "rememberMe": False,
                                               "SESSIONID": "sid-1"}
    assert mock["manage"].call_count == 1 and body(st.calls.last)["SESSIONID"] == "isid-1"


async def test_instance_session_renewed_once_after_instance_restart(amp, mock, session):
    st = mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus")
    mock["ilogin"].side_effect = [httpx.Response(200, json={"success": True, "sessionID": f"isid-{n}"}) for n in (1, 2)]
    st.side_effect = [httpx.Response(200, json=EXPIRED), httpx.Response(200, json={"State": 0, "Uptime": "0:00:00:00"})]
    assert not (await amp.get_status(session, "a1")).running
    assert mock["manage"].call_count == 2
    assert [body(c)["SESSIONID"] for c in st.calls] == ["isid-1", "isid-2"]  # renewal really switched to the new SID


@pytest.mark.parametrize("reason,exc", [("The specified instance is not running", AmpInstanceUnavailable),
                                        ("You do not have permission to manage this instance", AmpPermissionError)])
async def test_manage_instance_failure(amp, mock, session, reason, exc):
    mock.post("/API/ADSModule/ManageInstance").respond(json={"Status": False, "Result": None, "Reason": reason})
    with pytest.raises(exc):
        await amp.read_file(session, "a1", "x")
    if exc is AmpInstanceUnavailable:  # zastavená instance = neběží, ne chyba
        assert not (await amp.get_status(session, "a1")).running


async def test_list_field_written_as_json_array(amp, mock, session):
    spec = {"A": [{"Node": "Meta.GenericModule.stacks", "CurrentValue": [], "ValType": "List<string>"}]}
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=spec)
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/SetConfigs").respond(json=True)
    await amp.set_settings(session, "a1", {"stacks": "a=1\n\nb=2\n"})
    assert body(r.calls.last)["data"] == {"Meta.GenericModule.stacks": '["a=1", "", "b=2"]'}
    await amp.set_settings(session, "a1", {"stacks": ""})
    assert body(r.calls.last)["data"] == {"Meta.GenericModule.stacks": "[]"}


async def test_concurrent_first_calls_create_one_instance_session(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json={"State": 0, "Uptime": "0:00:00:00"})
    await asyncio.gather(*[amp.get_status(session, "a1") for _ in range(5)])
    assert mock["manage"].call_count == 1 and mock["ilogin"].call_count == 1


async def test_renewal_keeps_newer_sid_of_concurrent_caller(amp, mock, session):
    session.instances["a1"] = "old"
    st = mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus")

    def reply(request):
        if json.loads(request.content)["SESSIONID"] == "old":
            session.instances["a1"] = "new"  # another caller already renewed
            return httpx.Response(200, json=EXPIRED)
        return httpx.Response(200, json={"State": 0, "Uptime": "0:00:00:00"})
    st.side_effect = reply
    await amp.get_status(session, "a1")
    assert session.instances["a1"] == "new" and mock["manage"].call_count == 0


async def test_logout_logs_out_instance_sessions_then_ads(amp, mock, session):
    session.instances.update({"a1": "isid-a", "a2": "isid-b"})
    out = mock.post(url__regex=r"/API/ADSModule/Servers/a\d/API/Core/Logout$")
    out.side_effect = [httpx.Response(200, json=EXPIRED), httpx.Response(200)]  # errors are ignored
    ads = mock.post("/API/Core/Logout").respond(200)
    await amp.logout(session)
    assert sorted(body(c)["SESSIONID"] for c in out.calls) == ["isid-a", "isid-b"]
    assert ads.called and session.instances == {}


async def test_proxied_login_failure_is_permission_error(amp, mock, session):
    mock["ilogin"].respond(json={"result": 0, "success": False, "sessionID": None})
    with pytest.raises(AmpPermissionError):
        await amp.get_status(session, "a1")


async def test_manage_instance_auth_error_propagates_without_retry(amp, mock, session):
    mock["manage"].respond(json=EXPIRED)
    with pytest.raises(AmpAuthError):
        await amp.get_status(session, "a1")
    assert mock["manage"].call_count == 1


async def test_list_detected_by_value_when_valtype_is_not_list(amp, mock, session):
    spec = {"A": [{"Node": "Meta.GenericModule.stacks", "CurrentValue": ["x"], "ValType": "String"}]}
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=spec)
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/SetConfigs").respond(json=True)
    await amp.set_settings(session, "a1", {"stacks": "a=1\nb=2"})
    assert body(r.calls.last)["data"] == {"Meta.GenericModule.stacks": '["a=1", "b=2"]'}


async def test_list_field_crlf(amp, mock, session):
    spec = {"A": [{"Node": "Meta.GenericModule.stacks", "CurrentValue": [], "ValType": "List<string>"}]}
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json=spec)
    r = mock.post("/API/ADSModule/Servers/a1/API/Core/SetConfigs").respond(json=True)
    await amp.set_settings(session, "a1", {"stacks": "a=1\r\nb=2\r\n"})
    assert body(r.calls.last)["data"] == {"Meta.GenericModule.stacks": '["a=1", "b=2"]'}


async def test_read_file_stops_on_empty_chunk_even_if_short_chunks(amp, mock, session, monkeypatch):
    monkeypatch.setattr(amp_mod, "FILE_CHUNK", 4)
    r = mock.post("/API/ADSModule/Servers/a1/API/FileManagerPlugin/ReadFileChunk")
    r.side_effect = [httpx.Response(200, json={"Status": True, "Result": b64(x)}) for x in ("ab", "cd", "")]
    assert await amp.read_file(session, "a1", "f") == "abcd"  # server may return fewer bytes than requested


async def test_read_file_iteration_guard(amp, mock, session, monkeypatch):
    monkeypatch.setattr(amp_mod, "MAX_CHUNKS", 3)
    mock.post("/API/ADSModule/Servers/a1/API/FileManagerPlugin/ReadFileChunk").respond(json={"Status": True, "Result": b64("x")})
    with pytest.raises(AmpError):
        await amp.read_file(session, "a1", "f")


async def test_status_keeps_raw_state(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json={"State": 30, "Uptime": "0:00:00:00"})
    st = await amp.get_status(session, "a1")
    assert st.state == 30 and not st.running and st.started_at is None


async def test_rcon_target_port_from_status_and_password_from_settings(amp, mock, session):
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json={"State": 30, "Uptime": "0:00:00:00", "Ports": [
        {"Name": "Game Port", "Port": 27313}, {"Name": "RCON Port", "Port": 27315}]})
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json={"Security": [
        {"Node": "GenericModule.App.RemoteAdminPassword", "CurrentValue": "pw", "ValType": "String"}]})
    assert await amp.rcon_target(session, "a1") == (27315, "pw")


async def test_rcon_target_missing_password_or_port(amp, mock, session):
    st = mock.post("/API/ADSModule/Servers/a1/API/Core/GetStatus").respond(json={"State": 30, "Ports": [{"Name": "RCON Port", "Port": 1}]})
    mock.post("/API/ADSModule/Servers/a1/API/Core/GetSettingsSpec").respond(json={"Security": []})  # no permission
    with pytest.raises(AmpError):
        await amp.rcon_target(session, "a1")
    st.respond(json={"State": 30, "Ports": []})
    with pytest.raises(AmpError):
        await amp.rcon_target(session, "a1")


async def test_start_and_kill(amp, mock, session):
    s = mock.post("/API/ADSModule/Servers/a1/API/Core/Start").respond(json={"Status": True})
    k = mock.post("/API/ADSModule/Servers/a1/API/Core/Kill").respond(json=None)
    assert await amp.start(session, "a1") is True
    assert s.calls.last.request.extensions["timeout"]["read"] == 45.0
    s.respond(json={"Title": "Instance Unavailable", "Message": "x", "StackTrace": ""})  # ADS 30 s proxy timeout
    assert await amp.start(session, "a1") is False
    s.respond(json={"Status": False, "Reason": "already running"})
    with pytest.raises(AmpError):
        await amp.start(session, "a1")
    await amp.kill(session, "a1")
    assert k.called


def test_rcon_host_defaults_to_amp_host():
    env = {"AMP_URL": "http://192.168.0.103:8080/", "AMP_SERVICE_USER": "u", "AMP_SERVICE_PASSWORD": "p", "CURSEFORGE_API_KEY": "k"}
    assert Settings.from_env(env).rcon_host == "192.168.0.103"
    assert Settings.from_env({**env, "RCON_HOST": "host.containers.internal"}).rcon_host == "host.containers.internal"
