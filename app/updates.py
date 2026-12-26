"""Is there a newer version? Reads two public files of the project on GitHub: web/package.json for the version, CHANGELOG.md for what
is new (entries that start with "## 1.2.3"). Nothing is sent but the request itself, nothing is downloaded to run, and the app never
updates itself. What comes back isn't trusted: one fixed address, no redirects, a size limit, a strict version number, plain text.
"""

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable

import httpx

logger = logging.getLogger("denon-controller")
DAY, HOUR = 24 * 3600, 3600
AGAIN = 60  # seconds between two looks by hand
VERSION = re.compile(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})", re.ASCII)


def number(version: object) -> tuple[int, ...] | None:
    match = VERSION.fullmatch(version) if isinstance(version, str) else None
    return tuple(map(int, match.groups())) if match else None


def newer(a: object, b: object) -> bool:
    x, y = number(a), number(b)
    return bool(x and y and x > y)


class Updates:
    def __init__(self, repo: str, current: str, base: str | None = None):
        self.base = base or f"https://raw.githubusercontent.com/{repo}/main"
        self.name = repo.split("/")[-1]
        self.current = current
        self.last: dict = {"latest": None, "notes": "", "error": None}
        self.looked = float("-inf")
        self._lock = asyncio.Lock()

    def status(self) -> dict:
        return {"current": self.current, **self.last, "newer": newer(self.last["latest"], self.current)}

    async def check(self) -> dict:
        async with self._lock:  # two pages asking at once: one look
            if time.monotonic() - self.looked > AGAIN:
                await self._look()
                self.looked = time.monotonic()
        return self.status()

    async def every_day(self, wanted: Callable[[], bool]) -> None:
        await asyncio.sleep(60)
        while True:
            if wanted() and time.monotonic() - self.looked > DAY - HOUR:
                await self.check()
            await asyncio.sleep(HOUR)

    async def _look(self) -> None:
        try:
            async with (
                asyncio.timeout(15),
                httpx.AsyncClient(timeout=10, follow_redirects=False, headers={"user-agent": self.name}) as client,
            ):
                try:
                    latest = json.loads(await self._read(client, "web/package.json", 64_000)).get("version")
                except (ValueError, AttributeError) as err:
                    raise Refused("GitHub sent something unexpected") from err
                if not number(latest):
                    raise Refused("GitHub sent no version number")
                notes = ""
                if newer(latest, self.current):
                    try:
                        notes = self._notes(await self._read(client, "CHANGELOG.md", 512_000))
                    except (Refused, httpx.HTTPError, ValueError):
                        pass  # the version is what matters
            self.last = {"latest": latest, "notes": notes, "error": None}
        except Refused as err:
            self.last = {**self.last, "error": str(err)}
        except (httpx.HTTPError, TimeoutError):
            self.last = {**self.last, "error": "Couldn’t reach GitHub"}

    async def _read(self, client: httpx.AsyncClient, file: str, limit: int) -> str:
        async with client.stream("GET", f"{self.base}/{file}") as answer:
            if answer.status_code == 404:
                raise Refused("There is no public version on GitHub yet")
            if answer.status_code != 200:
                raise Refused(f"GitHub answered {answer.status_code}")
            body = b""
            async for part in answer.aiter_bytes():
                body += part
                if len(body) > limit:
                    raise Refused("GitHub’s answer was too long")
        return body.decode("utf-8")

    def _notes(self, text: str) -> str:
        parts = [p.strip() for p in re.split(r"^## ", text, flags=re.M)[1:] if newer(p.split("\n")[0].strip(), self.current)]
        notes = re.sub(r"\*\*|`", "", "\n\n".join(parts))
        notes = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", notes)  # a link: only its text
        return re.sub(r"\n {2,}", " ", notes)[:4000]


class Refused(Exception):
    """What GitHub sent can't be used; the text is for the page."""
