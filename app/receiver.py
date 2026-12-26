"""The receiver: its Telnet connection, what it said last, and the commands the page sends."""

import asyncio
import json
import logging
import socket
import time

import httpx
from defusedxml import ElementTree
from demo import DemoReceiver
from fastapi import WebSocket
from find import about_receiver, find_receivers
from guard import receiver_address

logger = logging.getLogger("denon-controller")

MAX_COMMAND = 120  # characters in one receiver command
MAX_WAITING = 200  # commands waiting for their turn; the receiver takes about 20 a second
MAX_LINE = 8192  # bytes from the receiver without a line end
MAX_XML = 1_000_000
MAX_INPUTS = 64
RETRY_SECONDS = 4
SEARCH_SECONDS = 30  # between two searches of the network
FIRST_ANSWER = 10  # seconds a new connection has to say something
CONNECTING = 45  # seconds of trying before the page says Offline

DEFAULT_INPUT_ORDER = [
    ("SAT/CBL", "CBL / SAT"),
    ("MPLAY", "Media Player"),
    ("BD", "Blu-ray"),
    ("GAME", "Game"),
    ("AUX1", "AUX1"),
    ("AUX2", "AUX2"),
    ("8K", "8K"),
    ("TV", "TV Audio"),
    ("PHONO", "Phono"),
    ("NET", "HEOS / Net"),
    ("BT", "Bluetooth"),
    ("TUNER", "Tuner"),
    ("USB/IPOD", "USB"),
]

FRIENDLY_SOUND_MODES = {
    "STEREO": "Stereo",
    "MCH STEREO": "Multi Ch Stereo",
    "MULTI CH STEREO": "Multi Ch Stereo",
    "DOLBY DIGITAL": "Dolby Audio - Dolby Surround",
    "DOLBY SURROUND": "Dolby Audio - Dolby Surround",
    "DOLBY ATMOS": "Dolby Audio - Dolby Surround",
    "DTS SURROUND": "DTS Surround",
    "MONO MOVIE": "Mono Movie",
    "VIDEO GAME": "Video Game",
    "VIRTUAL": "Virtual",
    "DIRECT": "Direct",
    "PURE DIRECT": "Pure Direct",
    "AUTO": "Auto",
}

SYNC_QUERIES = [
    "PW?", "Z2?", "MV?", "MU?", "SI?", "MS?", "SSFUN ?", "SSSOD ?", "SSSPC ?", "CV?", "PSDYNEQ ?", "PSDYNVOL ?",
    "PSMULTEQ: ?", "PSREFLEV ?", "PSCINEQ ?", "PSRSTR ?", "PSSWL ?", "DIM ?", "ECO?", "SLP?", "MNMEN?",
]  # fmt: skip

NAV_COMMANDS = {
    "UP": "MNCUP",
    "DOWN": "MNCDN",
    "LEFT": "MNCLT",
    "RIGHT": "MNCRT",
    "ENTER": "MNENT",
    "OPTION": "MNOPT",
    "INFO": "MNINF",
    "BACK": "MNRTN",
    "SETUP_ON": "MNMEN ON",
    "SETUP_OFF": "MNMEN OFF",
}

# Settings that are sent and then asked back, so every open page shows what the receiver made of it
SET_AND_ASK = {
    "DYNAMIC_EQ": ("PSDYNEQ {}", "PSDYNEQ ?"),
    "DYNAMIC_VOL": ("PSDYNVOL {}", "PSDYNVOL ?"),
    "MULTEQ": ("PSMULTEQ:{}", "PSMULTEQ: ?"),
    "REF_LEV_OFFSET": ("PSREFLEV {}", "PSREFLEV ?"),
    "CINEMA_EQ": ("PSCINEQ {}", "PSCINEQ ?"),
    "RESTORER": ("PSRSTR {}", "PSRSTR ?"),
    "SW_ADJUST": ("PSSWL {}", "PSSWL ?"),
    "DIMMER": ("DIM {}", "DIM ?"),
    "ECO": ("ECO{}", "ECO?"),
}

# Receiver lines that are one value: how the line starts, and where the value goes
PLAIN_VALUES = {
    "PSDYNEQ ": "dynamic_eq",
    "PSDYNVOL ": "dynamic_vol",
    "PSMULTEQ:": "multeq",
    "PSREFLEV ": "ref_lev_offset",
    "PSCINEQ ": "cinema_eq",
    "PSRSTR ": "restorer",
    "DIM ": "dimmer",
    "ECO": "eco",
    "SLP": "sleep",
}


def half_steps(digits: str) -> float:
    """The receiver's levels: '50' is 50, '505' is 50.5"""
    return float(digits[:2]) + (0.5 if len(digits) == 3 else 0.0)


class Receiver:
    def __init__(self, port: int = 23, trusted: str = ""):
        self.port = port
        self.trusted = trusted  # AVR_IP: whoever runs the server may use any address
        self.host = ""
        self.auto = False  # without an address: search the network
        self.demo = False
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self._waiting = 0
        self._wake = asyncio.Event()  # another receiver was chosen: don't sit out the pause before the next try
        self._tasks: set[asyncio.Task] = set()
        self._trouble: float | None = None  # when the connection was lost, or first tried
        self._last_link = ""
        self._last_warning = ""
        self._forget()

    def _forget(self) -> None:
        """Nothing is known about the receiver yet, or about the one that was just chosen."""
        self.inputs_map: dict[str, dict] = {
            code: {"id": code, "default_name": label, "name": label, "visible": True} for code, label in DEFAULT_INPUT_ORDER
        }
        self.state: dict = {
            "connected": False,
            "receiver": "",  # what it calls itself: the page's title
            "zone_name": "MAIN ZONE",
            "power": "STANDBY",
            "zone2_power": "OFF",
            "volume": 50.5,
            "volume_db": -29.5,
            "mute": False,
            "input": "SAT/CBL",
            "input_name": "CBL / SAT",
            "inputs": list(self.inputs_map.values()),
            "sound_mode": "MCH STEREO",
            "sound_mode_label": "Multi Ch Stereo",
            "sound_category": "Movie",
            "active_speakers": ["FL", "C", "FR", "SL", "SR"],
            "configured_speakers": {"FL": True, "C": True, "FR": True, "SL": True, "SR": True, "SW": True},
            "channel_levels": {"FL": 0.0, "C": 0.0, "FR": 0.0, "SL": 0.0, "SR": 0.0, "SW": 0.0},
            "quick_selects": {str(n): f"Quick Select {n}" for n in range(1, 5)},
            "dynamic_eq": "ON",
            "dynamic_vol": "OFF",
            "multeq": "AUDYSSEY",
            "ref_lev_offset": "0",
            "cinema_eq": "OFF",
            "restorer": "OFF",
            "sw_adjust": "ON",
            "sw_level": 50.0,
            "sw_level_db": 0.0,
            "dimmer": "BRI",
            "eco": "AUTO",
            "sleep": "OFF",
            "setup_menu": False,
            "last_raw": "",
        }

    def link(self, now: float | None = None) -> str:
        """'online', 'connecting' or 'offline'. Not having reached it yet isn't the same as it being off: it is 'connecting' while the
        app is still trying, and 'offline' once that has gone on too long."""
        if self.state["connected"]:
            self._trouble = None
            return "online"
        now = time.monotonic() if now is None else now
        if self._trouble is None:
            self._trouble = now
        return "connecting" if now - self._trouble < CONNECTING else "offline"

    def snapshot(self) -> dict:
        """Everything the page shows"""
        host = "Demo" if self.demo else self.host
        return {
            **self.state,
            "host": host,
            "link": self.link(),
            "demo": self.demo,
            "searching": self.auto and not self.host,
            "port": self.port,
        }

    # ---------------------------------------------------------------- state

    def _refresh_derived_state(self) -> None:
        state = self.state
        state["inputs"] = list(self.inputs_map.values())
        current = state["input"]
        state["input_name"] = self.inputs_map[current]["name"] if current in self.inputs_map else current

        mode = state["sound_mode"].upper().strip()
        state["sound_mode_label"] = FRIENDLY_SOUND_MODES.get(mode, mode.title())

        if mode in ("DIRECT", "PURE DIRECT", "AUTO"):
            state["sound_category"] = "Pure"
        elif mode == "VIDEO GAME":
            state["sound_category"] = "Game"
        elif mode in ("STEREO", "MCH STEREO", "MULTI CH STEREO"):  # in every list: stay in the one chosen last
            if state["sound_category"] not in ("Movie", "Music", "Game"):
                state["sound_category"] = "Movie"
        else:
            state["sound_category"] = "Movie"

        fitted = state["configured_speakers"]
        if mode in ("PURE DIRECT", "DIRECT"):
            state["active_speakers"] = ["FL", "FR"]
        elif mode == "STEREO":
            state["active_speakers"] = ["FL", "FR"] + (["SW"] if fitted["SW"] else [])
        else:
            state["active_speakers"] = [sp for sp in ("FL", "C", "FR", "SL", "SR", "SW") if fitted[sp]]

    def _name_input(self, code: str, name: str, default: str | None = None) -> None:
        if code in self.inputs_map:
            self.inputs_map[code]["name"] = name
        elif len(self.inputs_map) < MAX_INPUTS:
            self.inputs_map[code] = {"id": code, "default_name": default or code, "name": name, "visible": True}

    async def broadcast_state(self) -> None:
        if not self.clients:
            return
        now = self.snapshot()
        self._last_link = now["link"]
        payload = json.dumps(now)

        async def send(ws: WebSocket) -> None:
            try:  # one phone that has gone to sleep mustn't hold up the others; it connects again when it wakes
                await asyncio.wait_for(ws.send_text(payload), timeout=2)
            except Exception:
                self.clients.discard(ws)
                self._background(self._hang_up(ws))

        await asyncio.gather(*(send(ws) for ws in list(self.clients)))

    @staticmethod
    async def _hang_up(ws: WebSocket) -> None:
        try:
            await asyncio.wait_for(ws.close(code=1013), timeout=5)
        except Exception:
            pass  # it was already gone

    # ---------------------------------------------------------------- connection

    def _background(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)  # asyncio only keeps a weak reference
        task.add_done_callback(self._tasks.discard)
        return task

    async def start(self) -> None:
        self._background(self._connection_loop())
        self._background(self._watch_link())

    async def stop(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._close_socket()

    async def use(self, host: str = "", *, auto: bool = False, demo: bool = False) -> None:
        """Connect to this receiver from now on. With neither an address, auto nor demo, wait until there is one."""
        if (host, demo) != (self.host, self.demo):
            self._forget()
        self.host, self.auto, self.demo = host, auto, demo
        self._trouble, self._last_warning = None, ""
        self._wake.set()
        await self._close_socket()
        await self.broadcast_state()

    async def check_address(self, host: str) -> str:
        """The IP address behind it. A ValueError says why it can't be a receiver's."""
        return host if host == self.trusted else await receiver_address(host)

    async def _watch_link(self) -> None:
        """Connecting turns into Offline by time alone: tell the open pages when it does."""
        while True:
            await asyncio.sleep(5)
            if self.link() != self._last_link:
                await self.broadcast_state()

    async def _pause(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except TimeoutError:
            pass

    def _warn(self, text: str) -> None:
        """Once for each problem, not at every try: a receiver can be off for weeks."""
        if text != self._last_warning:
            self._last_warning = text
            logger.warning(text)

    async def _connection_loop(self) -> None:
        while True:
            self._wake.clear()
            if not (self.host or self.auto or self.demo):
                await self._wake.wait()  # not set up yet
                continue
            if not self.host and not self.demo and not await self._search():
                await self._pause(SEARCH_SECONDS)
                continue
            chosen = self.host, self.demo
            try:
                await self._converse()
            except Exception as err:
                if chosen == (self.host, self.demo):
                    self._warn(f"Not connected to {self.host}: {err or type(err).__name__}. Trying again every {RETRY_SECONDS} s")
            await self._close_socket()
            if self.auto and self.link() == "offline":
                self.host = ""  # it may have another address by now
            await self.broadcast_state()
            await self._pause(RETRY_SECONDS)

    async def _search(self) -> bool:
        try:
            found = await find_receivers()
        except Exception as err:
            found = []
            self._warn(f"The search failed: {err}")
        if found and self.auto and not self.host:
            self.host = found[0]["host"]
            logger.info("Found a receiver at %s", self.host)
            return True
        self._warn("No receiver found on the network. Set its address in the app")
        await self.broadcast_state()
        return False

    async def _converse(self) -> None:
        """One connection, from the first question until it ends."""
        host, demo = self.host, self.demo
        if demo:
            address, (reader, writer) = "", DemoReceiver().connect()
        else:
            address = await self.check_address(host)
            reader, writer = await asyncio.wait_for(asyncio.open_connection(address, self.port), timeout=5)
        if (host, demo) != (self.host, self.demo):
            writer.close()
            return  # another one was chosen in the meantime
        self.reader, self.writer = reader, writer
        self._keep_checking(writer.get_extra_info("socket"))
        jobs = [
            self._background(self.sync_all_status()),
            self._background(self.fetch_xml_metadata(address)),
            self._background(self._learn_name(address)),
        ]
        try:
            await self._read_loop(reader)
        finally:
            for job in jobs:
                job.cancel()

    @staticmethod
    def _keep_checking(sock: socket.socket | None) -> None:
        """A receiver that loses its power can't say goodbye: without these checks it would look connected for hours."""
        if not sock:
            return
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for option, value in (("TCP_KEEPIDLE", 15), ("TCP_KEEPINTVL", 5), ("TCP_KEEPCNT", 3), ("TCP_USER_TIMEOUT", 30_000)):
            if hasattr(socket, option):  # not on every system
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, option), value)

    async def _close_socket(self) -> None:
        writer, self.reader, self.writer = self.writer, None, None
        self.state["connected"] = False
        if writer:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=2)
            except Exception:
                pass  # it was already gone

    async def _read_loop(self, reader: asyncio.StreamReader) -> None:
        buffer = b""
        while reader is self.reader:
            try:
                data = await asyncio.wait_for(reader.read(512), None if self.state["connected"] else FIRST_ANSWER)
            except TimeoutError:
                said = "it stopped answering" if self.state["connected"] else "it doesn't answer like a Denon receiver"
                raise ConnectionError(said) from None
            if not data:
                raise ConnectionResetError("the receiver closed the connection")
            buffer += data
            while b"\r" in buffer and reader is self.reader:
                raw, buffer = buffer.split(b"\r", 1)
                if line := raw.decode("utf-8", errors="ignore").strip():
                    if not self.state["connected"]:  # only now: a port that opens isn't a receiver yet
                        self.state["connected"], self._last_warning = True, ""
                        logger.info("Connected to %s", "the demo" if self.demo else f"{self.host}:{self.port}")
                    self._parse_response(line)
                    self._refresh_derived_state()
                    await self.broadcast_state()
            if len(buffer) > MAX_LINE:
                raise ConnectionError("that isn't a Denon receiver: no line end in its answer")

    async def _learn_name(self, address: str) -> None:
        if self.demo:
            return
        about = await about_receiver(address)
        if name := about["name"] or about["model"]:
            self.state["receiver"] = name
            await self.broadcast_state()

    async def fetch_xml_metadata(self, address: str | None = None) -> None:
        """Names of the zone and the inputs from the receiver's own web server, for models that don't send them over Telnet."""
        if self.demo or not self.writer:
            return
        address = address or self.writer.get_extra_info("peername")[0]
        name = f"[{address}]" if ":" in address else address
        async with httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False) as client:
            for port in ("", ":8080"):
                try:
                    body = b""
                    async with client.stream("GET", f"http://{name}{port}/goform/formMainZone_MainZoneXmlStatus.xml") as resp:
                        if resp.status_code != 200:
                            continue
                        async for part in resp.aiter_bytes():
                            body += part
                            if len(body) > MAX_XML:
                                raise ValueError("answer too large")
                    self._parse_names(ElementTree.fromstring(body))
                except Exception as err:
                    logger.debug("No names from the web server%s: %s", port, err)
                    continue
                self._refresh_derived_state()
                await self.broadcast_state()
                return

    def _parse_names(self, root) -> None:
        def values(path: str) -> list[str]:
            return [(el.text or "").strip() for el in root.findall(path)]

        if zone := (root.findtext("./RenameZone/value") or "").strip():
            self.state["zone_name"] = zone
        names = values("./RenameSource/value/value") or values("./RenameSource/value")
        in_use = values("./SourceDelete/value")
        for i, code in enumerate(c for c in values("./InputFuncList/value") if c):
            key = code.upper()
            if key not in self.inputs_map:
                self._name_input(key, code, code)
            if key not in self.inputs_map:
                break  # full
            if i < len(names) and names[i]:
                self.inputs_map[key]["name"] = names[i]
            if i < len(in_use) and in_use[i]:
                self.inputs_map[key]["visible"] = in_use[i].upper() == "USE"

    # ---------------------------------------------------------------- from the receiver

    def _parse_response(self, line: str) -> None:
        logger.debug("AVR -> %r", line)
        state = self.state
        state["last_raw"] = line

        if line in ("PWON", "PWSTANDBY"):
            state["power"] = line[2:]
        elif line in ("Z2ON", "Z2OFF"):
            state["zone2_power"] = line[2:]
        elif line in ("MUON", "MUOFF"):
            state["mute"] = line == "MUON"
        elif line.startswith("MV") and not line.startswith("MVMAX"):
            digits = line[2:].strip()
            if digits.isdecimal() and len(digits) in (2, 3):
                state["volume"] = half_steps(digits)
                state["volume_db"] = round(state["volume"] - 80.0, 1)
        elif line.startswith("SI"):
            state["input"] = line[2:].strip()
        elif line.startswith("SSFUN"):  # an input's name: "SSFUNSAT/CBL STREAMER"
            code, _, name = line[5:].strip().partition(" ")
            if name.strip() and code != "?":
                self._name_input(code.upper(), name.strip())
        elif line.startswith("SSSOD"):  # an input in use or not: "SSSODBD DEL"
            code, _, flag = line[5:].strip().upper().partition(" ")
            if code in self.inputs_map and flag.strip() in ("USE", "DEL"):
                self.inputs_map[code]["visible"] = flag.strip() == "USE"
        elif line.startswith("SSQSN"):  # a Quick Select's name: "SSQSN1 Films"
            if line[5:6] in ("1", "2", "3", "4") and line[6:].strip():
                state["quick_selects"][line[5]] = line[6:].strip()
        elif line.startswith("SSSPC"):  # a speaker's size: "SSSPCCEN SML", "SSSPCCEN NON"
            kind, _, size = line[5:].strip().upper().partition(" ")
            missing = ("NO", "NON", "OFF") if kind == "SWM" else ("NON",)
            if size:
                for speaker in {"FRO": ("FL", "FR"), "CEN": ("C",), "SUA": ("SL", "SR"), "SWM": ("SW",)}.get(kind, ()):
                    state["configured_speakers"][speaker] = size.strip() not in missing
        elif line.startswith("CV") and not line.startswith("CVEND"):  # a speaker's level: "CVFL 505"
            channel, _, digits = line[2:].strip().upper().partition(" ")
            if channel in state["channel_levels"] and digits.strip().isdecimal():
                state["channel_levels"][channel] = round(half_steps(digits.strip()) - 50.0, 1)
        elif line.startswith("MS") and not line.startswith("MSQUICK"):
            state["sound_mode"] = line[2:].strip()
        elif line.startswith("PSSWL "):
            value = line[6:].strip()
            if value in ("ON", "OFF"):
                state["sw_adjust"] = value
            elif value.isdecimal():
                state["sw_level"] = half_steps(value)
                state["sw_level_db"] = round(state["sw_level"] - 50.0, 1)
        elif line.startswith("MNMEN "):
            state["setup_menu"] = line[6:].strip() == "ON"
        else:
            for start, key in PLAIN_VALUES.items():
                if line.startswith(start):
                    state[key] = line[len(start) :].strip()
                    break

    # ---------------------------------------------------------------- to the receiver

    async def send_raw(self, cmd: str) -> None:
        cmd = cmd.strip()
        if not cmd:
            return
        if len(cmd) > MAX_COMMAND or not cmd.isprintable():  # a line break would start a second command
            logger.warning("Not sent, not one plain line: %r", cmd[:60])
            return
        if self._waiting >= MAX_WAITING:
            logger.warning("Not sent, too many commands waiting: %r", cmd)
            return
        self._waiting += 1
        try:
            async with self._lock:
                if not self.writer:
                    logger.info("Not sent, no receiver connected: %r", cmd)
                    return
                logger.debug("AVR <- %r", cmd)
                try:
                    self.writer.write(f"{cmd}\r".encode())
                    await self.writer.drain()
                    await asyncio.sleep(0.05)
                except Exception as err:
                    logger.error("Sending %r failed: %s", cmd, err)
                    await self._close_socket()
        finally:
            self._waiting -= 1

    async def sync_all_status(self) -> None:
        for query in SYNC_QUERIES:
            if not self.writer:
                return
            await self.send_raw(query)
            await asyncio.sleep(0.06)

    async def execute_action(self, command: str, value: str | None = None) -> bool:
        """False if there is no receiver to send it to"""
        if not self.writer:
            return False
        await self._execute(command.upper(), value)
        return True

    async def _execute(self, c: str, value: str | None) -> None:
        if c == "POWER":
            await self.send_raw("PWON" if value == "ON" else "PWSTANDBY")
        elif c == "ZONE2_POWER":
            await self.send_raw("Z2ON" if value == "ON" else "Z2OFF")
        elif c == "VOLUME_STEP":
            await self.send_raw("MVUP" if value == "UP" else "MVDOWN")
        elif c == "VOLUME_SET":
            await self._set_volume(value)
        elif c == "MUTE":
            target = value if value in ("ON", "OFF") else "OFF" if self.state["mute"] else "ON"
            await self.send_raw(f"MU{target}")
        elif c == "SYNC":
            self._background(self.fetch_xml_metadata())
            await self.sync_all_status()
        elif not value:
            return
        elif c == "INPUT":
            await self.send_raw(f"SI{value}")
        elif c == "SOUND_MODE":
            await self.send_raw(f"MS{value}")
            await asyncio.sleep(0.1)
            await self.send_raw("MS?")
            await self.send_raw("CV?")
        elif c == "QUICK_SELECT":
            await self.send_raw(f"MSQUICK{value}")
        elif c == "CHANNEL_STEP":  # "FL UP", "C DOWN"
            await self.send_raw(f"CV{value}")
            await self.send_raw("CV?")
        elif c == "NAV":
            if value == "SETUP_TOGGLE":
                value = "SETUP_OFF" if self.state["setup_menu"] else "SETUP_ON"
            if value in NAV_COMMANDS:
                await self.send_raw(NAV_COMMANDS[value])
                if value.startswith("SETUP_"):
                    await self.send_raw("MNMEN?")
        elif c in SET_AND_ASK:
            setting, question = SET_AND_ASK[c]
            await self.send_raw(setting.format(value))
            await self.send_raw(question)
        elif c == "SLEEP":
            await self.send_raw(f"SLP{value}")
        elif c == "RAW":
            await self.send_raw(value)

    async def _set_volume(self, value: str | None) -> None:
        try:
            volume = max(0.0, min(98.0, float(value or 0)))
            whole = int(volume)
        except ValueError:
            return
        half = volume - whole >= 0.25
        self.state["volume"] = whole + (0.5 if half else 0.0)
        self.state["volume_db"] = round(self.state["volume"] - 80.0, 1)
        await self.send_raw(f"MV{whole:02d}{'5' if half else ''}")
        await self.broadcast_state()
