"""Finding the receiver: by asking the network, by trying every address, and trying one that was typed in."""

import asyncio
import ipaddress

import find
import httpx
import pytest
from fake_receiver import FakeReceiver

ABOUT = """<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<deviceType>urn:schemas-denon-com:device:AiosDevice:1</deviceType>
<friendlyName>{name}</friendlyName><manufacturer>{maker}</manufacturer><modelName>{model}</modelName></device></root>"""


async def description(text, status="200 OK"):
    """A web server that says the same to everyone; its port"""

    async def answer(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        body = text.encode()
        writer.write(f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    return server.sockets[0].getsockname()[1]


def denon(name="Living &lt;b>Room&lt;/b>", maker="Denon", model="Denon AVR-S660H"):
    return ABOUT.format(name=name, maker=maker, model=model)


async def described(text, **more):
    port = await description(text, **more)
    async with httpx.AsyncClient(timeout=3) as client:
        return await find._describe(client, "127.0.0.1", f"http://127.0.0.1:{port}/x.xml")


def test_only_the_maker_s_devices():
    assert asyncio.run(described(denon())) == {"host": "127.0.0.1", "name": "Living <b>Room</b>", "model": "Denon AVR-S660H"}
    assert asyncio.run(described(denon(maker="Marantz", model="*NR1711")))["model"] == "NR1711"
    entity = '<!DOCTYPE x [<!ENTITY a "aaaa">]>' + denon("&a;")
    for other in (denon(maker="Sonos, Inc."), "not xml", "<root/>", "", entity, denon("x" * 300_000)):
        assert asyncio.run(described(other)) is None
    assert asyncio.run(described(denon(), status="302 Found")) is None


def test_the_answers_to_a_search(monkeypatch):
    """Who answers is looked at, in the app's own places: what the answer says about where to look could be forged."""

    async def whole():
        monkeypatch.setattr(find, "DESCRIPTIONS", ((await description(denon("Lounge")), "/d.xml"),))

        class Device(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, data, sender):
                assert data.startswith(b"M-SEARCH * HTTP/1.1\r\n")
                for place in ("http://127.0.0.1:1/reboot", "http://192.168.1.1/admin?reboot", "file:///etc/passwd", "\xff"):
                    self.transport.sendto(f"HTTP/1.1 200 OK\r\nLocation: {place}\r\n\r\n".encode(), sender)

        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(Device, local_addr=("127.0.0.1", 0))
        monkeypatch.setattr(find, "SSDP", transport.get_extra_info("sockname"))
        monkeypatch.setattr(find, "_interfaces", lambda: [0])
        monkeypatch.setattr(find, "WAIT", 0.4)
        asked = []
        real = find._describe
        monkeypatch.setattr(find, "_describe", lambda client, host, url: asked.append(url) or real(client, host, url))
        assert await find.find_receivers() == [] == asked  # this machine isn't an address on a home network
        monkeypatch.setattr(find, "private", lambda address: True)
        found = await find.find_receivers()
        transport.close()
        return found, asked, f"http://127.0.0.1:{find.DESCRIPTIONS[0][0]}/d.xml"

    found, asked, own_place = asyncio.run(whole())
    assert found == [{"host": "127.0.0.1", "name": "Lounge", "model": "Denon AVR-S660H"}]
    assert asked == [own_place]


def test_every_address_is_tried_when_nobody_answers(monkeypatch):
    async def whole():
        port = await description(denon("Lounge"))
        monkeypatch.setattr(find, "DESCRIPTIONS", ((port, "/x.xml"),))
        monkeypatch.setattr(find, "WAIT", 0.1)
        monkeypatch.setattr(find, "_interfaces", lambda: [])
        return await find.find_receivers([ipaddress.ip_network("127.0.0.0/29")])

    assert [d["host"] for d in asyncio.run(whole())] == ["127.0.0.1"]


def test_only_home_networks(monkeypatch):
    def nets(*seen):
        return [str(n) for n in find.home_networks(*seen)]

    monkeypatch.setattr(find, "own_address", lambda: "172.17.0.2")
    assert nets("192.168.1.10", "192.168.1.77") == ["192.168.1.0/24"]
    assert nets("tower", "10.1.2.3") == ["10.1.2.0/24"]
    assert nets("tower", None) == ["172.17.0.0/24"]
    monkeypatch.setattr(find, "own_address", lambda: None)
    for outside in ("8.8.8.8", "203.0.113.5", "172.15.0.1", "192.169.1.1", "127.0.0.1", "169.254.1.1", "0300.0250.01.1", "fd00::5", ""):
        assert nets(outside) == [], outside


def test_receivers_before_loudspeakers(monkeypatch):
    async def ask(_):
        return [
            {"host": "b", "name": "A Speaker", "model": "Denon Home 150"},
            {"host": "a", "name": "Lounge", "model": "Denon AVR-S660H"},
        ] * 2

    monkeypatch.setattr(find, "_ask_everyone", ask)
    assert [d["host"] for d in asyncio.run(find.find_receivers())] == ["a", "b"]


def test_trying_an_address(monkeypatch):
    async def talk(says):
        async def answer(reader, writer):
            await reader.readuntil(b"\r")
            writer.write(says)
            if says != b"":
                await reader.read()
            writer.close()

        server = await asyncio.start_server(answer, "127.0.0.1", 0)
        return server.sockets[0].getsockname()[1]

    async def whole():
        monkeypatch.setattr(find, "DESCRIPTIONS", ((await description(denon("Lounge")), "/x.xml"),))
        fake = FakeReceiver()
        port = await fake.start()
        assert (await find.try_receiver("127.0.0.1", port, trusted=True))["name"] == "Lounge"
        assert fake.received == ["PW?"]
        await fake.stop()
        for says, why in ((b"", "hung up"), (b"login: \r", "isn’t a Denon"), (b"\xff\xfb\x01\r", "isn’t a Denon")):
            with pytest.raises(ValueError, match=why):
                await find.try_receiver("127.0.0.1", await talk(says), trusted=True)
        with pytest.raises(ValueError, match="accept a remote"):
            await find.try_receiver("127.0.0.1", port, trusted=True)
        with pytest.raises(ValueError, match="own network"):
            await find.try_receiver("8.8.8.8", 23)

    asyncio.run(whole())
