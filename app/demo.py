"""A pretend receiver, for Demo Mode and for the tests. It answers the lines the app sends as the real one does over Telnet.

Nothing leaves the app: `connect()` gives the same two ends a network connection has, only without a network.
"""

import asyncio

# One value each: how a line starts, and the value after it. "PSBAS UP" and "MVDOWN" step the numbers.
VALUES = {
    "PW": "ON", "Z2": "OFF", "Z2MU": "OFF", "MV": "455", "MU": "OFF", "SI": "SAT/CBL", "MS": "DOLBY DIGITAL",
    "PSDYNEQ ": "ON", "PSDYNVOL ": "LIT", "PSMULTEQ:": "AUDYSSEY", "PSREFLEV ": "0", "PSCINEQ ": "OFF", "PSRSTR ": "OFF", "PSSWL ": "50",
    "PSBAS ": "50", "PSTRE ": "50", "PSTONE CTRL ": "OFF", "PSDEH ": "LOW", "PSDRC ": "AUTO", "PSLFE ": "00", "PSDELAY ": "000",
    "PSLOM ": "OFF", "PSSWR ": "ON", "PSCINEMA EQ.": "OFF", "PSEFF ": "10", "PSRSZ ": "M",
    "DIM ": "BRI", "ECO": "AUTO", "SLP": "OFF", "STBY": "OFF", "SPPR ": "1", "BTTX ": "OFF", "MNZST ": "OFF", "MNMEN ": "OFF",
    "VSAUDIO ": "AMP", "VSSC": "AUTO", "VSVPM": "AUTO", "VSMONI": "AUTO",
}  # fmt: skip
NAMES = {
    "SAT/CBL": "Cable Box", "MPLAY": "Streamer", "BD": "Blu-ray", "GAME": "Console", "AUX1": "Computer", "TV": "TV Audio",
    "PHONO": "Turntable",
}  # fmt: skip
UNUSED = ("AUX2", "8K", "USB/IPOD")
SPEAKERS = {"FRO": "SMA", "CEN": "SMA", "SUA": "SMA", "SWM": "YES"}
QUICK = {
    "1": ("SAT/CBL", "455", "DOLBY DIGITAL"),
    "2": ("GAME", "50", "VIDEO GAME"),
    "3": ("PHONO", "42", "STEREO"),
    "4": ("BT", "38", "STEREO"),
}
SIGNAL = {"SAT/CBL": ("DOLBY_DIGITAL", "48K"), "BD": ("DTS_HD_MSTR", "96K"), "GAME": ("MULTI_CH_PCM", "48K")}
LONGEST_FIRST = sorted(VALUES, key=len, reverse=True)


def step(digits: str, up: bool, by: int = 5, low: int = 0, high: int = 980) -> str:
    """The receiver's half steps: 45, 455, 46"""
    value = max(low, min(high, int(digits.ljust(3, "0")) + (by if up else -by)))
    return f"{value:03d}".removesuffix("0")


class DemoReceiver:
    def __init__(self):
        self.values = dict(VALUES)
        self.levels = {"FL": "50", "FR": "50", "C": "515", "SL": "495", "SR": "50", "SW": "48"}
        self.quick = dict(QUICK)
        self.zone2_volume = "40"

    def answers(self, line: str) -> list[str]:
        line = line.strip()
        if special := self._special(line):
            return special
        for start in LONGEST_FIRST:
            if line.startswith(start.rstrip()):
                value = line[len(start.rstrip()) :].strip()
                if value in ("UP", "DOWN"):
                    whole_steps = start in ("PSBAS ", "PSTRE ")
                    low, high = (440, 560) if whole_steps else (0, 980)
                    self.values[start] = step(self.values[start], value == "UP", 10 if whole_steps else 5, low, high)
                elif value and value != "?":
                    self.values[start] = value
                return [f"{start}{self.values[start]}"]
        return []  # a real one is silent too when it doesn't know a command

    def _special(self, line: str) -> list[str] | None:
        values = self.values
        match line:
            case "SSFUN ?":
                return [f"SSFUN{code} {name}" for code, name in NAMES.items()] + ["SSFUN END"]
            case "SSSOD ?":
                return [f"SSSOD{code} DEL" for code in UNUSED] + ["SSSOD END"]
            case "SSSPC ?":
                return [f"SSSPC{kind} {size}" for kind, size in SPEAKERS.items()]
            case "CV?":
                return [f"CV{name} {level}" for name, level in self.levels.items()] + ["CVEND"]
            case "Z2?":
                return [f"Z2{values['Z2']}", f"Z2{self.zone2_volume}", f"Z2MU{values['Z2MU']}"]
            case "Z2UP" | "Z2DOWN":
                self.zone2_volume = step(self.zone2_volume.ljust(3, "0"), line == "Z2UP", 10)
                return [f"Z2{self.zone2_volume}"]
            case "Z2SOURCE":
                return ["Z2SOURCE"]
            case "SYSDA ?":
                return [f"SYSDA {SIGNAL.get(values['SI'], ('PCM', ''))[0]}"]
            case "SSINFAISFSV ?":
                return [f"SSINFAISFSV {SIGNAL.get(values['SI'], ('', '48K'))[1]}"]
            case "SSINFSIGRES ?":
                return ["SSINFSIGRES I 1080P", "SSINFSIGRES O 4K"]
            case "SD ?":
                return ["SDHDMI" if values["SI"] in SIGNAL else "SDAUTO"]
            case "MSMOVIE" | "MSMUSIC" | "MSGAME":
                values["MS"] = {"MSMOVIE": "DOLBY DIGITAL", "MSMUSIC": "STEREO", "MSGAME": "VIDEO GAME"}[line]
                return [f"MS{values['MS']}"]
        if line.startswith("MSQUICK") and line[7:8] in self.quick:
            if line.endswith("MEMORY"):
                self.quick[line[7]] = (values["SI"], values["MV"], values["MS"])
                return []
            values["SI"], values["MV"], values["MS"] = self.quick[line[7]]
            return [f"SI{values['SI']}", f"MV{values['MV']}", f"MS{values['MS']}"]
        if line.startswith("CV"):
            name, _, way = line[2:].partition(" ")
            if name in self.levels:
                if way in ("UP", "DOWN"):
                    self.levels[name] = step(self.levels[name], way == "UP", low=380, high=620)
                return [f"CV{name} {self.levels[name]}"]
        return None

    def connect(self) -> tuple[asyncio.StreamReader, "DemoWriter"]:
        reader = asyncio.StreamReader()
        return reader, DemoWriter(self, reader)


class DemoWriter:
    """The end the app writes to; the answers come out of the reader."""

    def __init__(self, receiver: DemoReceiver, reader: asyncio.StreamReader):
        self._receiver, self._reader = receiver, reader
        self._closed = False

    def write(self, data: bytes) -> None:
        for line in data.decode().split("\r"):
            if line and not self._closed:
                for answer in self._receiver.answers(line):
                    self._reader.feed_data(f"{answer}\r".encode())

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._reader.feed_eof()

    async def wait_closed(self) -> None:
        pass

    def get_extra_info(self, _name: str) -> None:
        return None
