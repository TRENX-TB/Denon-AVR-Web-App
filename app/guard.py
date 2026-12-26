"""What stands between the network and the app, in the order it is checked:

1. headers that tell the browser what the page may load and who may frame it
2. the name the app was opened at, so a website can't point its own name at it (DNS rebinding)
3. an optional login (APP_PASSWORD)
4. changes must come from the app's own page or from a script, not from another website (CSRF)
5. limits on size and number of requests
"""

import base64
import binascii
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import re
import socket
import time
from asyncio import get_running_loop, timeout
from urllib.parse import urlsplit

logger = logging.getLogger("denon-controller")

MAX_BODY = 4096
# Endings no one can register on the public internet, so a page out there can't hide behind one (.ts.net is Tailscale's)
LOCAL_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".ts.net")
RECEIVER_NETWORKS = [
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7", "fe80::/10")
]
OPEN_PATHS = ("/healthz",)  # without the login: says nothing about the home
COSTLY_PATHS = ("/api/scan", "/api/connection/test", "/api/setup", "/api/reset", "/api/update/check")  # these make the server do a lot
WRONG_LOGINS, LOCKED_SECONDS = 10, 300
COOKIE = "denon_session"
HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), geolocation=(), microphone=(), payment=(), usb=()",
}


def content_policy(host: str, frames: str = "") -> str:
    """Nothing is loaded from elsewhere. Which scripts may run is said inside the page itself: see own_scripts."""
    return (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; "
        f"manifest-src data: blob:; connect-src 'self' ws://{host} wss://{host}; "
        f"base-uri 'none'; form-action 'none'; frame-ancestors {f"'self' {frames}".strip()}"
    )


def own_scripts(page: str) -> str:
    """The page with a list of its own scripts at the top: the browser is given the fingerprint of each one, and of each button's onclick,
    and runs nothing else that finds its way in. In the page, not in a header: some reverse proxies refuse headers this long."""
    codes = re.findall(r"<script[^>]*>(.*?)</script[^>]*>", page, re.S | re.I)
    accents = sorted(set(re.findall(r'data-accent="?(\w+)', page)))
    for code in re.findall(r' on[a-z]+="([^"]+)"', page):
        code = html.unescape(code)
        # setAccent('${k}') is one button for each accent colour
        codes += [re.sub(r"\$\{\w+\}", accent, code) for accent in accents] if "${" in code else [code]
    prints = " ".join(sorted({f"'sha256-{base64.b64encode(hashlib.sha256(c.encode()).digest()).decode()}'" for c in codes}))
    policy = f'<meta http-equiv="Content-Security-Policy" content="script-src \'unsafe-hashes\' {prints}">'
    first = '<meta charset="utf-8">'
    return page.replace(first, first + policy, 1)


def split_host(value: str) -> str:
    """The name in a Host header or an address, without its port, in lower case. '' if it isn't one."""
    try:
        return (urlsplit(f"//{value}").hostname or "").rstrip(".")
    except ValueError:
        return ""


def private(address: str) -> bool:
    """An address on a home network"""
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip in net for net in RECEIVER_NETWORKS if net.version == ip.version)


def is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


class HostRules:
    def __init__(self, allowed: str = ""):
        self.extra = [a.strip().lower() for a in allowed.split(",") if a.strip()]

    def named(self, name: str) -> bool:
        """Listed in ALLOWED_HOSTS, as itself, as *.its.domain or with a plain *."""
        return any(a in ("*", name) or (a.startswith("*.") and name.endswith(a[1:])) for a in self.extra)

    def host_ok(self, name: str) -> bool:
        """An address, a one-word name, a local name or a listed one. Anything else may be a trick with a public name (DNS rebinding)."""
        return bool(name) and (is_ip(name) or "." not in name or name.endswith(LOCAL_SUFFIXES) or self.named(name))

    def origin_ok(self, origin: str, host: str) -> bool:
        """The page that asks was served by this app itself, or from a listed name."""
        try:
            parts = urlsplit(origin)
            name = parts.hostname or ""
        except ValueError:
            return False
        return parts.scheme in ("http", "https") and (parts.netloc.lower() == host.lower() or self.named(name))


class RateLimit:
    """A bucket per caller: `burst` at once, then `rate` a second."""

    def __init__(self, rate: float, burst: int, keep: int = 1024):
        self.rate, self.burst, self.keep = rate, burst, keep
        self.buckets: dict[object, tuple[float, float]] = {}

    def allow(self, who: object) -> bool:
        now = time.monotonic()
        left, seen = self.buckets.pop(who, (float(self.burst), now))
        left = min(float(self.burst), left + (now - seen) * self.rate)
        ok = left >= 1
        self.buckets[who] = (left - 1 if ok else left, now)
        while len(self.buckets) > self.keep:  # the one not heard from for longest goes first
            del self.buckets[next(iter(self.buckets))]
        return ok

    def forget(self, who: object) -> None:
        self.buckets.pop(who, None)


class Login:
    """One name and password for the whole app, over HTTP Basic: the browser asks for it. Then a cookie carries it on, because
    not every browser sends the password along when the page opens its web socket.

    The cookie is made from the password with scrypt and this install's own salt: slow on purpose, so a stolen cookie doesn't help with
    guessing the password. Another password makes another cookie."""

    def __init__(self, username: str = "admin", password: str = "", salt: str = ""):
        self.key = f"{username}:{password}".encode() if password else None
        self.cookie = hashlib.scrypt(self.key, salt=salt.encode(), n=2**14, r=8, p=1, dklen=32).hex() if self.key else ""
        self.wrong: dict[str, tuple[int, float]] = {}

    def remembered(self, headers: dict[str, str]) -> bool:
        cookies = dict(c.strip().partition("=")[::2] for c in headers.get("cookie", "").split(";"))
        return hmac.compare_digest(cookies.get(COOKIE, "").encode(), self.cookie.encode())

    def check(self, headers: dict[str, str], who: str) -> str:
        """'ok', 'none' (nothing sent yet), 'wrong' or 'locked'"""
        if not self.key:
            return "ok"
        if self.remembered(headers):
            return "ok"
        times, since = self.wrong.get(who, (0, 0.0))
        if time.monotonic() - since > LOCKED_SECONDS:
            times = 0
        if times >= WRONG_LOGINS:
            return "locked"
        kind, _, sent = headers.get("authorization", "").partition(" ")
        if kind.lower() != "basic":
            return "none"
        try:
            sent = base64.b64decode(sent, validate=True)
        except binascii.Error:
            sent = b""
        if hmac.compare_digest(sent, self.key):
            return "ok"
        if len(self.wrong) > 1000:
            self.wrong.clear()
        self.wrong[who] = (times + 1, time.monotonic())
        if times + 1 == WRONG_LOGINS:
            logger.warning("%s wrong passwords from %s", WRONG_LOGINS, who)
        return "wrong"


class Guard:
    """ASGI middleware in front of everything, web socket included."""

    def __init__(self, app, rules: HostRules, limit: RateLimit, login: Login | None = None, frames: str = ""):
        self.app, self.rules, self.limit, self.login = app, rules, limit, login or Login()
        self.frames = " ".join(frames.replace(";", " ").replace(",", " ").split())
        self.costly = RateLimit(1, 15)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        who = (scope.get("client") or ("",))[0]
        extra = dict(HEADERS)
        if self.frames:
            del extra["x-frame-options"]  # it can't name other sites; frame-ancestors can

        async def answer(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message["headers"]}
                more = {**extra, "content-security-policy": content_policy(host, self.frames), "cache-control": "no-store"}
                message["headers"] = [
                    *message["headers"],
                    *((k.encode(), v.encode("latin-1")) for k, v in more.items() if k.encode() not in names),
                ]
            await send(message)

        refuse = None
        if scope["path"] not in OPEN_PATHS or scope["type"] == "websocket":
            # with a login, a borrowed name gets a stranger nowhere
            if not self.login.key and not self.rules.host_ok(split_host(host)):
                host = "invalid"
                refuse = (421, "This name isn’t allowed. Add it to ALLOWED_HOSTS, or open the app by its IP address.")
            else:
                refuse = self._login(headers, who, extra) or self._change(scope, headers, host, who)
        if refuse:
            return await self._refuse(scope, receive, answer, *refuse)

        read = 0

        async def limited():  # a body sent in chunks has no length up front
            nonlocal read
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > MAX_BODY:
                    return {"type": "http.disconnect"}
            return message

        return await self.app(scope, limited, answer)

    def _login(self, headers: dict[str, str], who: str, extra: dict[str, str]) -> tuple[int, str] | None:
        if not self.login.key:
            return None
        found = self.login.check(headers, who)
        if found == "ok":
            if not self.login.remembered(headers):
                extra["set-cookie"] = f"{COOKIE}={self.login.cookie}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000"
            return None
        if found == "locked":
            extra["retry-after"] = str(LOCKED_SECONDS)
            return (429, "Too many wrong passwords. Try again in 5 minutes.")
        extra["www-authenticate"] = 'Basic realm="Denon AVR", charset="UTF-8"'
        return (401, "Sign in first")

    def _change(self, scope, headers: dict[str, str], host: str, who: str) -> tuple[int, str] | None:
        """Browsers say which page a change comes from. Scripts (curl, Home Assistant) say nothing, and are let through."""
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            return None
        origin, site = headers.get("origin"), headers.get("sec-fetch-site", "none")
        from_us = site in ("same-origin", "none") and (origin is None or self.rules.origin_ok(origin, host))
        if not from_us:
            return (403, "Requests from other websites aren’t allowed.")
        if scope["type"] == "http":
            size = headers.get("content-length", "0")
            if not size.isdecimal() or int(size) > MAX_BODY:
                return (413, "Too large.")
            if not self.limit.allow(who) or (scope["path"] in COSTLY_PATHS and not self.costly.allow(who)):
                return (429, "Too many requests. Try again in a moment.")
        return None

    @staticmethod
    async def _read_rest(receive) -> None:
        """What was still being sent, up to the usual limit: hanging up on it can lose the answer that says why."""
        size, more = 0, True
        try:
            async with timeout(2):
                while more and size <= MAX_BODY:
                    message = await receive()
                    size += len(message.get("body", b""))
                    more = message.get("more_body", False)
        except TimeoutError:
            pass

    @staticmethod
    async def _refuse(scope, receive, send, status: int, text: str):
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008, "reason": text[:100]})
        await Guard._read_rest(receive)
        api = scope["path"].startswith("/api/")
        body = json.dumps({"error": text, "detail": text}) if api else text
        kind = b"application/json" if api else b"text/plain; charset=utf-8"
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", kind), (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body.encode()})


async def receiver_address(host: str) -> str:
    """The IP address to connect to, if it's on a private network. The name is looked up here, once, so what is checked is what is used."""
    if not is_ip(host) and not all(p and len(p) <= 63 and p.replace("-", "").replace("_", "").isalnum() for p in host.split(".")):
        raise ValueError("That isn’t an IP address or a host name")
    try:
        found = await get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as err:
        raise ValueError(f"Can’t find {host} on the network") from err
    for *_, address in found:
        if private(address[0]):
            return address[0]
    raise ValueError("The receiver has to be on your own network (a private IP address)")
