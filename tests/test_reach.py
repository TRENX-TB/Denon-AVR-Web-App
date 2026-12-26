"""Connecting, online or offline: not called offline while the app is still trying, and not online once it can't be reached."""

import asyncio
import socket

import pytest
import receiver as module
from fake_receiver import FakeReceiver
from receiver import CONNECTING, Receiver


def test_connecting_then_offline_then_online():
    r = Receiver()
    assert r.link(0) == "connecting"
    assert r.link(CONNECTING - 1) == "connecting"
    assert r.link(CONNECTING) == "offline"
    assert r.link(CONNECTING * 100) == "offline"  # later tries don't flicker
    r.state["connected"] = True
    assert r.link(CONNECTING * 101) == "online"
    r.state["connected"] = False
    assert r.link(CONNECTING * 102) == "connecting"  # counted afresh
    assert r.link(CONNECTING * 103) == "offline"


async def until(check, seconds=8):
    async with asyncio.timeout(seconds):
        while not check():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(module, "RETRY_SECONDS", 0.2)
    monkeypatch.setattr(module, "SEARCH_SECONDS", 0.2)
    monkeypatch.setattr(module, "FIRST_ANSWER", 0.5)


def run(test):
    async def whole():
        r = Receiver(trusted="127.0.0.1")
        await r.start()
        try:
            await asyncio.wait_for(test(r), 20)
        finally:
            await r.stop()

    asyncio.run(whole())


def test_off_on_and_off_again(quick):
    async def test(r):
        fake = FakeReceiver()
        r.port = await fake.start()
        await fake.stop()  # switched off: nothing listens
        await r.use("127.0.0.1")
        await asyncio.sleep(0.5)
        assert r.link() == "connecting"
        r._trouble -= CONNECTING
        assert r.link() == "offline"
        await fake.start(r.port)
        await until(lambda: r.state["input_name"] == "Cable Box")
        assert r.link() == "online"
        await fake.stop()
        await until(lambda: not r.state["connected"])
        assert r.link() == "connecting"
        await fake.start(r.port)
        await until(lambda: r.state["connected"])
        await fake.stop()

    run(test)


def test_a_slow_receiver_is_online_once_it_answers(quick):
    async def test(r):
        fake = FakeReceiver(delay=0.3)
        r.port = await fake.start()
        await r.use("127.0.0.1")
        await until(lambda: fake.received)
        assert r.link() == "connecting"  # the port is open, but nothing was said yet
        await until(lambda: r.state["connected"])
        await fake.stop()

    run(test)


@pytest.mark.parametrize("says", [b"", b"x" * 20_000])
def test_something_else_at_that_address(quick, says):
    async def test(r):
        async def other(reader, writer):
            writer.write(says)
            await reader.read()

        server = await asyncio.start_server(other, "127.0.0.1", 0)
        r.port = server.sockets[0].getsockname()[1]
        await r.use("127.0.0.1")
        await asyncio.sleep(1.2)
        assert r.state["connected"] is False
        server.close()

    run(test)


def test_one_warning_for_each_problem(quick, caplog):
    async def test(r):
        r.port = 1  # nothing there
        await r.use("127.0.0.1")
        await asyncio.sleep(1.5)  # about seven tries

    run(test)
    assert len([m for m in caplog.messages if "Not connected" in m]) == 1


def test_a_receiver_without_power_is_noticed():
    with socket.socket() as sock:
        Receiver._keep_checking(sock)
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
        if hasattr(socket, "TCP_KEEPIDLE"):
            assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == 15


def test_a_found_receiver_that_moved_is_searched_again(quick, monkeypatch):
    searches = []

    async def find():
        searches.append(1)
        return [{"host": "127.0.0.1", "name": "", "model": ""}]

    async def test(r):
        monkeypatch.setattr(module, "find_receivers", find)
        r.port = 1
        await r.use(auto=True)
        await until(lambda: r.host == "127.0.0.1")
        await asyncio.sleep(0.5)
        assert len(searches) == 1  # not at once
        r._trouble -= CONNECTING
        await until(lambda: len(searches) > 1)

    run(test)


def test_without_an_address_it_waits(quick, monkeypatch):
    async def never():
        raise AssertionError("searched without being asked")

    async def test(r):
        monkeypatch.setattr(module, "find_receivers", never)
        await asyncio.sleep(0.6)
        assert await r.execute_action("POWER", "ON") is False
        await r.use(demo=True)
        await until(lambda: r.state["connected"])
        assert r.snapshot()["host"] == "Demo"

    run(test)


def test_the_receivers_own_name(quick, monkeypatch):
    async def about(address):
        return {"name": names.pop(0), "model": "Denon AVR-S660H"}

    async def test(r):
        monkeypatch.setattr(module, "about_receiver", about)
        fake = FakeReceiver()
        r.port = await fake.start()
        for name in ("<b>Lounge</b>", "Denon AVR-S660H"):  # the second one gave no name: its model
            await r.use("127.0.0.1")
            await until(lambda name=name: r.snapshot()["receiver"] == name)
        await r.use(demo=True)
        assert r.snapshot()["receiver"] == ""  # not the real one's
        await fake.stop()

    names = ["<b>Lounge</b>", ""]
    run(test)
