import asyncio
import struct

import pytest

from companion.rcon import RconError, RconNoReply, rcon

PW = "s3cret-pw-ěš"


def packet(pid, ptype, body=b""):
    data = struct.pack("<ii", pid, ptype) + body + b"\x00\x00"
    return struct.pack("<i", len(data)) + data


async def read_packet(r):
    n = struct.unpack("<i", await r.readexactly(4))[0]
    d = await r.readexactly(n)
    pid, ptype = struct.unpack("<ii", d[:8])
    return pid, ptype, d[8:-2].decode("utf-8", "replace")


@pytest.fixture
async def server():
    """Fake ASA RCON: auth like ASA (one type-2 packet), replies per `handler(cmd) -> list[bytes] | None`."""
    st = {"handler": lambda cmd: [b"ok " + cmd.encode()], "empty_first": False, "commands": []}

    async def handle(r, w):
        try:
            pid, ptype, body = await read_packet(r)
            assert ptype == 3
            if st["empty_first"]:
                w.write(packet(pid, 0))
            w.write(packet(pid if body == PW else -1, 2))
            await w.drain()
            while True:
                pid, ptype, cmd = await read_packet(r)
                st["commands"].append(cmd)
                parts = st["handler"](cmd)
                if parts is None:  # silent
                    continue
                if parts == "close":
                    break
                for p in parts:
                    w.write(packet(pid, 0, p))
                    await w.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            w.close()

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    st["port"] = srv.sockets[0].getsockname()[1]
    yield st
    srv.close()
    await srv.wait_closed()


async def test_auth_ok_and_reply(server):
    assert await rcon("127.0.0.1", server["port"], PW, "SaveWorld", 2) == "ok SaveWorld"
    assert server["commands"] == ["SaveWorld"]


async def test_empty_packet_before_auth_response(server):
    server["empty_first"] = True
    assert await rcon("127.0.0.1", server["port"], PW, "ListPlayers", 2) == "ok ListPlayers"


async def test_auth_failure_hides_password(server):
    with pytest.raises(RconError) as e:
        await rcon("127.0.0.1", server["port"], "wrong-" + PW, "SaveWorld", 2)
    assert not isinstance(e.value, RconNoReply) and PW not in str(e.value)
    assert server["commands"] == []


async def test_multi_packet_reply_is_joined(server):
    server["handler"] = lambda cmd: [b"a" * 4096, b"b" * 10]
    assert await rcon("127.0.0.1", server["port"], PW, "ListPlayers", 2) == "a" * 4096 + "b" * 10


async def test_reply_timeout_is_no_reply(server):
    server["handler"] = lambda cmd: None
    with pytest.raises(RconNoReply):
        await rcon("127.0.0.1", server["port"], PW, "SaveWorld", 0.3)


async def test_closed_connection_after_command_is_no_reply(server):
    server["handler"] = lambda cmd: "close"
    with pytest.raises(RconNoReply):
        await rcon("127.0.0.1", server["port"], PW, "DoExit", 2)


async def test_connection_refused_is_plain_error():
    s = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = s.sockets[0].getsockname()[1]
    s.close()
    await s.wait_closed()
    with pytest.raises(RconError) as e:
        await rcon("127.0.0.1", port, PW, "SaveWorld", 1)
    assert not isinstance(e.value, RconNoReply)


async def test_garbage_after_command_is_no_reply():
    """DoExit was sent: anything after that must not count as 'not sent' (that would lead to Core/Kill)."""
    async def garbage(r, w):  # auth fine, then an invalid packet size as the reply
        pid, _, _ = await read_packet(r)
        w.write(packet(pid, 2))
        await read_packet(r)
        w.write(struct.pack("<i", 3))
        await w.drain()
        await asyncio.sleep(0.5)
        w.close()

    s = await asyncio.start_server(garbage, "127.0.0.1", 0)
    try:
        with pytest.raises(RconNoReply):
            await rcon("127.0.0.1", s.sockets[0].getsockname()[1], PW, "DoExit", 2)
    finally:
        s.close()
        await s.wait_closed()


async def test_overall_timeout_caps_a_trickling_reply():
    """A server that keeps sending packets of another id must not keep the call alive past the timeout."""
    async def trickle(r, w):
        pid, _, _ = await read_packet(r)
        w.write(packet(pid, 2))
        await read_packet(r)
        try:
            for _ in range(100):
                w.write(packet(99, 0, b"noise"))
                await w.drain()
                await asyncio.sleep(0.05)
        except ConnectionError:
            pass
        w.close()

    s = await asyncio.start_server(trickle, "127.0.0.1", 0)
    try:
        loop = asyncio.get_running_loop()
        t = loop.time()
        with pytest.raises(RconNoReply):
            await rcon("127.0.0.1", s.sockets[0].getsockname()[1], PW, "SaveWorld", 0.5)
        assert loop.time() - t < 1.5
    finally:
        s.close()
        await s.wait_closed()
