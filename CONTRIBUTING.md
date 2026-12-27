# Contributing

Bug reports and fixes are welcome. For something bigger, open an issue first.

## Reporting a bug

Say which version you run (More → Software Update), what you did and what happened. Security problems go to [SECURITY.md](SECURITY.md) instead.

## Running it without a receiver

You need Python 3.13 and Node 20 or newer.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
python app/main.py                                       # http://localhost:24660, with its settings in ./config
```

Choose Demo Mode, or use the same pretend receiver over a real connection:

```bash
python tests/fake_receiver.py &
AVR_IP=127.0.0.1 AVR_TELNET_PORT=2323 python app/main.py
```

The server sends `web/index.html` as it is, so a reload shows your change.

Before a pull request:

```bash
ruff check . && ruff format . && pytest
(cd web && npm ci && npm run build)
```

- Keep each one to a single change, and say why it is needed. A fix comes with a test that fails without it.
- No new library unless there is no reasonable way without one. The page has none, and asks no other server for anything.
- Settings, saved data and the API keep working for people who update.
- Nothing personal in code, tests or pictures: use `192.168.1.50`.

## What is where

| | |
|---|---|
| `app/main.py` | The web part: the page, the setup, the settings, and the page's web socket |
| `app/receiver.py` | The receiver's Telnet connection, its state, and the commands |
| `app/find.py` | Searching for the receiver, and trying an address |
| `app/demo.py` | The pretend receiver |
| `app/guard.py` | Checks on every request, the password, and the security headers |
| `app/updates.py`, `store.py`, `listen.py` | The update check, the settings file, the ports |
| `web/index.html` | The whole page. `npm run build` makes the small `web/dist/index.html` that goes into the image |
| `tests/` | The tests, and the stand-in receiver |

For a new version, raise it in `web/package.json` and in the page's `<meta name="version">` (the build stops if they differ), and add a `## 1.2.3` entry to
`CHANGELOG.md`: running copies read both to tell people about it. Then publish a release with the tag `v1.2.3`: that builds, checks and publishes the image.

## Changing the page

The look, the glass and the movement come from a UI kit. The parts marked **KIT** in `web/index.html` are the kit's own; leave them alone, so a newer kit can be pasted over them. The parts marked **APP**, the second `<style>` and the markup are this app's. The setup wizard near the end of the script (`createWizard`) knows
nothing about receivers: what it asks is in `startSetup`, right after it.

- **An accent colour**: a row in the kit's `data-accent` list, one in its `ACCENTS`, and one in the Colourful table at the end of the app's styles (`--soft`: the accent in that theme; `--deep`, `--page`: the page in the Dark and the Light style; `--lit`, `--ink`: accent-coloured text in those two).
- **A receiver setting**: one row in `RAW_SETTINGS` (a menu) or `RAW_TOGGLES` (a switch), plus a row on the page: copy one that has `data-raw="…"` or `toggleRaw('…')` and change the key.
- **A screen**: a `<section class="screen sub" id="screen-name">`, and a line in `ON_OPEN` if it loads anything.
- **A shortcut tile**: one row in `SHORTCUTS`.
- **A button with its own script** (`onclick="…"`): only with fixed text. Anything built from data needs a listener, or the browser refuses to run it.

## Design decisions to keep

- The glass is the kit's, as it is: never tinted with the accent.
- No 30 frames a second: every Glass Quality level draws on every frame. The kit limits Low to 30, and lowers Glass Quality when a phone is in Low Power Mode; the app changes both from its own part (`GLASS QUALITY` in the script).
- The held tab bar lens looks like the system's, icons light up in the accent as it passes over them, and it keeps its momentum when let go.
- Colourful colours only the page, with the chosen accent. Cards stay neutral. Its colours are soft, not vivid. The chosen tab must stay clearly visible on it, and its colour fades in.
- Cards slide in once, when the app is first opened. After that, changes are a plain fade: an input or a sound mode changing doesn't bounce.
- Sound modes open in a pop-up per category, which can be swiped down.
- Saved settings keep their names and form between versions, so nobody loses theirs.
