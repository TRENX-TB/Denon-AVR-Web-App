"""The app's ports. Run by itself (`python listen.py`) it is the container's health check, so it imports little.

On a network of its own (Unraid's br0) or the host's, port mappings do nothing: Unraid then passes its "Web UI Port" in
TCP_PORT_<port in the container>. The app answers there as well as on its own port, so either address works.
"""

import logging
import os
import socket
import sys
import urllib.request

logger = logging.getLogger("denon-controller")
USUAL = 24660
BEFORE = 8088  # until version 2.1; installs from then still have it mapped


def from_env(name: str) -> int | None:
    value = os.getenv(name, "").strip()
    if value and not (value.isdecimal() and 1 <= int(value) <= 65535):
        raise SystemExit(f"{name} must be a port number from 1 to 65535, not {value!r}")
    return int(value) if value else None


def old_install() -> bool:
    """A container made before the setup page: it still passes the settings of that time, even if they are empty."""
    return any(name in os.environ for name in ("AVR_IP", "AVR_TELNET_PORT", "WEB_PORT"))


def ports() -> list[int]:
    own = from_env("PORT") or from_env("WEB_PORT")
    found = [own or USUAL]
    found += [p for p in (from_env(f"TCP_PORT_{p}") for p in (own, USUAL, BEFORE) if p) if p]
    if not own and old_install():
        found.append(BEFORE)
    return list(dict.fromkeys(found))


def open_ports() -> list[socket.socket]:
    opened = []
    for port in ports():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", port))  # noqa: S104  (phones on the network have to reach it)
            opened.append(sock)
        except OSError as err:
            logger.warning("Port %s can't be opened: %s", port, err.strerror)
            sock.close()
    if not opened:
        raise SystemExit("No port could be opened. Set another one in PORT")
    return opened


def own_address() -> str | None:
    """The address this machine or container uses on its network. Nothing is sent."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
    except OSError:
        return None


def healthy() -> bool:
    for port in ports():
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3):  # noqa: S310
                return True
        except OSError:
            continue
    return False


if __name__ == "__main__":
    sys.exit(0 if healthy() else 1)
