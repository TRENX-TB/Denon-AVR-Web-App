"""Finding the receiver. First by asking the network (SSDP), as the maker's own app does. That needs the home's own network, which a
container in Docker's bridge mode isn't on, so if nobody answers every address of the home network is tried, 254 of them.

Only private networks are searched, and only when someone asks for it. A device is taken for a receiver by the description it hands out.
"""

import asyncio
import ipaddress
import logging
import re
import socket
import struct
import sys
from collections.abc import Iterable
from urllib.parse import urlsplit

import httpx
from defusedxml import ElementTree
from guard import private, receiver_address
from listen import own_address

logger = logging.getLogger("denon-controller")

SSDP = ("239.255.255.250", 1900)
WAIT = 2.5  # seconds for the answers
TARGETS = ("ssdp:all", "upnp:rootdevice", "urn:schemas-upnp-org:device:MediaRenderer:1", "urn:schemas-denon-com:device:AiosDevice:1")
# Where receivers keep their description: models from 2016 on, and older ones
DESCRIPTIONS = ((60006, "/upnp/desc/aios_device/aios_device.xml"), (8080, "/description.xml"))
UPNP = "{urn:schemas-upnp-org:device-1-0}"
MAKERS = ("denon", "marantz")
MAX_XML = 200_000
HOME_NETWORKS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


async def find_receivers(networks: Iterable[ipaddress.IPv4Network] = ()) -> list[dict]:
    """[{host, name, model}], receivers before the maker's loudspeakers"""
    async with httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False) as client:
        found = await _ask_everyone(client)
        for network in networks:
            if not found:
                found = await _try_each(client, network)
    devices = {d["host"]: d for d in found}.values()
    return sorted(devices, key=lambda d: (not re.match(r"(denon |marantz )?(av|sr|nr|cinema)", d["model"], re.I), d["name"]))


def home_networks(*seen: str | None) -> list[ipaddress.IPv4Network]:
    """The networks to try, from addresses the app was reached at or from; if none of those is one at home, the app's own."""

    def around(addresses: Iterable[str | None]) -> list[ipaddress.IPv4Network]:
        found = []
        for address in addresses:
            try:
                ip = ipaddress.IPv4Address(address or "")
            except ValueError:
                continue
            if any(ip in net for net in HOME_NETWORKS):
                found.append(ipaddress.ip_network(f"{ip}/24", strict=False))
        return list(dict.fromkeys(found))[:2]

    return around(seen) or around([own_address()])


async def _ask_everyone(client: httpx.AsyncClient) -> list[dict]:
    places: dict[str, str] = {}  # address -> where its description is

    class Answers(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, sender) -> None:
            match = re.search(rb"^location:[ \t]*(\S+)", data, re.I | re.M)
            # only the sender's own address: an answer must not send the app somewhere else
            if match and len(places) < 200 and private(sender[0]):
                url = match[1].decode("ascii", "ignore")
                if url.startswith("http://") and urlsplit(url).hostname == sender[0]:
                    places[url] = sender[0]

    loop, transports = asyncio.get_running_loop(), []
    for index in _interfaces():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if index:  # ask on this network card
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, struct.pack("4s4si", bytes(4), bytes(4), index))
            sock.bind(("", 0))
            sock.setblocking(False)
            transport, _ = await loop.create_datagram_endpoint(Answers, sock=sock)
            transports.append(transport)
        except OSError:
            sock.close()  # a card without a network
    try:
        for _ in range(2):  # twice: these messages get lost easily
            for transport in transports:
                for target in TARGETS:
                    ask = f'M-SEARCH * HTTP/1.1\r\nHOST: {SSDP[0]}:{SSDP[1]}\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: {target}\r\n\r\n'
                    transport.sendto(ask.encode(), SSDP)
            await asyncio.sleep(WAIT / 2)
    finally:
        for transport in transports:
            transport.close()
    answers = await asyncio.gather(*(_describe(client, host, url) for url, host in places.items()))
    return [a for a in answers if a]


def _interfaces() -> list[int]:
    if sys.platform != "linux":
        return [0]  # whichever the system picks
    return [index for index, name in socket.if_nameindex() if not name.startswith(("lo", "docker", "veth", "br-", "virbr"))]


async def _try_each(client: httpx.AsyncClient, network: ipaddress.IPv4Network) -> list[dict]:
    at_once = asyncio.Semaphore(100)

    async def one(host: str) -> dict | None:
        for port, path in DESCRIPTIONS:
            async with at_once:
                if not await _open(host, port):
                    continue
            if device := await _describe(client, host, f"http://{host}:{port}{path}"):
                return device
        return None

    logger.info("Looking for a receiver on %s", network)
    return [d for d in await asyncio.gather(*(one(str(ip)) for ip in network.hosts())) if d]


async def _open(host: str, port: int) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=0.8)
    except (OSError, TimeoutError):
        return False
    writer.close()
    return True


async def _describe(client: httpx.AsyncClient, host: str, url: str) -> dict | None:
    """Its name and model, if this is a Denon or Marantz"""
    try:
        body = b""
        async with client.stream("GET", url) as answer:
            if answer.status_code != 200:
                return None
            async for part in answer.aiter_bytes():
                body += part
                if len(body) > MAX_XML:
                    return None
        device = ElementTree.fromstring(body).find(f"{UPNP}device")
        if device is None:
            return None

        def text(tag: str) -> str:
            return (device.findtext(UPNP + tag) or "").strip()[:80]

        if not text("manufacturer").lower().startswith(MAKERS):
            return None
        return {"host": host, "name": text("friendlyName") or host, "model": text("modelName").lstrip("* ")}
    except Exception as err:  # whatever it sent, it isn't a receiver the app can use
        logger.debug("No description at %s: %s", url, err)
        return None


async def try_receiver(host: str, port: int, trusted: bool = False) -> dict:
    """Does a receiver answer at this address? {host, name, model}, or a ValueError that says what to do."""
    address = host if trusted else await receiver_address(host)
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(address, port), timeout=5)
    except ConnectionRefusedError:
        raise ValueError("Something is there, but it doesn’t accept a remote. Is it the receiver’s address?") from None
    except (OSError, TimeoutError):
        raise ValueError("Nothing answers at this address. Is the receiver switched on?") from None
    try:
        writer.write(b"PW?\r")
        answer = await asyncio.wait_for(reader.readuntil(b"\r"), timeout=4)
        if not re.match(rb"\s*[A-Z][A-Z0-9]", answer):
            raise ValueError("What answers there isn’t a Denon receiver")
    except (asyncio.IncompleteReadError, ConnectionError):
        raise ValueError("The receiver hung up. Close other apps that control it, then try again") from None
    except (TimeoutError, asyncio.LimitOverrunError):
        raise ValueError("What answers there isn’t a Denon receiver") from None
    finally:
        writer.close()  # it takes one connection at a time
    return {**await about_receiver(address), "host": host}


async def about_receiver(address: str) -> dict:
    """{name, model} as the receiver describes itself, or both empty"""
    async with httpx.AsyncClient(timeout=2, follow_redirects=False, trust_env=False) as client:
        netloc = f"[{address}]" if ":" in address else address
        for port, path in DESCRIPTIONS:
            if device := await _describe(client, address, f"http://{netloc}:{port}{path}"):
                return {"name": "" if device["name"] == address else device["name"], "model": device["model"]}
    return {"name": "", "model": ""}
