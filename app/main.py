"""Web remote for the Denon AVR-S660H: serves the page, and passes commands between it and the receiver."""

import asyncio
import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from find import find_receivers, home_networks, try_receiver
from guard import MAX_BODY, Guard, HostRules, Login, RateLimit, own_scripts, split_host
from listen import from_env, old_install, open_ports, own_address
from pydantic import BaseModel, Field, StrictBool, ValidationError
from receiver import Receiver
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.websockets import WebSocketState
from store import Store
from updates import Updates

REPO = "TRENX-TB/Denon-AVR-Web-App"  # where new versions are looked for, and what the page links to
AVR_IP = os.getenv("AVR_IP", "").strip()
AVR_PORT = from_env("AVR_TELNET_PORT") or 23
LOG_LEVEL = os.getenv("LOG_LEVEL", "").strip().upper() or "INFO"
if LOG_LEVEL not in ("DEBUG", "INFO", "WARNING", "ERROR"):
    raise SystemExit("LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR")

logging.basicConfig(level=LOG_LEVEL, format="%(asctime)s [%(levelname)s] %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("denon-controller")

MAX_CLIENTS = 32  # open pages
RATE, BURST = 25, 80  # commands a second from one page or address

HERE = Path(__file__).parent
# The page sits next to this file in the image, and in web/ in the repository
INDEX = next((p for p in (HERE / "index.html", HERE.parent / "web" / "index.html") if p.exists()), HERE / "index.html")


class Page:
    """The page as it is sent: read again when the file changes, so working on it only takes a reload."""

    def __init__(self):
        self.changed, self.body, self.tag, self.version = 0, b"", "", "0.0.0"

    def fresh(self) -> "Page":
        changed = INDEX.stat().st_mtime_ns
        if changed != self.changed:
            text = INDEX.read_text(encoding="utf-8")
            self.body, self.changed, self.tag = own_scripts(text).encode(), changed, f'"{changed:x}"'
            if version := re.search(r'<meta name="version" content="([\d.]+)">', text):
                self.version = version[1]
        return self


page = Page().fresh()
store = Store(os.getenv("CONFIG_DIR", "").strip() or HERE.parent / "config")
receiver = Receiver(port=AVR_PORT, trusted=AVR_IP)
updates = Updates(REPO, page.version)
PASSWORD = os.getenv("APP_PASSWORD", "")
if PASSWORD and not store["salt"]:
    store.set(salt=secrets.token_hex(16))


# ---------------------------------------------------------------- setup


def prepare() -> None:
    """Whoever already used the app never sees the setup page."""
    if AVR_IP and store["env"] != AVR_IP:  # new in the container's settings: it wins, once. Later choices in the app win over it
        store.set(env=AVR_IP, host=AVR_IP, auto=False, setup_done=True)
    elif not store["setup_done"] and not store["setup_again"] and old_install():  # it had no address: search at every start, as before
        store.set(auto=True, setup_done=True)


async def apply() -> None:
    """Connect as the settings say."""
    await receiver.use(store["host"], auto=store["auto"], demo=store["demo"])


def needed() -> bool:
    return not store["setup_done"]


def about_setup() -> dict:
    if not needed():
        return {"needed": False}
    return {"needed": True, "again": store["setup_again"], "demo": store["demo"], "host": store["host"]}


def settings() -> dict:
    return {"demo": store["demo"], "updateCheck": store["update_check"], "saved": store.saved}


# ---------------------------------------------------------------- the app


@asynccontextmanager
async def lifespan(_: FastAPI):
    prepare()
    await apply()
    await receiver.start()
    looking = asyncio.create_task(updates.every_day(lambda: store["update_check"] and not needed()))
    yield
    looking.cancel()
    await receiver.stop()


app = FastAPI(title="Denon AVR web remote", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    Guard,
    rules=HostRules(os.getenv("ALLOWED_HOSTS", "")),
    limit=RateLimit(RATE, BURST),
    login=Login(os.getenv("APP_USERNAME", "").strip() or "admin", PASSWORD, store["salt"]),
    frames=os.getenv("FRAME_ANCESTORS", ""),
)


@app.exception_handler(StarletteHTTPException)
async def say_why(_: Request, err: StarletteHTTPException):
    return JSONResponse({"error": err.detail, "detail": err.detail}, status_code=err.status_code)


@app.exception_handler(RequestValidationError)
async def cannot_read(_: Request, __: RequestValidationError):
    return JSONResponse({"error": "That request can’t be read", "detail": "That request can’t be read"}, status_code=422)


@app.get("/")
@app.get("/setup")
async def serve_ui(request: Request):
    """The same page at both addresses: which one it is depends on whether the app is set up."""
    if needed() != (request.url.path == "/setup"):
        return RedirectResponse("/setup" if needed() else "/", status_code=302)
    now = page.fresh()
    headers = {"cache-control": "no-cache", "etag": now.tag}
    if request.headers.get("if-none-match", "").removeprefix("W/") == now.tag:
        return Response(status_code=304, headers=headers)
    return Response(now.body, media_type="text/html", headers=headers)


@app.get("/healthz")
async def health():
    """The server is up. Says nothing about the receiver: it may simply be switched off."""
    return {"status": "ok"}


@app.get("/api/app")
async def about():
    """What the page asks first"""
    return {
        "version": page.version,
        "repository": f"https://github.com/{REPO}",
        "setup": about_setup(),
        "settings": settings(),
        "update": updates.status(),
    }


# ---------------------------------------------------------------- setting it up


class SetupAnswers(BaseModel):
    cancel: StrictBool = False
    demo: StrictBool = False
    host: str = Field("", max_length=253)


class WhatToReset(BaseModel):
    what: Literal["setup"]


class NewSettings(BaseModel):
    demo: StrictBool | None = None
    updateCheck: StrictBool | None = None  # noqa: N815  (its name in the API)


class Address(BaseModel):
    host: str = Field(min_length=1, max_length=253)


async def checked(host: str) -> str:
    host = host.strip()
    if not host:
        raise HTTPException(400, "Enter the receiver’s address")
    try:
        await receiver.check_address(host)
    except ValueError as err:
        raise HTTPException(400, str(err)) from None
    return host


@app.post("/api/setup")
async def finish_setup(answers: SetupAnswers):
    if not needed():
        raise HTTPException(409, "The app is already set up")
    if answers.cancel:  # started again by mistake
        if not store["setup_again"]:
            raise HTTPException(400, "Set the app up first")
        store.set(setup_done=True, setup_again=False)
        return {"ok": True}
    if answers.demo:
        store.set(demo=True, setup_done=True, setup_again=False)
    else:
        store.set(host=await checked(answers.host), auto=False, demo=False, setup_done=True, setup_again=False)
    await apply()
    return {"ok": True}


@app.post("/api/reset")
async def start_again(_: WhatToReset):
    """The setup page once more. Everything is kept, and it can be left."""
    store.set(setup_done=False, setup_again=True)
    return {"ok": True}


@app.post("/api/scan")
async def scan(request: Request):
    networks = home_networks(split_host(request.headers.get("host", "")), request.client.host if request.client else None)
    return {"receivers": await find_receivers(networks), "networks": [str(n) for n in networks]}


@app.post("/api/connection/test")
async def test_address(body: Address):
    host = await checked(body.host)
    if host == receiver.host and receiver.state["connected"] and not receiver.demo:
        return {"host": host, "name": "", "model": ""}  # it takes one connection at a time, and this app has it
    try:
        return await try_receiver(host, AVR_PORT, trusted=host == AVR_IP)
    except ValueError as err:
        raise HTTPException(400, str(err)) from None


@app.put("/api/settings")
async def change_settings(new: NewSettings):
    if new.updateCheck is not None:
        store.set(update_check=new.updateCheck)
    if new.demo is not None and new.demo != store["demo"]:
        store.set(demo=new.demo)
        if not (new.demo or store["host"] or store["auto"]):  # only the demo was ever set up
            store.set(setup_done=False, setup_again=False)
        await apply()
    return settings()


@app.get("/api/update")
async def about_update():
    return updates.status()


@app.post("/api/update/check")
async def look_for_update():
    return await updates.check()


# ---------------------------------------------------------------- the remote


class CommandPayload(BaseModel):
    command: str = Field(max_length=40)
    value: str | int | float | None = None

    @property
    def text(self) -> str | None:
        return None if self.value is None else str(self.value)


class IPConfigPayload(BaseModel):
    ip: str = Field(max_length=253)


@app.get("/api/state")
async def get_state():
    return receiver.snapshot()


@app.post("/api/command")
async def post_command(payload: CommandPayload):
    await receiver.execute_action(payload.command, payload.text)
    return {"status": "ok", "state": receiver.snapshot()}


@app.post("/api/config/ip")
async def update_avr_ip(payload: IPConfigPayload):
    """Another receiver, from the page or a script. Nothing, or "auto", searches the network."""
    host = payload.ip.strip()
    auto = host.lower() in ("", "auto")
    if not auto:
        try:
            await receiver.check_address(host)
        except ValueError as err:
            raise HTTPException(status_code=422, detail=str(err)) from None
    store.set(host="" if auto else host, auto=auto, demo=False, setup_done=True, setup_again=False)
    await apply()
    return {"status": "ok", "host": store["host"]}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    if len(receiver.clients) >= MAX_CLIENTS:
        return await websocket.close(code=1013, reason="Too many pages open")
    await websocket.accept()
    receiver.clients.add(websocket)
    limit = RateLimit(RATE, BURST, keep=1)
    try:
        await websocket.send_text(json.dumps(receiver.snapshot()))
        while websocket.client_state is WebSocketState.CONNECTED:
            text = await websocket.receive_text()
            if not limit.allow("page"):
                continue
            try:
                payload = CommandPayload.model_validate_json(text)
            except ValidationError:
                logger.warning("Ignored a message that isn't a command")
                continue
            if not await receiver.execute_action(payload.command, payload.text):
                await websocket.send_text(json.dumps(receiver.snapshot()))  # the page shows a change at once: take it back
    except (WebSocketDisconnect, RuntimeError, KeyError):
        pass  # the page was closed, or sent something that isn't text
    finally:
        receiver.clients.discard(websocket)


def main() -> None:
    sockets = open_ports()
    opened = [s.getsockname()[1] for s in sockets]
    logger.info(
        "Version %s, listening on %s. With a network address of its own (br0, host), open http://%s:%s",
        page.version, " and ".join(f":{p}" for p in opened), own_address() or "THIS-ADDRESS", opened[0],
    )  # fmt: skip
    config = uvicorn.Config(
        app,
        log_level="debug" if LOG_LEVEL == "DEBUG" else "warning",
        access_log=LOG_LEVEL == "DEBUG",
        server_header=False,
        ws_max_size=MAX_BODY,
        limit_concurrency=200,
        timeout_graceful_shutdown=3,
    )
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == "__main__":
    main()
