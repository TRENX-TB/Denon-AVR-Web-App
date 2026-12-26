"""The app as people run it: its own process, with its own settings folder."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

APP = Path(__file__).parents[1] / "app"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Server:
    """with Server(folder, AVR_IP="…") as app: app.get("/")"""

    def __init__(self, folder: Path, port: int | None = None, own_port: bool = True, **env: str):
        self.port = port or free_port()
        self.env = {"PATH": os.environ["PATH"], "CONFIG_DIR": str(folder), "LOG_LEVEL": "INFO", **env}
        if own_port:
            self.env["PORT"] = str(self.port)

    def __enter__(self) -> "Server":
        self.log = open(Path(self.env["CONFIG_DIR"]).parent / "log.txt", "w+")  # noqa: SIM115
        self.process = subprocess.Popen([sys.executable, "main.py"], cwd=APP, env=self.env, stdout=self.log, stderr=self.log)  # noqa: S603
        self.web = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=15)
        for _ in range(200):
            try:
                self.web.get("/healthz")
                return self
            except httpx.HTTPError:
                if self.process.poll() is not None:
                    raise AssertionError(f"The app stopped: {self.said()}") from None
                time.sleep(0.05)
        raise AssertionError("The app didn't start")

    def __exit__(self, *_) -> None:
        self.web.close()
        self.process.terminate()
        self.process.wait(10)
        self.log.close()

    def said(self) -> str:
        self.log.flush()
        return Path(self.log.name).read_text()

    def get(self, path: str, **more) -> httpx.Response:
        return self.web.get(path, **more)

    def post(self, path: str, body: object = None, **more) -> httpx.Response:
        return self.web.post(path, json={} if body is None else body, **more)

    def put(self, path: str, body: object) -> httpx.Response:
        return self.web.put(path, json=body)

    def state(self) -> dict:
        return self.get("/api/state").json()

    def wait(self, seconds: float = 12, **values) -> dict:
        """Until the state has these values"""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            state = self.state()
            if all(state[k] == v for k, v in values.items()):
                return state
            time.sleep(0.05)
        raise AssertionError(f"Wanted {values}, got { {k: state[k] for k in values} }: {self.said()[-800:]}")
