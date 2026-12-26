"""The app keeps its controls to itself: its scripts, the optional password, and what other websites can do."""

import asyncio
import base64
import hashlib
import html
import re
import time

import guard
import pytest
from server import Server
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "config"
    folder.mkdir()
    return folder


def test_the_page_only_runs_its_own_scripts(folder):
    with Server(folder, AVR_IP="192.168.77.7", FRAME_ANCESTORS="http://ha.local:8123; script-src *") as app:
        page = app.get("/")
    allowed = re.search(r'http-equiv="Content-Security-Policy" content="script-src ([^"]+)"', page.text)[1]
    assert page.text.index("Content-Security-Policy") < page.text.index("<script")
    assert not re.search(r"unsafe-inline|unsafe-eval|https?:|\*", allowed)
    accents = sorted(set(re.findall(r'html\[data-accent="?(\w+)', page.text)))
    assert len(accents) == 10
    codes = re.findall(r"<script[^>]*>(.*?)</script[^>]*>", page.text, re.S | re.I) + [f"setAccent('{a}')" for a in accents]
    codes += [html.unescape(c) for c in re.findall(r' on[a-z]+="([^"$]+)"', page.text)]
    assert len(codes) > 80 and "pushScreen('tone', 'Bass & Treble', this)" in codes
    for code in codes:
        assert f"'sha256-{base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()}'" in allowed, code[:60]
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy and len(policy) < 700
    assert policy.endswith("frame-ancestors 'self' http://ha.local:8123 script-src *")  # one directive: the semicolon is gone
    assert "x-frame-options" not in page.headers and "server" not in page.headers


def test_other_websites(folder):
    with Server(folder, AVR_IP="192.168.77.7") as app:
        for headers in (
            {"origin": "https://evil.example"},
            {"origin": "null"},
            {"sec-fetch-site": "cross-site"},
            {"sec-fetch-site": "same-site"},
        ):
            for path in ("/api/setup", "/api/reset", "/api/scan", "/api/command", "/api/config/ip", "/api/connection/test"):
                assert app.post(path, {"what": "setup"}, headers=headers).status_code == 403, (path, headers)
        for name in ("evil.example", "192.168.1.5.evil.example", "local.evil.example"):
            assert app.get("/api/app", headers={"host": name}).status_code == 421
        for name in ("192.168.1.5:24660", "[fd00::5]:24660", "tower:24660", "denon.home.arpa", "tower.tail1234.ts.net"):
            assert app.get("/api/app", headers={"host": name}).status_code == 200
        assert app.get("/").status_code == 200  # nobody started the setup again


def test_a_refusal_always_arrives():
    """The rest of the request is read before the answer: hanging up on it now and then lost the answer (2 in 1000 under load)."""
    happened = []
    parts = [{"type": "http.request", "body": b"a", "more_body": True}, {"type": "http.request", "body": b"b"}]

    async def receive():
        happened.append("read")
        return parts.pop(0)

    async def send(message):
        happened.append(message.get("status", "sent"))

    scope = {"type": "http", "method": "POST", "path": "/api/reset", "headers": [(b"host", b"evil.example")]}
    asyncio.run(guard.Guard(None, guard.HostRules(), guard.RateLimit(1, 1))(scope, receive, send))
    assert happened == ["read", "read", 421, "sent"]


def test_heavy_requests_are_limited(folder):
    with Server(folder, AVR_IP="192.168.77.7") as app:
        codes = [app.post("/api/connection/test", {"host": "8.8.8.8"}).status_code for _ in range(30)]
        assert codes[0] == 400 and codes[-1] == 429


def test_with_a_password(folder):
    def basic(text):
        return {"authorization": "Basic " + base64.b64encode(text.encode()).decode()}

    right = basic("me:correct horse")
    with Server(folder, AVR_IP="192.168.77.7", APP_USERNAME="me", APP_PASSWORD="correct horse") as app:  # noqa: S106
        for path in ("/", "/setup", "/api/app", "/api/state", "/anything"):
            answer = app.get(path)
            assert answer.status_code == 401 and answer.headers["www-authenticate"].startswith("Basic "), path
            assert "192.168.77.7" not in answer.text
        assert app.get("/healthz").status_code == 200  # the container's health check
        assert app.get("/", headers={**right, "host": "denon.example.com"}).status_code == 200
        cookie = app.web.cookies.get("denon_session")
        app.web.cookies.clear()
        assert "correct" not in cookie and "HttpOnly" in app.get("/", headers=right).headers["set-cookie"]
        app.web.cookies.clear()

        # the web socket: with the cookie the page got, and not without
        where = f"ws://127.0.0.1:{app.port}/ws"
        with pytest.raises(WebSocketException), connect(where):
            pass
        with pytest.raises(WebSocketException), connect(where, additional_headers={"cookie": "denon_session=x"}):
            pass
        with (
            pytest.raises(WebSocketException),
            connect(where, origin="http://evil.example", additional_headers={"cookie": f"denon_session={cookie}"}),
        ):
            pass
        with connect(where, additional_headers={"cookie": f"denon_session={cookie}"}) as ws:
            assert "192.168.77.7" in ws.recv()

        for wrong in ("me:wrong", "admin:correct horse", "me:correct horse ", ":"):
            assert app.get("/", headers=basic(wrong)).status_code == 401
        assert app.get("/", headers={"authorization": "Basic %%%"}).status_code == 401
        for _ in range(6):
            app.get("/", headers=basic("me:guess"))
        assert app.get("/", headers=right).status_code == 429  # ten wrong ones: wait
        assert app.get("/", headers={"cookie": f"denon_session={cookie}"}).status_code == 200  # who was in stays in
        assert "correct horse" not in app.said()
    assert "correct horse" not in "".join(p.read_text() for p in folder.iterdir())


def test_the_cookie_gives_nothing_away(folder):
    """It is slow to make, differs for each install, lasts over a restart, and ends with the password."""
    started = time.process_time()
    cookies = {guard.Login("me", "pw", salt).cookie for salt in ("a", "b")} | {guard.Login("me", "pw2", "a").cookie}
    assert len(cookies) == 3 and time.process_time() - started > 0.03
    signed_in = None
    for password, expected in (("one", 401), ("one", 200), ("two", 401)):
        with Server(folder, AVR_IP="192.168.77.7", APP_PASSWORD=password) as app:
            assert app.get("/", headers={"cookie": f"denon_session={signed_in}"}).status_code == expected
            app.get("/", headers={"authorization": "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()})
            signed_in = signed_in or app.web.cookies.get("denon_session")


def test_a_lock_ends(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    login = guard.Login("me", "pw")
    wrong = {"authorization": "Basic " + base64.b64encode(b"me:no").decode()}
    right = {"authorization": "Basic " + base64.b64encode(b"me:pw").decode()}
    assert [login.check(wrong, "a") for _ in range(11)] == ["wrong"] * 10 + ["locked"]
    assert login.check(right, "a") == "locked" and login.check(right, "b") == "ok"
    now[0] += guard.LOCKED_SECONDS + 1
    assert login.check(right, "a") == "ok"


def test_what_goes_wrong_inside_stays_inside(folder):
    with Server(folder, AVR_IP="192.168.77.7") as app:
        json = {"content-type": "application/json"}
        broken = app.web.post("/api/setup", content=b"{bad json", headers=json)
        assert broken.status_code == 422 and broken.json()["error"] == "That request can’t be read"
        for path in ("/api/nothing", "/main.py", "/settings.json", "/..%2fmain.py", "/%zz"):
            assert app.get(path).status_code == 404
        assert app.web.delete("/api/app").status_code == 405
