import json
from datetime import datetime, timedelta, timezone

import pytest

from companion.amp import AmpAuthError, AmpError, Instance, InstanceStatus
from companion.curseforge import CurseForgeError, Mod
from companion.rcon import RconError, RconNoReply
from companion.updates import InstancePolicy, UpdateService, compute_status

UTC = timezone.utc
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
PW = "rcon-secret-pw"


def mod(i=1, latest=None):
    return Mod(id=i, name="m", summary="", authors=[], logo_url=None, screenshots=[], download_count=0,
               date_modified=T0, categories=[], website_url="", latest_file_date=latest)


class FakeAmp:
    def __init__(self):
        self.running, self.started, self.state = True, T0, 20
        self.starts, self.kills = 0, 0
        self.console, self.restarts, self.expire = [], 0, 0
        self.restart_result = True
        self.settings = {"modslist": "1,2", "passivemodslist": "3", "disabledmodslist": "4"}
        self.sessions = []

    def _chk(self, s):
        self.sessions.append(s)
        if self.expire:
            self.expire -= 1
            raise AmpAuthError("expired")

    async def list_ark_instances(self, s):
        return [Instance("inst1", "A", True), Instance("inst2", "B", True)]

    async def get_settings(self, s, iid, fields):
        self._chk(s)
        return self.settings

    async def get_status(self, s, iid):
        self._chk(s)
        return InstanceStatus(self.running, self.started, self.state)

    async def send_console(self, s, iid, cmd):
        self.console.append(cmd)

    async def restart(self, s, iid):
        self.restarts += 1
        if self.restart_result:
            self.started = T0 + timedelta(hours=1)  # AMP really restarted: uptime reset
        return self.restart_result

    def hang(self):
        """As observed: Core/Restart accepted, AMP stuck in State 30 (not running, Uptime 0), ASA still up."""
        self.running, self.started, self.state = False, None, 30

    async def rcon_target(self, s, iid):
        return 27315, PW

    async def start(self, s, iid):
        self.starts += 1
        self.running, self.started, self.state = True, T0 + timedelta(hours=2), 20
        return False  # ADS proxy timeout: outcome unknown

    async def kill(self, s, iid):
        self.kills += 1
        self.running, self.started, self.state = False, None, 0


class FakeCF:
    def __init__(self):
        self.fail, self.asked = False, []

    async def get_mods(self, ids):
        self.asked.append(list(ids))
        if self.fail:
            raise CurseForgeError("x")
        return {i: mod(i, T0 + timedelta(hours=1)) for i in ids}


@pytest.fixture
def amp():
    return FakeAmp()


@pytest.fixture
def cf():
    return FakeCF()


@pytest.fixture
def svc(amp, cf, tmp_path):
    n = {"n": 0}
    sleeps = []

    async def factory():
        n["n"] += 1
        return f"s{n['n']}"

    async def sleep(sec):
        sleeps.append(sec)

    rc = FakeRcon(amp)
    s = UpdateService(amp, cf, factory, tmp_path / "policies.json", clock=lambda: T0, sleep=sleep, rcon=rc, rcon_host="h")
    s.sleeps, s.logins, s.rc = sleeps, n, rc
    return s


class FakeRcon:
    """ASA behind RCON: DoExit makes the process exit (AMP then shows State 0 unless `on_exit` says otherwise)."""
    def __init__(self, amp):
        self.amp, self.calls, self.fail = amp, [], {}

    def on_fail(self):
        pass

    def on_exit(self):
        self.amp.running, self.amp.started, self.amp.state = False, None, 0

    async def __call__(self, host, port, password, command, timeout):
        assert (host, port, password) == ("h", 27315, PW)
        self.calls.append(command)
        if command in self.fail:
            self.on_fail()
            raise self.fail[command]
        if command == "DoExit":
            self.on_exit()
            return "Exiting..."
        return "World Saved"


def test_compute_status():
    mods = {1: mod(latest=T0 + timedelta(hours=1)), 2: mod(latest=T0 - timedelta(hours=1)), 3: mod(latest=None)}
    assert compute_status([1, 2, 3, 4], mods, T0) == {1: "pending_restart", 2: "current", 3: "unknown", 4: "unknown"}
    assert compute_status([1], mods, None) == {1: "unknown"}
    assert compute_status([1], mods, T0.replace(tzinfo=None)) == {1: "pending_restart"}  # naivní = UTC


async def test_check_skips_disabled(svc, cf):
    assert await svc.check("inst1") == {1: "pending_restart", 2: "pending_restart", 3: "pending_restart"}
    assert cf.asked == [[1, 2, 3]]
    assert svc.last_status("inst1") and svc.last_checked("inst1") == T0


async def test_unknown_never_triggers_restart(svc, amp, cf):
    cf.fail = True
    svc.set_policy("inst1", InstancePolicy(auto_restart=True))
    await svc.tick_once()
    assert svc.last_status("inst1") == {1: "unknown", 2: "unknown", 3: "unknown"}
    assert amp.restarts == 0 and svc.restart_state("inst1") is None


async def test_tick_auto_restart_only_when_enabled(svc, amp):
    svc.set_policy("inst1", InstancePolicy(auto_restart=True))
    await svc.tick_once()
    await svc.wait_idle("inst1")
    await svc.wait_idle("inst2")
    assert amp.restarts == 1  # inst2 má auto_restart vypnutý


async def test_auto_restart_warns_then_restarts(svc, amp):
    assert await svc.start_restart("inst1", "auto")
    assert svc.restart_state("inst1").reason == "auto"
    await svc.wait_idle("inst1")
    assert amp.console == [f"ServerChat Restart serveru za {m} min kvuli aktualizaci modu." for m in (15, 10, 5, 1)]
    assert amp.restarts == 1
    assert svc.sleeps == [300, 300, 240, 60, 10]  # last: one verify poll sees the reset uptime
    assert svc.restart_state("inst1") is None


async def test_stop_during_countdown_prevents_restart(svc, amp):
    await svc.start_restart("inst1", "manual")
    assert await svc.start_restart("inst1", "manual") is False
    amp.running = False
    await svc.wait_idle("inst1")
    assert amp.restarts == 0 and amp.console == []


async def test_start_refused_when_not_running(svc, amp):
    amp.running = False
    assert await svc.start_restart("inst1", "manual") is False


async def test_cancel(svc, amp):
    await svc.start_restart("inst1", "manual")
    assert svc.cancel_restart("inst1") is True
    await svc.wait_idle("inst1")
    assert amp.restarts == 0 and svc.cancel_restart("inst1") is False


async def test_session_relogin_once(svc, amp):
    amp.expire = 1
    await svc.check("inst1")
    assert svc.logins["n"] == 2
    amp.expire = 2  # druhé selhání propadne
    with pytest.raises(AmpAuthError):
        await svc.check("inst1")


async def test_one_instance_failure_does_not_block(svc, amp):
    orig = amp.get_settings

    async def bad(s, iid, f):
        if iid == "inst1":
            raise RuntimeError("boom")
        return await orig(s, iid, f)

    amp.get_settings = bad
    await svc.tick_once()
    assert svc.last_status("inst1") is None and svc.last_status("inst2")


def test_policy_roundtrip_and_validation(svc, tmp_path):
    assert svc.get_policy("x") == InstancePolicy()
    svc.set_policy("x", InstancePolicy(auto_restart=True, interval_min=120, warn_minutes=[5, 1], message="a {time}"))
    assert svc.get_policy("x").interval_min == 120 and svc.get_policy("x").warn_minutes == [5, 1]
    assert svc.set_policy("x", InstancePolicy(interval_min=7)).interval_min == 60
    (tmp_path / "policies.json").write_text(json.dumps({"y": {"interval_min": 5, "auto_restart": "yes"}}))
    assert svc.get_policy("y") == InstancePolicy()
    (tmp_path / "policies.json").write_text("{broken")
    assert svc.get_policy("x") == InstancePolicy()


async def test_concurrent_start_only_one_countdown(svc, amp):
    import asyncio
    orig = amp.get_status

    async def slow(s, iid):
        await asyncio.sleep(0)
        return await orig(s, iid)

    amp.get_status = slow
    r = await asyncio.gather(svc.start_restart("inst1", "auto"), svc.start_restart("inst1", "manual"))
    assert sorted(r) == [False, True]
    await svc.wait_idle("inst1")
    assert amp.restarts == 1 and len(amp.console) == 4


async def test_stop_midway_prevents_restart(svc, amp):
    calls = []

    async def sleep(sec):
        calls.append(sec)
        if len(calls) == 2:
            amp.running = False

    svc.sleep = sleep
    await svc.start_restart("inst1", "manual")
    await svc.wait_idle("inst1")
    assert len(amp.console) == 2 and amp.restarts == 0


async def test_stop_during_last_sleep_prevents_restart(svc, amp):
    n = []

    async def sleep(sec):
        n.append(sec)
        if len(n) == 4:
            amp.running = False

    svc.sleep = sleep
    await svc.start_restart("inst1", "manual")
    await svc.wait_idle("inst1")
    assert len(amp.console) == 4 and amp.restarts == 0


async def test_console_error_clears_state_and_allows_new_start(svc, amp):
    async def boom(s, iid, cmd):
        raise RuntimeError("x")

    amp.send_console = boom
    await svc.start_restart("inst1", "manual")
    await svc.wait_idle("inst1")
    assert svc.restart_state("inst1") is None and amp.restarts == 0
    assert await svc.start_restart("inst1", "manual") is True
    await svc.wait_idle("inst1")


async def test_mixed_pending_and_unknown_still_restarts(svc, amp, cf):
    async def get_mods(ids):
        return {1: mod(1, T0 + timedelta(hours=1))}  # 2 a 3 chybí -> unknown

    cf.get_mods = get_mods
    svc.set_policy("inst1", InstancePolicy(auto_restart=True))
    await svc.tick_once()
    await svc.wait_idle("inst1")
    assert svc.last_status("inst1") == {1: "pending_restart", 2: "unknown", 3: "unknown"}
    assert amp.restarts == 1


def test_warn_minutes_deduped(svc):
    assert InstancePolicy.from_dict({"warn_minutes": [1, 5, 5, 15]}).warn_minutes == [15, 5, 1]


async def _unknown_restart(svc, amp, caplog, after_polls):
    amp.restart_result = False
    base = amp.get_status
    n = {"n": 0}

    async def status(s, iid):
        if amp.restarts:
            n["n"] += 1
            if after_polls is not None and n["n"] > after_polls:
                return InstanceStatus(True, T0 + timedelta(hours=1))  # reset uptime, after the request
        return await base(s, iid)

    amp.get_status = status
    with caplog.at_level("INFO"):
        await svc.start_restart("inst1", "manual")
        await svc.wait_idle("inst1")
    return n["n"]


async def test_unknown_restart_confirmed_by_reset_uptime(svc, amp, caplog):
    await _unknown_restart(svc, amp, caplog, after_polls=2)
    assert amp.restarts == 1 and svc.restart_state("inst1") is None
    assert "confirmed" in caplog.text and not [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]


async def test_unknown_restart_never_seen_again_is_recovered_not_restarted_twice(svc, amp, caplog):
    """Uptime never reset and the server still runs with the old uptime: AMP never acted, recover (no 2nd Core/Restart)."""
    polls = await _unknown_restart(svc, amp, caplog, after_polls=None)
    assert polls >= 30 and amp.restarts == 1 and svc.restart_state("inst1") is None
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.starts == 1


async def test_polling_survives_transient_error_and_blocks_cancel(svc, amp, caplog):
    amp.restart_result = False
    base, n, seen = amp.get_status, {"n": 0}, {}

    async def status(s, iid):
        if amp.restarts:
            n["n"] += 1
            seen["state"], seen["cancel"] = svc.restart_state(iid), svc.cancel_restart(iid)
            if n["n"] == 1:
                raise AmpError("blip")
            return InstanceStatus(True, T0 + timedelta(hours=1))
        return await base(s, iid)

    amp.get_status = status
    with caplog.at_level("INFO"):
        await svc.start_restart("inst1", "manual")
        await svc.wait_idle("inst1")
    assert n["n"] == 2 and seen == {"state": None, "cancel": False} and "confirmed" in caplog.text


async def _hung_restart(svc, amp, caplog):
    async def restart(s, iid):
        amp.restarts += 1
        amp.hang()
        return True

    amp.restart = restart
    with caplog.at_level("INFO"):
        await svc.start_restart("inst1", "manual")
        await svc.wait_idle("inst1")
    assert PW not in caplog.text
    return [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]


async def test_hung_restart_recovered_via_rcon_then_started(svc, amp, caplog):
    warnings = await _hung_restart(svc, amp, caplog)
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.kills == 0 and amp.starts == 1
    assert any("World Saved" in w for w in warnings) and any("Core/Start" in w for w in warnings)
    assert "confirmed" in svc.last_outcome("inst1")[1]


async def test_hung_restart_amp_restarts_by_itself_after_exit(svc, amp, caplog):
    def exit_and_amp_starts():
        amp.running, amp.started, amp.state = True, T0 + timedelta(minutes=10), 10

    svc.rc.on_exit = exit_and_amp_starts
    await _hung_restart(svc, amp, caplog)
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.starts == 0 and amp.kills == 0
    assert "confirmed" in svc.last_outcome("inst1")[1]


async def test_rcon_failure_falls_back_to_kill(svc, amp, caplog):
    svc.rc.fail["SaveWorld"] = RconError("RCON authentication failed (wrong admin password)")
    warnings = await _hung_restart(svc, amp, caplog)
    assert svc.rc.calls == ["SaveWorld"] and amp.kills == 1 and amp.starts == 1
    assert any("Core/Kill" in w and "may be lost" in w for w in warnings)


async def test_missing_rcon_target_falls_back_to_kill(svc, amp, caplog):
    async def no_target(s, iid):
        raise AmpError("RCON port or admin password not available")

    amp.rcon_target = no_target
    await _hung_restart(svc, amp, caplog)
    assert svc.rc.calls == [] and amp.kills == 1 and amp.starts == 1


async def test_exit_timeout_falls_back_to_kill(svc, amp, caplog):
    svc.rc.on_exit = lambda: None  # DoExit acknowledged, process never exits
    await _hung_restart(svc, amp, caplog)
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.kills == 1 and amp.starts == 1


async def test_saveworld_no_reply_still_sends_doexit(svc, amp, caplog):
    svc.rc.fail["SaveWorld"] = RconNoReply("no reply to SaveWorld (TimeoutError)")
    await _hung_restart(svc, amp, caplog)
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.kills == 0 and amp.starts == 1


async def test_doexit_without_reply_counts_as_sent(svc, amp, caplog):
    def no_reply_but_exits():
        svc.rc.on_exit_orig()
        raise RconNoReply("no reply to DoExit (IncompleteReadError)")

    svc.rc.on_exit_orig, svc.rc.on_exit = svc.rc.on_exit, no_reply_but_exits
    await _hung_restart(svc, amp, caplog)
    assert amp.kills == 0 and amp.starts == 1


async def test_failed_restart_without_hang_is_not_recovered(svc, amp, caplog):
    """Stopped (State 0, e.g. someone stopped it) or crashed (100) is not a hang: warn only, no RCON, no Kill/Start."""
    async def restart(s, iid):
        amp.restarts += 1
        amp.running, amp.started, amp.state = False, None, 100
        return True

    amp.restart = restart
    with caplog.at_level("INFO"):
        await svc.start_restart("inst1", "manual")
        await svc.wait_idle("inst1")
    assert svc.rc.calls == [] and amp.kills == 0 and amp.starts == 0
    assert [r.levelname for r in caplog.records if "not confirmed" in r.getMessage()] == ["WARNING"]


async def test_recover_called_directly_on_running_server(svc, amp, caplog):
    """The one-off live test path: recovery on a healthy server saves, exits and starts it again."""
    with caplog.at_level("INFO"):
        await svc.recover("inst1")
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.starts == 1 and amp.kills == 0
    assert PW not in caplog.text


def test_chat_message_folded_to_ascii():
    from companion.updates import _ascii
    assert _ascii("Restart za 5 min \u2013 kvůli módům ěščřžýáíé ÚŮ") == "Restart za 5 min - kvuli modum escrzyaie UU"


async def test_start_error_while_amp_starts_by_itself_is_still_verified(svc, amp, caplog):
    """AMP reports Stopped for a moment after the exit and starts the server itself; our Core/Start is refused."""
    async def start(s, iid):
        amp.starts += 1
        amp.running, amp.started, amp.state = True, T0 + timedelta(minutes=5), 10
        raise AmpError("Core/Start selhal: already running")

    amp.start = start
    await _hung_restart(svc, amp, caplog)
    assert amp.starts == 1 and amp.kills == 0 and "confirmed" in svc.last_outcome("inst1")[1]


def exit_soon(svc, amp):
    base, n = amp.get_status, {"left": None}

    def on_fail():
        n["left"] = 2

    async def status(s, iid):
        if n["left"] is not None:
            n["left"] -= 1
            if n["left"] == 0:
                svc.rc.on_exit()
        return await base(s, iid)

    svc.rc.on_fail, amp.get_status = on_fail, status


async def test_refused_rcon_while_asa_exits_on_its_own_is_not_killed(svc, amp, caplog):
    """Connection refused is what an ASA in mid-shutdown looks like: wait for the exit before any Core/Kill."""
    svc.rc.fail["SaveWorld"] = RconError("cannot connect to h:27315 (ConnectionRefusedError)")
    exit_soon(svc, amp)  # ASA is shutting down: still State 30 at the first read, State 0 a poll later
    await _hung_restart(svc, amp, caplog)
    assert amp.kills == 0 and amp.starts == 1 and "confirmed" in svc.last_outcome("inst1")[1]


async def test_refused_doexit_connect_waits_before_kill(svc, amp, caplog):
    svc.rc.fail["DoExit"] = RconError("cannot connect to h:27315 (ConnectionRefusedError)")
    exit_soon(svc, amp)
    await _hung_restart(svc, amp, caplog)
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.kills == 0 and amp.starts == 1


async def test_running_with_unknown_uptime_is_not_a_hang(svc, amp, caplog):
    async def restart(s, iid):
        amp.restarts += 1
        amp.running, amp.started, amp.state = True, None, 20  # Uptime unparseable
        return True

    amp.restart = restart
    with caplog.at_level("INFO"):
        await svc.start_restart("inst1", "manual")
        await svc.wait_idle("inst1")
    assert svc.rc.calls == [] and amp.kills == 0 and amp.starts == 0


async def test_stopping_state_is_recovered_without_start(svc, amp, caplog):
    """State 40 at the end: someone stopped it in AMP during the window, so exit it cleanly but do not start it."""
    async def restart(s, iid):
        amp.restarts += 1
        amp.running, amp.started, amp.state = False, None, 40
        return True

    amp.restart = restart
    with caplog.at_level("INFO"):
        await svc.start_restart("inst1", "manual")
        await svc.wait_idle("inst1")
    assert svc.rc.calls == ["SaveWorld", "DoExit"] and amp.kills == 0 and amp.starts == 0
    assert "not starting" in svc.last_outcome("inst1")[1]


async def test_exit_message_names_the_state(svc, amp, caplog):
    warnings = await _hung_restart(svc, amp, caplog)
    assert any("ASA exited, server stopped (AMP state 0)" in w for w in warnings)
    def exit_and_amp_starts():
        amp.running, amp.started, amp.state = True, T0 + timedelta(minutes=10), 10
    svc.rc.on_exit = exit_and_amp_starts
    caplog.clear()
    warnings = await _hung_restart(svc, amp, caplog)
    assert any("AMP is starting it again (AMP state 10)" in w for w in warnings)
