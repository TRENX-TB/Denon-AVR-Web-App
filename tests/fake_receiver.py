"""The pretend receiver of Demo Mode behind a real network port: for the tests, and for working on the app without a receiver.

Run it with `python tests/fake_receiver.py`, then start the app with AVR_IP=127.0.0.1 AVR_TELNET_PORT=2323.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
from demo import DemoReceiver  # noqa: E402


class FakeReceiver(DemoReceiver):
    def __init__(self, delay: float = 0):
        super().__init__()
        self.delay = delay  # seconds before each answer
        self.received: list[str] = []
        self.server: asyncio.Server | None = None
        self.open: set[asyncio.StreamWriter] = set()

    async def start(self, port: int = 0) -> int:
        self.server = await asyncio.start_server(self._talk, "127.0.0.1", port)
        return self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self.server.close()
        for writer in list(self.open):
            writer.close()

    async def _talk(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.open.add(writer)
        try:
            while line := (await reader.readuntil(b"\r")).decode().strip("\r"):
                self.received.append(line)
                await asyncio.sleep(self.delay)
                for answer in self.answers(line):
                    writer.write(f"{answer}\r".encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.open.discard(writer)
            writer.close()


async def main() -> None:
    fake = FakeReceiver()
    print("Stand-in receiver on 127.0.0.1, port", await fake.start(2323))
    await fake.server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
