"""The check for a new version, with a GitHub that misbehaves."""

import asyncio

import pytest
from updates import Updates, newer

NOTES = """# Changelog

## 9.1.0

- **New** `thing` <img src=x onerror=alert(1)>, see [here](https://evil.example)
  and more

## 2.0.0

- Old
"""


def answer(body: bytes | str, status="200 OK", more=""):
    body = body.encode() if isinstance(body, str) else body
    return f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n{more}\r\n".encode() + body


def look(files: dict[str, bytes], current="2.0.0", again=1):
    asked = []

    async def whole():
        async def serve(reader, writer):
            path = (await reader.readuntil(b"\r\n\r\n")).split()[1].decode()
            asked.append(path)
            writer.write(files.get(path, answer("", "404 Not Found")))
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        updates = Updates("someone/some-app", current, base=f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}")
        found = [await updates.check() for _ in range(again)]
        server.close()
        return found[-1]

    return asyncio.run(whole()), asked


def package(version):
    return {"/web/package.json": answer(f'{{"version": "{version}"}}')}


def test_a_newer_version_and_what_is_new():
    status, asked = look({**package("9.1.0"), "/CHANGELOG.md": answer(NOTES)}, again=3)
    assert (status["latest"], status["newer"], status["error"]) == ("9.1.0", True, None)
    assert status["notes"] == "9.1.0\n\n- New thing <img src=x onerror=alert(1)>, see here and more"  # the page shows it as text
    assert asked == ["/web/package.json", "/CHANGELOG.md"]  # and not again within a minute


def test_nothing_new():
    for version in ("2.0.0", "1.99.99"):
        status, asked = look(package(version))
        assert status["newer"] is False and status["error"] is None and asked == ["/web/package.json"]


@pytest.mark.parametrize(
    ("files", "why"),
    [
        ({}, "no public version"),
        ({"/web/package.json": answer("", "302 Found", "Location: http://127.0.0.1/web/x\r\n")}, "answered 302"),
        ({"/web/package.json": answer("x" * 100_000)}, "too long"),
        ({"/web/package.json": answer("<html>")}, "unexpected"),
        ({"/web/package.json": answer("[1]")}, "unexpected"),
        ({"/web/package.json": answer(b"\xff\xfe")}, "unexpected"),
        ({"/web/package.json": b""}, "reach GitHub"),
        *((package(v), "no version number") for v in ("latest", "9.9.9<b>", "99999.0.0", "9.9", "-9.0.0", "９.9.9", " 9.9.9")),
    ],
)
def test_answers_that_are_not_used(files, why):
    status, _ = look(files)
    assert why in status["error"] and status["latest"] is None and status["newer"] is False


def test_no_answer():
    updates = Updates("someone/some-app", "2.0.0", base="http://127.0.0.1:1")
    assert "reach GitHub" in asyncio.run(updates.check())["error"]


def test_order_of_versions():
    assert newer("2.10.0", "2.9.9") and newer("3.0.0", "2.99.99")
    assert not newer("2.0.0", "2.0.0") and not newer("x", "2.0.0") and not newer(None, "2.0.0")
