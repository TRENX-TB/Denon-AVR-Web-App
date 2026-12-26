"""The first start, starting the setup again, installs from before it, the demo, and the ports."""

import asyncio
import json
import os

import httpx
import pytest
from fake_receiver import FakeReceiver
from server import Server, free_port
from store import Store


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "config"


@pytest.fixture
def fake():
    """A stand-in receiver in a thread of its own; its port"""
    import threading

    loop, receiver = asyncio.new_event_loop(), FakeReceiver()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    receiver.port = asyncio.run_coroutine_threadsafe(receiver.start(), loop).result()
    receiver.run = lambda job: asyncio.run_coroutine_threadsafe(job, loop).result()
    yield receiver
    receiver.run(receiver.stop())
    loop.call_soon_threadsafe(loop.stop)
    thread.join()


@pytest.fixture(autouse=True)
def somewhere(folder):
    folder.mkdir()


def test_a_new_install_leads_to_the_setup_page_once(folder):
    with Server(folder) as app:
        first = app.get("/")
        assert (first.status_code, first.headers["location"]) == (302, "/setup")
        assert app.get("/setup").status_code == 200
        assert app.get("/api/app").json()["setup"] == {"needed": True, "again": False, "demo": False, "host": ""}
        assert app.state()["connected"] is False

        # a mistake changes nothing
        for wrong in ({}, {"host": " "}, {"host": "8.8.8.8"}, {"host": "<b>x</b>"}, {"host": "a b"}, {"cancel": True}):
            answer = app.post("/api/setup", wrong)
            assert answer.status_code == 400 and answer.json()["error"], wrong
        for wrong in ({"host": 5}, {"demo": "yes"}, [], {"host": "x" * 300}):
            assert app.post("/api/setup", wrong).status_code == 422, wrong
        assert app.get("/").status_code == 302 and not (folder / "settings.json").exists()

        assert app.post("/api/setup", {"host": " 192.168.77.7 ", "evil": 1}).json() == {"ok": True}
        assert app.get("/").status_code == 200
        assert app.get("/setup").headers["location"] == "/"
        assert app.post("/api/setup", {"host": "192.168.77.8"}).status_code == 409
        assert app.state()["host"] == "192.168.77.7"
        saved = json.loads((folder / "settings.json").read_text())
        assert "evil" not in saved and (folder / "settings.json").stat().st_mode & 0o077 == 0
    with Server(folder) as app:  # and it is still there after a restart
        assert app.get("/").status_code == 200 and app.state()["host"] == "192.168.77.7"


def test_starting_the_setup_again_can_be_left(folder):
    with Server(folder) as app:
        app.post("/api/setup", {"host": "192.168.77.7"})
        assert app.post("/api/reset", {"what": "everything"}).status_code == 422
        assert app.post("/api/reset", {"what": "setup"}).status_code == 200
        assert app.get("/").headers["location"] == "/setup"
        assert app.get("/api/app").json()["setup"] == {"needed": True, "again": True, "demo": False, "host": "192.168.77.7"}
    with Server(folder) as app:  # left open over a restart
        assert app.state()["host"] == "192.168.77.7"
        assert app.post("/api/setup", {"cancel": True}).status_code == 200
        assert app.get("/").status_code == 200 and app.state()["host"] == "192.168.77.7"


def test_the_demo_is_a_switch_and_keeps_the_real_receiver(folder, fake):
    with Server(folder, AVR_IP="127.0.0.1", AVR_TELNET_PORT=str(fake.port)) as app:
        assert app.wait(connected=True, input_name="Cable Box")["host"] == "127.0.0.1"
        fake.received.clear()
        assert app.put("/api/settings", {"demo": True}).json()["demo"] is True
        app.wait(connected=True, host="Demo", demo=True, link="online")
        app.post("/api/command", {"command": "RAW", "value": "SSFUNGAME Made Up"})
        app.post("/api/command", {"command": "INPUT", "value": "GAME"})
        app.wait(input="GAME")
        assert fake.received == []  # nothing reaches the real one
        app.put("/api/settings", {"demo": False})
        assert app.wait(connected=True, host="127.0.0.1", demo=False, input="SAT/CBL")["inputs"][3]["name"] != "Made Up"
        assert app.put("/api/settings", {"demo": "no"}).status_code == 422


def test_leaving_a_demo_without_a_receiver_asks_for_one(folder):
    with Server(folder) as app:
        assert app.post("/api/setup", {"demo": True}).status_code == 200
        assert app.get("/").status_code == 200
        app.wait(host="Demo", connected=True)
        app.put("/api/settings", {"demo": False})
        assert app.get("/").headers["location"] == "/setup"


def test_an_install_from_before_with_an_address(folder, fake):
    with Server(folder, AVR_IP="127.0.0.1", AVR_TELNET_PORT=str(fake.port)) as app:
        assert app.get("/").status_code == 200 and app.get("/setup").status_code == 302
        app.wait(connected=True)
        # as the page did before: the address lasts now
        assert app.post("/api/config/ip", {"ip": "192.168.77.9"}).json() == {"status": "ok", "host": "192.168.77.9"}
    with Server(folder, AVR_IP="127.0.0.1", AVR_TELNET_PORT=str(fake.port)) as app:
        assert app.state()["host"] == "192.168.77.9"
    with Server(folder, AVR_IP="192.168.77.10") as app:  # changed in the container's settings: that wins
        assert app.state()["host"] == "192.168.77.10"


@pytest.mark.parametrize("env", [{"AVR_IP": "", "AVR_TELNET_PORT": "23"}, {"WEB_PORT": "x"}])
def test_an_install_from_before_without_an_address(folder, env):
    """It searched the network at every start, and still does. No setup page."""
    if "WEB_PORT" in env:
        env = {"WEB_PORT": str(free_port())}
    with Server(folder, port=int(env.get("WEB_PORT", 0)) or None, own_port="WEB_PORT" not in env, **env) as app:
        assert app.get("/").status_code == 200
        assert app.state()["searching"] is True and app.state()["link"] == "connecting"


def test_going_back_to_the_version_before(folder):
    """2.1 never looks at the folder, so nothing in it can stand in its way; coming back, everything is still there."""
    with Server(folder, AVR_IP="192.168.77.7") as app:
        app.put("/api/settings", {"updateCheck": False})
    before = (folder / "settings.json").read_text()
    with Server(folder, AVR_IP="192.168.77.7") as app:
        assert app.get("/api/app").json()["settings"]["updateCheck"] is False and app.state()["host"] == "192.168.77.7"
    assert (folder / "settings.json").read_text() == before


@pytest.mark.parametrize("text", ["", "{", "[]", "null", '{"host": 5, "setup_done": "yes", "x": 1}', "\x00" * 100])
def test_a_damaged_settings_file(folder, text):
    (folder / "settings.json").write_text(text)
    store = Store(folder)
    assert store["host"] == "" and store["setup_done"] is False and "x" not in store.data
    store.set(host="a")
    assert Store(folder)["host"] == "a"


@pytest.mark.skipif(os.getuid() == 0 and not os.path.exists("/proc/self"), reason="needs a folder that can't be written")
def test_a_folder_that_cannot_be_written(folder):
    folder.rmdir()
    folder.write_text("a file where the folder should be")
    with Server(folder) as app:
        assert app.post("/api/setup", {"host": "192.168.77.7"}).status_code == 200
        assert app.get("/api/app").json()["settings"]["saved"] is False
        assert app.get("/").status_code == 200 and "chown" in app.said()


def answers(port):
    try:
        return httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


def test_unraids_web_ui_port_on_a_network_of_its_own(folder):
    extra = free_port()
    with Server(folder, TCP_PORT_24660=str(extra)) as app:
        assert answers(app.port) and answers(extra) and "http://" in app.said()


def test_ports(monkeypatch):
    import listen

    def ports(**env):
        for name in ("PORT", "WEB_PORT", "AVR_IP", "AVR_TELNET_PORT", "TCP_PORT_24660", "TCP_PORT_8088"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return listen.ports()

    assert ports() == [24660]
    assert ports(AVR_IP="192.168.1.50") == [24660, 8088]  # mapped as 8088:8088, from version 2.1
    assert ports(AVR_IP="", WEB_PORT="8088") == [8088]
    assert ports(PORT="9000", WEB_PORT="8088") == [9000]
    assert ports(TCP_PORT_24660="8123") == [24660, 8123]
    assert ports(WEB_PORT="8088", TCP_PORT_8088="80") == [8088, 80]
    for wrong in ("0", "65536", "x", "²"):
        with pytest.raises(SystemExit):
            ports(PORT=wrong)


def test_a_port_that_is_taken(folder):
    import socket

    with socket.socket() as taken:
        taken.bind(("0.0.0.0", 0))  # noqa: S104
        taken.listen()
        with Server(folder, TCP_PORT_24660=str(taken.getsockname()[1])) as app:
            assert "can't be opened" in app.said()
