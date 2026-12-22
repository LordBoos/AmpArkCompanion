"""Minimal Source RCON client (one command per connection), used to recover a hung AMP restart.
Error messages never contain the password."""
import asyncio
import contextlib
import struct

AUTH, AUTH_RESPONSE, EXEC = 3, 2, 2
MAX_PACKET = 1024 * 1024
GRACE = 0.3  # a reply longer than one packet arrives as several packets with the same id


class RconError(Exception):
    """Connect or authentication failed: the command was not sent."""


class RconNoReply(RconError):
    """The command was sent but no reply arrived (timeout or closed connection)."""


def _packet(pid: int, ptype: int, body: str) -> bytes:
    data = struct.pack("<ii", pid, ptype) + body.encode("ascii", "replace") + b"\x00\x00"
    return struct.pack("<i", len(data)) + data


async def _read(r: asyncio.StreamReader) -> tuple[int, int, str]:
    n = struct.unpack("<i", await r.readexactly(4))[0]
    if not 10 <= n <= MAX_PACKET:
        raise RconError(f"invalid RCON packet size {n}")
    d = await r.readexactly(n)
    pid, ptype = struct.unpack("<ii", d[:8])
    return pid, ptype, d[8:-2].decode("utf-8", "replace")


async def rcon(host: str, port: int, password: str, command: str, timeout: float) -> str:
    """Authenticate, send one command and return its reply."""
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError) as e:
        raise RconError(f"cannot connect to {host}:{port} ({type(e).__name__})") from None
    try:
        try:
            w.write(_packet(1, AUTH, password))
            await w.drain()
            while True:  # some servers send an empty response packet before the auth response
                pid, ptype, _ = await asyncio.wait_for(_read(r), timeout)
                if ptype == AUTH_RESPONSE:
                    break
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError) as e:
            raise RconError(f"RCON authentication got no answer ({type(e).__name__})") from None
        if pid == -1:
            raise RconError("RCON authentication failed (wrong admin password)")
        try:
            w.write(_packet(2, EXEC, command))
            await w.drain()
            parts, wait = [], timeout
            while True:
                try:
                    pid, _, body = await asyncio.wait_for(_read(r), wait)
                except (asyncio.TimeoutError, asyncio.IncompleteReadError):
                    if parts:  # no further packet: the reply is complete
                        return "".join(parts)
                    raise
                if pid == 2:
                    parts.append(body)
                    wait = GRACE
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, RconError) as e:  # sent: never "not sent"
            raise RconNoReply(f"no reply to {command} ({type(e).__name__})") from None
    finally:
        w.close()
        with contextlib.suppress(OSError):
            await w.wait_closed()
