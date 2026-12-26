# Denon AVR web remote

A self-hosted web remote for **Denon receivers**. One small Docker container, one web page that feels like an app on a phone, tablet or computer. Nothing goes
to the cloud.

**Tested with the Denon AVR-S660H.** It will likely work with other Denon and Marantz network receivers too, as many use the same control commands. Settings
your model doesn't have may show as not available. Tried it with another one? [Tell us how it went](https://github.com/TRENX-TB/Denon-AVR-Web-App/issues).

[![CI](https://github.com/TRENX-TB/Denon-AVR-Web-App/actions/workflows/ci.yml/badge.svg)](https://github.com/TRENX-TB/Denon-AVR-Web-App/actions/workflows/ci.yml)

![The remote in the dark, light and colourful themes](docs/screenshots.jpg)

> An independent hobby project. It isn't made, approved or supported by Denon, Sound United, Apple, Dolby, DTS or Audyssey. Their names belong to them, and
> are only used to say what the app works with. The Liquid Glass look is recreated here in CSS and JavaScript.

## What it does

- **Remote:** power, volume, mute, inputs, sound modes and Zone 2, live on every open page: turn the knob on the receiver and the page follows
- **Settings:** menu remote, speaker levels, tone, Audyssey, subwoofer, video, eco and sleep, and a Telnet console
- **Yours:** rename, hide and sort inputs; choose your shortcuts and the order of the cards
- **A setup page** on the first start finds the receiver on your network
- **Connecting, online or offline:** the page says which, also when the receiver loses its power
- **A demo** with a pretend receiver, to try it without one
- **Made for iPhone, iPad and desktop,** in the style of iOS 27, with a light, dark and colourful theme and ten accent colours
- **Tells you about new versions** (and can be told not to). It never updates itself

## Quick start

You need [Docker](https://docs.docker.com/get-docker/) with Compose 2.24 or newer, and a receiver on the same network. On the receiver, set **Setup → Network →
Network Control** to *Always On*, so it can be switched on from standby.

### Docker Compose

```bash
git clone https://github.com/TRENX-TB/Denon-AVR-Web-App.git
cd Denon-AVR-Web-App
docker compose up -d --build
```

Open `http://YOUR-SERVER:24660`. The first time, a setup page looks for your receiver, or starts the demo.

### Docker without Compose

```bash
docker build -t denon-avr-web .

# Linux: on the host's own network, where the search works best
docker run -d --name denon-avr-web --restart unless-stopped --network host \
  -v denon-avr-web-data:/config \
  --read-only --cap-drop ALL --security-opt no-new-privileges:true denon-avr-web

# Docker Desktop (Mac, Windows), or bridge mode: open it by your computer's IP address, so the search knows which network to try
docker run -d --name denon-avr-web --restart unless-stopped -p 24660:24660 \
  -v denon-avr-web-data:/config \
  --read-only --cap-drop ALL --security-opt no-new-privileges:true denon-avr-web
```

### Unraid

```bash
cd /mnt/user/appdata
git clone https://github.com/TRENX-TB/Denon-AVR-Web-App.git denon-avr-web-src
cd denon-avr-web-src
docker build -t denon-avr-web:latest .
mkdir -p /mnt/user/appdata/denon-avr-web && chown 99:100 /mnt/user/appdata/denon-avr-web
cp unraid/denon-avr-web.xml /boot/config/plugins/dockerMan/templates-user/my-denon-avr-web.xml
```

Then **Docker → Add Container → Template → denon-avr-web**, check the port and the appdata folder, and **Apply**.

**On br0 (a custom network)** the container has an IP address of its own, and Unraid ignores the port mapping. Give it a **Fixed IP address** that nothing
else uses, and open `http://THAT-IP:24660`, not your server's address. The container's log shows it. Unraid itself usually can't reach br0 containers.

### On a phone

Open the app in the browser and choose **Share → Add to Home Screen** (iPhone, iPad) or **Install app** (Android).

## Security

The app is made for a home network. Out of the box **anyone on that network can use it**, as with a remote on the table.

- **Ask for a password:** set `APP_PASSWORD`. The browser then asks for it, with the name in `APP_USERNAME` (`admin`).
- **From outside your home**, use a VPN, or a reverse proxy with HTTPS and a login that passes on WebSockets. Don't forward the port to the internet.
- **Opened by a domain name of your own?** Put it in `ALLOWED_HOSTS`. An unknown name is refused, because a website could otherwise point its own name at
  your server.

[SECURITY.md](SECURITY.md) has the details, and how to report a problem.

## Settings

All optional. With Compose they go in `.env` (copy [`.env.example`](.env.example)); with `docker run`, use `-e NAME=value`.

| Variable | Default | What it does |
|---|---|---|
| `PORT` | `24660` | The port of the app |
| `CONFIG_PATH` | a volume | A folder for the data instead of a volume. Compose only |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `APP_PASSWORD`, `APP_USERNAME` | none, `admin` | Ask for a login |
| `ALLOWED_HOSTS` | none | Names of your own that open the app, e.g. `denon.example.com` or `*.example.com`, separated by commas. IP addresses and home names (`tower`, `tower.local`, `.lan`, `.home`, `.home.arpa`, `.internal`, `.ts.net`) always work |
| `FRAME_ANCESTORS` | none | Sites that may show the app in a frame, e.g. a dashboard |
| `AVR_IP` | none | The receiver's address, to skip the setup page. An address chosen in the app wins, until this one is changed |
| `AVR_TELNET_PORT` | `23` | The receiver's Telnet port |

`WEB_PORT` is the name `PORT` had until version 2.1, and still works.

## Your data

One small file, `settings.json` in `/config`: the receiver's address and whether the demo and the update check are on. Names, order and looks are kept by
each browser.

The app runs as the user `99:100`, not as root. A volume needs nothing. **A folder of your own must belong to that user:** `chown -R 99:100 /path/to/folder`

## If something doesn't work

- **The search finds nothing:** switch the receiver on, and open the app by your server's IP address. Or type the receiver's address in: it's under
  **Setup → Network → Information** on the receiver. Give it a fixed address in your router.
- **It stays on Connecting or Offline:** the receiver usually accepts one Telnet connection. Close other apps that control it, or an old copy of this container.
- **"This name isn't allowed":** you opened the app by a name that isn't in `ALLOWED_HOSTS`.

## Updating

**More → Software Update** shows whether there is a newer version, and what is new in it.

```bash
git pull
docker compose build --pull
docker compose up -d
```

On Unraid: `git pull`, `docker build --pull -t denon-avr-web:latest .`, then the container's **Edit → Apply** (a restart alone keeps the old version).

**Its dependencies:** Dependabot opens pull requests every week for the Python and Node packages, the base images and the GitHub Actions, and CI builds, tests
and scans each one. By hand, with Python 3.13:

```bash
pip install pip-tools
pip-compile --upgrade --generate-hashes --strip-extras --output-file=requirements.txt requirements.in
pip-compile --upgrade --allow-unsafe --generate-hashes --strip-extras --output-file=requirements-dev.txt requirements-dev.in
(cd web && npm install --save-dev --save-exact esbuild@latest)
docker compose build --pull --no-cache && docker compose up -d
```

## API

What the page uses, for scripts too. With a password set, send it as HTTP Basic (`curl -u admin:PASSWORD`).

| Method | Path | |
|---|---|---|
| GET | `/healthz` | `{"status": "ok"}` while the app is up |
| GET | `/api/state` | everything the receiver said last; `link` is `online`, `connecting` or `offline` |
| POST | `/api/command` | `{"command": "INPUT", "value": "GAME"}`, or a Telnet line: `{"command": "RAW", "value": "MV45"}` |
| POST | `/api/config/ip` | another receiver: `{"ip": "192.168.1.50"}` |
| GET | `/api/app` | the version, and whether the app is set up |
| WebSocket | `/ws` | the state at every change; takes the same commands |

## How it is put together

```
app/          the server: Python and FastAPI
web/          the page: one readable file, and the script that makes it small
tests/        pytest, with a stand-in receiver
unraid/       template for Unraid
Dockerfile, compose.yaml, .env.example
```

[CONTRIBUTING.md](CONTRIBUTING.md) says how to run it without a receiver, and [CHANGELOG.md](CHANGELOG.md) what changed.

**Libraries the server uses:** [FastAPI](https://github.com/fastapi/fastapi), [Uvicorn](https://github.com/encode/uvicorn),
[websockets](https://github.com/python-websockets/websockets), [HTTPX](https://github.com/encode/httpx) and [defusedxml](https://github.com/tiran/defusedxml).
The page has none; [esbuild](https://github.com/evanw/esbuild) makes it small.

## Licence

[MIT](LICENSE). The glass effect builds on three open-source projects, credited in [THIRD_PARTY.md](THIRD_PARTY.md): keep that file with the app.
