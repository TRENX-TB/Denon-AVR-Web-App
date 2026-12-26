"""The server against a stand-in receiver: what is passed on, what is understood, and who is kept out."""

import asyncio
import time

import guard
import main
import pytest
from fake_receiver import FakeReceiver
from fastapi.testclient import TestClient
from guard import HostRules, RateLimit, receiver_address
from receiver import MAX_INPUTS, ElementTree, Receiver
from starlette.websockets import WebSocketDisconnect

JSON = {"content-type": "application/json"}
HOST = "192.168.1.10:8088"


def wait_for(check, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(scope="module")
def app():
    """The app, connected to the stand-in"""
    fake = FakeReceiver()
    manager = main.receiver
    with TestClient(main.app, base_url=f"http://{HOST}") as client:
        manager.port = client.portal.call(fake.start)
        client.portal.call(main.apply)
        assert wait_for(lambda: "MNMEN?" in fake.received and manager.state["connected"])
        client.fake, client.manager = fake, manager
        yield client


def send(app, command, value=None):
    app.fake.received.clear()
    assert app.post("/api/command", json={"command": command, "value": value}).status_code == 200
    time.sleep(0.05)
    return list(app.fake.received)


@pytest.mark.parametrize(
    ("command", "value", "lines"),
    [
        ("POWER", "ON", ["PWON"]),
        ("POWER", "STANDBY", ["PWSTANDBY"]),
        ("ZONE2_POWER", "ON", ["Z2ON"]),
        ("VOLUME_STEP", "UP", ["MVUP"]),
        ("VOLUME_SET", "45.5", ["MV455"]),
        ("VOLUME_SET", "300", ["MV98"]),
        ("VOLUME_SET", "loud", []),
        ("MUTE", "ON", ["MUON"]),
        ("INPUT", "BD", ["SIBD"]),
        ("SOUND_MODE", "STEREO", ["MSSTEREO", "MS?", "CV?"]),
        ("CHANNEL_STEP", "FL UP", ["CVFL UP", "CV?"]),
        ("NAV", "ENTER", ["MNENT"]),
        ("NAV", "SETUP_TOGGLE", ["MNMEN ON", "MNMEN?"]),
        ("NAV", "SIDEWAYS", []),
        ("MULTEQ", "FLAT", ["PSMULTEQ:FLAT", "PSMULTEQ: ?"]),
        ("SW_ADJUST", 44, ["PSSWL 44", "PSSWL ?"]),
        ("ECO", "OFF", ["ECOOFF", "ECO?"]),
        ("SLEEP", "030", ["SLP030"]),
        ("RAW", "PSBAS UP", ["PSBAS UP"]),
        ("INPUT", None, []),
        ("NONSENSE", "1", []),
    ],
)
def test_commands(app, command, value, lines):
    assert send(app, command, value) == lines


@pytest.mark.parametrize("value", ["BD\rPWSTANDBY", "BD\nPWSTANDBY", "BD\x00", "x" * 200])
def test_one_value_is_one_command(app, value):
    assert send(app, "INPUT", value) == []


def test_state_from_the_receiver():
    m = Receiver()
    for line in ("PWON", "MV505", "MVMAX 98", "MUON", "SIGAME", "SSFUNGAME Console", "SSSODPHONO DEL", "SSSPCCEN NON", "CVC 515",
                 "MSPURE DIRECT", "PSSWL ON", "PSSWL 485", "PSMULTEQ:FLAT", "SSQSN2 Films", "MNMEN ON", "SSFUN END"):  # fmt: skip
        m._parse_response(line)
        m._refresh_derived_state()
    s = m.state
    assert (s["power"], s["volume"], s["volume_db"], s["mute"]) == ("ON", 50.5, -29.5, True)
    assert (s["input_name"], s["sound_mode_label"], s["sound_category"]) == ("Console", "Pure Direct", "Pure")
    assert s["active_speakers"] == ["FL", "FR"] and s["configured_speakers"]["C"] is False and s["channel_levels"]["C"] == 1.5
    assert (s["sw_adjust"], s["sw_level_db"], s["multeq"], s["quick_selects"]["2"], s["setup_menu"]) == ("ON", -1.5, "FLAT", "Films", True)
    assert next(i for i in s["inputs"] if i["id"] == "PHONO")["visible"] is False


@pytest.mark.parametrize("line", ["MV", "MVxx", "MV5055", "CV", "CVFL", "SSFUN", "SSSPC", "SSQSN", "PSSWL ", "SI", "²", "MV²²"])
def test_odd_lines_do_no_harm(line):
    m = Receiver()
    m._parse_response(line)
    m._refresh_derived_state()


def test_receiver_cannot_fill_the_memory():
    m = Receiver()
    for i in range(500):
        m._parse_response(f"SSFUNX{i} Name {i}")
    assert len(m.inputs_map) == MAX_INPUTS


def test_names_from_xml():
    m = Receiver()
    m._parse_names(ElementTree.fromstring(
        "<item><RenameZone><value>Lounge </value></RenameZone><InputFuncList><value>BD</value><value>DVD</value></InputFuncList>"
        "<RenameSource><value><value>Films</value></value><value><value/></value></RenameSource>"
        "<SourceDelete><value>USE</value><value>DEL</value></SourceDelete></item>"
    ))  # fmt: skip
    assert m.state["zone_name"] == "Lounge" and m.inputs_map["BD"]["name"] == "Films" and m.inputs_map["DVD"]["visible"] is False
    with pytest.raises(ValueError):
        ElementTree.fromstring('<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')


# ---------------------------------------------------------------- who gets in


def test_page_and_headers(app):
    page = app.get("/")
    assert page.status_code == 200 and "<!DOCTYPE html>" in page.text[:200]
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "ws://192.168.1.10:8088" in policy and "frame-ancestors 'self'" in policy
    assert page.headers["x-content-type-options"] == "nosniff" and page.headers["cache-control"] == "no-cache"
    assert app.get("/healthz").json() == {"status": "ok"}
    assert app.get("/api/state").headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json", "/main.py", "/../main.py"])
def test_nothing_else_is_served(app, path):
    assert app.get(path).status_code == 404


def test_foreign_host_name(app):
    assert app.get("/api/state", headers={"host": "evil.example"}).status_code == 421


def test_other_websites_cannot_send(app):
    app.fake.received.clear()
    for origin in ("https://evil.example", "null", "http://192.168.1.10:9999"):
        r = app.post("/api/command", json={"command": "POWER", "value": "STANDBY"}, headers={"origin": origin})
        assert r.status_code == 403
        with pytest.raises(WebSocketDisconnect), app.websocket_connect("/ws", headers={"host": HOST, "origin": origin}):
            pass
    assert app.fake.received == []


def test_socket(app):
    with app.websocket_connect("/ws", headers={"host": HOST, "origin": f"http://{HOST}"}) as ws:
        assert ws.receive_json()["connected"] is True
        app.fake.received.clear()
        for junk in ("not json", "[]", '{"value": 1}', '{"command": {"a": 1}}'):  # ignored, and the page stays connected
            ws.send_text(junk)
        ws.send_json({"command": "VOLUME_STEP", "value": "DOWN"})
        assert wait_for(lambda: app.fake.received == ["MVDOWN"])
    assert wait_for(lambda: not app.manager.clients)


def test_too_large(app):
    assert app.post("/api/command", content=b'{"command":"' + b"a" * 5000 + b'"}', headers=JSON).status_code == 413
    chunks = (b"a" * 1000 for _ in range(10))
    with pytest.raises(Exception):  # noqa: B017, PT011  (cut off: the size only shows while it's being read)
        app.post("/api/command", content=chunks, headers=JSON).raise_for_status()


@pytest.mark.parametrize("address", ["8.8.8.8", "127.0.0.2", "169.254.169.254", "0.0.0.0", "evil.example/x?", "a b", "x" * 200, "::1"])
def test_only_a_receiver_at_home(app, address):
    before = app.manager.host
    r = app.post("/api/config/ip", json={"ip": address})
    assert r.status_code == 422 and app.manager.host == before


def test_receiver_addresses():
    for good in ("192.168.1.50", "10.0.0.5", "172.20.1.1", "100.100.1.1", "fd00::5"):
        assert asyncio.run(receiver_address(good)) == good


@pytest.mark.parametrize(
    ("name", "ok"),
    [("192.168.1.10", True), ("::1", True), ("tower", True), ("tower.local", True), ("denon.home.arpa", True), ("remote.example.com", True),
     ("a.example.org", True), ("example.org", False), ("evil.example", False), ("evil.example.com", False), ("local", True), ("", False)],
)  # fmt: skip
def test_host_rules(name, ok):
    assert HostRules("remote.example.com, *.example.org").host_ok(name) is ok


def test_behind_a_proxy():
    rules = HostRules("remote.example.com")
    assert rules.origin_ok("https://remote.example.com", "127.0.0.1:8088")
    assert not rules.origin_ok("https://other.example.com", "127.0.0.1:8088")
    assert HostRules("*").host_ok("anything.example")


def test_rate_limit(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    limit = RateLimit(rate=10, burst=5, keep=3)
    assert [limit.allow("a") for _ in range(7)] == [True] * 5 + [False] * 2
    now[0] += 0.2
    assert [limit.allow("a") for _ in range(3)] == [True, True, False]
    for who in "bcde":
        limit.allow(who)
    assert len(limit.buckets) == 3


def test_flood_is_refused(app):
    codes = [app.post("/api/command", json={"command": "NAV", "value": "x"}).status_code for _ in range(200)]
    assert 429 in codes and codes[0] == 200
