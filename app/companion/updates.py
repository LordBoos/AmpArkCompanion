"""Kontrola aktualizací CurseForge módů na ARK instancích v AMP a restart s varováním ve hře."""
import asyncio
import json
import logging
import os
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Literal

from .amp import AmpAuthError, AmpError, AmpClient, AmpSession, InstanceStatus
from .curseforge import CurseForge, CurseForgeError, Mod
from .modstate import FIELD_DISABLED, FIELD_ENABLED, FIELD_PASSIVE, read_mods
from .rcon import RconError, RconNoReply, rcon as rcon_command

log = logging.getLogger(__name__)

ModStatus = Literal["current", "pending_restart", "unknown"]
INTERVALS = (60, 120, 240)
VERIFY_STEP, VERIFY_POLLS = 10, 30  # 5 min
EXIT_POLLS, KILL_POLLS = 18, 6  # 3 min for ASA to exit after DoExit, 1 min after Core/Kill
REFUSED_POLLS = 6  # 1 min: a refused RCON connection may just be an ASA that is already shutting down
SAVE_TIMEOUT, RCON_TIMEOUT = 120, 15  # s; a large world saves in seconds, 120 s is generous
HUNG_STATES = {30, 40}  # AMP Restarting / Stopping
EXITED_STATES = {0, 100}  # Stopped / Failed (AMP does not start an app that exited on its own)
DEFAULT_MESSAGE = "Restart serveru za {time} min kvůli aktualizaci módů."


def _ascii(text: str) -> str:
    """AMP sends RCON as ASCII ('?' for anything else) and ASA garbles raw UTF-8, so fold diacritics."""
    out = []
    for c in unicodedata.normalize("NFKD", text):
        if ord(c) < 128:
            out.append(c)
        elif unicodedata.category(c) == "Pd":
            out.append("-")
    return "".join(out)


def _utc(d: datetime | None) -> datetime | None:
    # naivní čas bereme jako UTC
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def compute_status(mod_ids: list[int], mods: dict[int, Mod], started_at: datetime | None) -> dict[int, ModStatus]:
    start = _utc(started_at)
    out: dict[int, ModStatus] = {}
    for i in mod_ids:
        m = mods.get(i)
        latest = _utc(m.latest_file_date) if m else None
        out[i] = "unknown" if start is None or latest is None else ("pending_restart" if latest > start else "current")
    return out


@dataclass
class InstancePolicy:
    auto_restart: bool = False
    interval_min: int = 60
    warn_minutes: list[int] = field(default_factory=lambda: [15, 10, 5, 1])
    message: str = DEFAULT_MESSAGE

    @classmethod
    def from_dict(cls, d: dict) -> "InstancePolicy":
        p = cls()
        if isinstance(d.get("auto_restart"), bool):
            p.auto_restart = d["auto_restart"]
        if d.get("interval_min") in INTERVALS:
            p.interval_min = d["interval_min"]
        w = d.get("warn_minutes")
        if isinstance(w, list) and w and all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in w):
            p.warn_minutes = sorted(set(w), reverse=True)
        if isinstance(d.get("message"), str) and d["message"]:
            p.message = d["message"]
        return p


@dataclass
class RestartState:
    ends_at: datetime
    reason: str


class UpdateService:
    def __init__(self, amp: AmpClient, cf: CurseForge, service_session_factory, store: Path,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc), sleep=asyncio.sleep,
                 rcon=rcon_command, rcon_host: str = ""):
        self.amp, self.cf, self.factory, self.store = amp, cf, service_session_factory, Path(store)
        self.clock, self.sleep, self.rcon, self.rcon_host = clock, sleep, rcon, rcon_host
        self._last: dict[str, tuple[datetime, str]] = {}
        self._session: AmpSession | None = None
        self._status: dict[str, dict[int, ModStatus]] = {}
        self._checked_at: dict[str, datetime] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._restarts: dict[str, RestartState] = {}
        self._verifying: set[str] = set()

    # --- policy ---
    def _load(self) -> dict:
        try:
            d = json.loads(self.store.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def get_policy(self, instance_id: str) -> InstancePolicy:
        d = self._load().get(instance_id)
        return InstancePolicy.from_dict(d) if isinstance(d, dict) else InstancePolicy()

    def set_policy(self, instance_id: str, policy: InstancePolicy) -> InstancePolicy:
        policy = InstancePolicy.from_dict(asdict(policy))  # validace
        data = self._load()
        data[instance_id] = asdict(policy)
        self.store.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.store.with_name(self.store.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, self.store)
        return policy

    # --- AMP s jedním opakováním po vypršelé session ---
    async def _amp(self, fn, *args):
        if self._session is None:
            self._session = await self.factory()
        try:
            return await fn(self._session, *args)
        except AmpAuthError:
            self._session = await self.factory()
            return await fn(self._session, *args)

    # --- kontrola ---
    def last_status(self, instance_id: str) -> dict[int, ModStatus] | None:
        return self._status.get(instance_id)

    def last_checked(self, instance_id: str) -> datetime | None:
        return self._checked_at.get(instance_id)

    async def check(self, instance_id: str) -> dict[int, ModStatus]:
        settings = await self._amp(self.amp.get_settings, instance_id, [FIELD_ENABLED, FIELD_PASSIVE, FIELD_DISABLED])
        ids = [e.mod_id for e in read_mods(settings) if e.state != "disabled"]
        status = await self._amp(self.amp.get_status, instance_id)
        try:
            mods = await self.cf.get_mods(ids) if ids else {}
        except CurseForgeError as e:
            log.warning("CurseForge nedostupný (%s): %s", instance_id, e)
            mods = {}
        res = compute_status(ids, mods, status.started_at)
        self._status[instance_id] = res
        self._checked_at[instance_id] = self.clock()
        return res

    # --- odpočet a restart ---
    async def start_restart(self, instance_id: str, reason: Literal["auto", "manual"]) -> bool:
        t = self._tasks.get(instance_id)
        if t and not t.done():
            return False
        if not (await self._amp(self.amp.get_status, instance_id)).running:
            return False
        t = self._tasks.get(instance_id)  # znovu po await: mezitím mohl odpočet začít jinde
        if t and not t.done():
            return False
        p = self.get_policy(instance_id)
        warns = sorted(p.warn_minutes, reverse=True)
        self._restarts[instance_id] = RestartState(self.clock() + timedelta(minutes=warns[0]), reason)
        self._tasks[instance_id] = asyncio.create_task(self._countdown(instance_id, warns, p.message))
        return True

    async def _countdown(self, iid: str, warns: list[int], message: str) -> None:
        try:
            steps = [(m, m - (warns[k + 1] if k + 1 < len(warns) else 0)) for k, m in enumerate(warns)]
            for minutes, wait in steps:
                if not (await self._amp(self.amp.get_status, iid)).running:
                    return
                await self._amp(self.amp.send_console, iid, "ServerChat " + _ascii(message.replace("{time}", str(minutes))))
                await self.sleep(wait * 60)
            if (await self._amp(self.amp.get_status, iid)).running:
                requested = self.clock()
                # Status True only means AMP accepted it: a dead AMP RCON link leaves it stuck in Restarting
                await self._amp(self.amp.restart, iid)
                await self._verify_restart(iid, requested)
        except Exception:
            log.exception("Odpočet restartu %s selhal", iid)
        finally:
            self._restarts.pop(iid, None)

    def _step(self, iid: str, msg: str, level=logging.WARNING) -> None:
        """Log a restart step (never with secrets) and keep it as the last outcome shown in the app."""
        log.log(level, "Restart %s: %s", iid, msg)
        self._last[iid] = (self.clock(), msg)

    def last_outcome(self, instance_id: str) -> tuple[datetime, str] | None:
        return self._last.get(instance_id)

    async def _wait(self, iid: str, done, polls: int) -> tuple[bool, InstanceStatus | None]:
        """Poll GetStatus every VERIFY_STEP s until done(status); returns (done, last status seen)."""
        last = None
        for _ in range(polls):
            await self.sleep(VERIFY_STEP)
            try:
                last = await self._amp(self.amp.get_status, iid)
            except AmpError:
                continue
            if done(last):
                return True, last
        return False, last

    @staticmethod
    def _restarted(since: datetime):
        return lambda st: st.running and st.started_at is not None and _utc(st.started_at) > since

    async def _verify_restart(self, iid: str, requested: datetime) -> None:
        """Confirm the restart (running server with a reset uptime); recover it if AMP hangs."""
        self._restarts.pop(iid, None)  # the restart was sent: no stale countdown, not cancellable any more
        self._verifying.add(iid)
        try:
            ok, last = await self._wait(iid, self._restarted(requested), VERIFY_POLLS)
            if ok:
                self._step(iid, "confirmed (uptime reset)", logging.INFO)
            elif last is not None and (last.state in HUNG_STATES or (last.running and last.started_at is not None)):
                # stuck in Restarting/Stopping, or still up with the old uptime: AMP never got ASA to exit
                self._step(iid, f"not confirmed within {VERIFY_POLLS * VERIFY_STEP} s, AMP state {last.state}: "
                                "recovering via own RCON")
                # the app never sends Stop: Stopping means someone stopped it in AMP, so do not start it again
                await self.recover(iid, start=last.state != 40)
            else:
                self._step(iid, f"not confirmed (server not seen running again within {VERIFY_POLLS * VERIFY_STEP} s, "
                                f"AMP state {last.state if last else 'unknown'}), no recovery attempted")
        finally:
            self._verifying.discard(iid)

    async def recover(self, iid: str, start: bool = True) -> None:
        """Recover a hung AMP restart: SaveWorld + DoExit over own RCON, Core/Kill as last resort, then Core/Start
        (only if `start`) unless AMP starts the server by itself. Every step is logged at WARNING."""
        since = self.clock()
        gone = lambda st: st.state in EXITED_STATES or self._restarted(since)(st)  # noqa: E731
        try:
            exited = await self._rcon_exit(iid, gone)
            if not exited:
                st = await self._amp(self.amp.get_status, iid)
                if not gone(st):
                    self._step(iid, "Core/Kill (unsaved progress since the last save may be lost)")
                    await self._amp(self.amp.kill, iid)
                    if not (await self._wait(iid, gone, KILL_POLLS))[0]:
                        self._step(iid, "recovery failed: server did not stop after Core/Kill")
                        return
            st = await self._amp(self.amp.get_status, iid)
            if self._restarted(since)(st):
                self._step(iid, "confirmed: AMP started the server again by itself")
                return
            if not start:
                self._step(iid, f"server stopped (AMP state {st.state}); it was being stopped in AMP, not starting it")
                return
            self._step(iid, f"server stopped (AMP state {st.state}), sending Core/Start")
            try:  # False = ADS proxy timeout, outcome unknown: verified below
                await self._amp(self.amp.start, iid)
            except AmpError as e:  # e.g. AMP is already starting it by itself: still verify
                self._step(iid, f"Core/Start answered with an error ({e}), verifying anyway")
            ok, last = await self._wait(iid, self._restarted(since), VERIFY_POLLS)
            self._step(iid, "confirmed after recovery (uptime reset)" if ok else
                       f"recovery failed: server not running after Core/Start (AMP state {last.state if last else 'unknown'})")
        except AmpError as e:
            self._step(iid, f"recovery failed: AMP error {e}")

    async def _rcon_exit(self, iid: str, gone) -> bool:
        """SaveWorld (wait for the reply) then DoExit, then wait for the process to exit. False = Kill needed."""
        try:
            port, password = await self._amp(self.amp.rcon_target, iid)
        except AmpError as e:
            self._step(iid, f"own RCON not possible: {e}")
            return False
        try:
            self._step(iid, f"RCON SaveWorld -> {await self.rcon(self.rcon_host, port, password, 'SaveWorld', SAVE_TIMEOUT)!r}")
        except RconNoReply as e:  # a slow save must not stop the exit
            self._step(iid, f"RCON SaveWorld: {e}, sending DoExit anyway")
        except RconError as e:
            self._step(iid, f"RCON to {self.rcon_host}:{port} failed: {e}")
            return await self._exited_anyway(iid, gone)
        try:
            self._step(iid, f"RCON DoExit -> {await self.rcon(self.rcon_host, port, password, 'DoExit', RCON_TIMEOUT)!r}")
        except RconNoReply as e:  # sent; ASA may close the connection while it saves and exits
            self._step(iid, f"RCON DoExit sent ({e})")
        except RconError as e:
            self._step(iid, f"RCON DoExit failed: {e}")
            return await self._exited_anyway(iid, gone)
        ok, last = await self._wait(iid, gone, EXIT_POLLS)
        self._step(iid, self._exit_msg(last) if ok else f"ASA did not exit within {EXIT_POLLS * VERIFY_STEP} s after DoExit")
        return ok

    async def _exited_anyway(self, iid: str, gone) -> bool:
        """RCON refused: ASA may already be saving and exiting (AMP's exit arrived late), so never Kill right away."""
        ok, last = await self._wait(iid, gone, REFUSED_POLLS)
        self._step(iid, self._exit_msg(last) if ok else f"ASA still running {REFUSED_POLLS * VERIFY_STEP} s after RCON failed")
        return ok

    @staticmethod
    def _exit_msg(st: InstanceStatus) -> str:
        if st.state in EXITED_STATES:
            return f"ASA exited, server stopped (AMP state {st.state})"
        return f"ASA exited and AMP is starting it again (AMP state {st.state})"

    def cancel_restart(self, instance_id: str) -> bool:
        t = self._tasks.get(instance_id)
        if t and not t.done() and instance_id not in self._verifying:
            t.cancel()
            self._restarts.pop(instance_id, None)
            return True
        return False

    def restart_state(self, instance_id: str) -> RestartState | None:
        return self._restarts.get(instance_id)

    async def wait_idle(self, instance_id: str) -> None:
        t = self._tasks.get(instance_id)
        if t:
            await asyncio.gather(t, return_exceptions=True)

    # --- smyčka ---
    async def tick_once(self, due_only: bool = False) -> None:
        try:
            instances = await self._amp(self.amp.list_ark_instances)
        except Exception:
            log.exception("Výpis instancí selhal")
            return
        for inst in instances:
            iid = inst.instance_id
            try:
                p = self.get_policy(iid)
                last = self._checked_at.get(iid)
                if due_only and last and (self.clock() - last).total_seconds() < p.interval_min * 60:
                    continue
                status = await self.check(iid)
                if p.auto_restart and "pending_restart" in status.values():
                    await self.start_restart(iid, "auto")
            except Exception:
                log.exception("Kontrola instance %s selhala", iid)

    async def run_forever(self) -> None:
        while True:
            await self.tick_once(due_only=True)
            await self.sleep(60)
