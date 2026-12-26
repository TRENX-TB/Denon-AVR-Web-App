<p align="center"><img src="docs/icon.png" width="104" alt=""></p>

<h1 align="center">Denon AVR Web Remote</h1>

<p align="center">
  <b>A remote for Denon receivers: volume, inputs, sound modes and Zone 2.</b><br>
  Self-hosted in one small Docker container. Made for iPhone and iPad.
</p>

<p align="center">
  <a href="https://github.com/TRENX-TB/Denon-AVR-Web-App/actions/workflows/ci.yml"><img src="https://github.com/TRENX-TB/Denon-AVR-Web-App/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/TRENX-TB/Denon-AVR-Web-App/actions/workflows/codeql.yml"><img src="https://github.com/TRENX-TB/Denon-AVR-Web-App/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-blue.svg" alt="Licence: MIT"></a>
</p>

<p align="center">
  <a href="#screenshots">Screenshots</a> · <a href="#quick-start">Quick start</a> · <a href="#settings">Settings</a> ·
  <a href="#security">Security</a> · <a href="#updating">Updating</a> · <a href="#if-something-doesnt-work">Help</a>
</p>

<p align="center"><img src="docs/hero.webp" width="100%" alt="The remote on an iPad with its menu buttons and volume, and on an iPhone with the input, the sound mode and what the receiver gets and plays"></p>

Control your Denon receiver from one page. The app talks to it directly on your home network: nothing goes to the cloud. It opens like an
app from your Home Screen.

**Works with:** the Denon AVR-S660H, which it has been tested with. It will likely work with other Denon and Marantz network receivers too, as
many use the same control commands · Docker, Docker Compose and Unraid

> An independent hobby project. It isn't made, approved or supported by Denon, Sound United, Dolby, DTS or Audyssey. Their names belong to them,
> and are only used to say what the app works with. It isn't connected with Apple either: the Liquid Glass look is recreated here in CSS and
> JavaScript.

## What it does

- **Remote:** power, volume, mute, inputs, sound modes and Zone 2, live on every open page: turn the knob on the receiver and the page
  follows.
- **What is playing:** the format, rate and resolution that come in and go out, and which speakers are on.
- **Settings:** menu remote, speaker levels, tone, Audyssey, subwoofer, video, eco and sleep, and a Telnet console.
- **Yours:** rename, hide and sort inputs; choose your shortcuts and the order of the cards.
- **Connecting, online or offline:** the page says which, also when the receiver loses its power.
- **A setup page** on the first start finds the receiver on your network.
- **Made for iPhone and iPad:** a floating tab bar at the bottom on a phone; tabs along the top and cards side by side on an iPad or
  computer. Add it to your Home Screen and it opens like an app.
- **Liquid Glass:** see-through bars, buttons and menus in the style of iOS 27, in Light, Dark and Colourful, with ten accent colours. Under
  **Appearance** you choose how clear the glass is, simpler glass for older devices, coloured or monochrome icons, and the size.
- **Start the setup again** whenever you like; your receiver's address and your settings are kept.
- **Tells you about new versions** (and can be told not to). It never updates itself.
- **Demo Mode** with a pretend receiver, so you can try it without one.

## Screenshots

<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/iphone-small.webp">
    <img src="docs/iphone.webp" width="100%" alt="Four iPhones: Audyssey and the equaliser, the inputs, the sound modes, and the other settings">
  </picture><br>
  <sub>On an iPhone: Audio, Inputs, Sound and More</sub>
</p>

<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/ipad-small.webp">
    <img src="docs/ipad.webp" width="100%" alt="Two iPads: the audio settings in the dark theme and the inputs in the light theme">
  </picture><br>
  <sub>On an iPad: Audio and Inputs</sub>
</p>

<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/details-small.webp">
    <img src="docs/details.webp" width="100%" alt="Four iPhones: the menu buttons and the volume; the sound modes for music; Zone 2; the level of every speaker">
  </picture><br>
  <sub>Up close: the remote itself, the sound modes, Zone 2, and the speaker levels</sub>
</p>

<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/themes-small.webp">
    <img src="docs/themes.webp" width="100%" alt="The remote in four looks: Light, Dark, and Colourful in its dark and its light style">
  </picture><br>
  <sub>Light, Dark and Colourful, each with any of the ten accent colours</sub>
</p>

<p align="center"><sub>All pictures show made-up data.</sub></p>

## What you need

- [Docker](https://docs.docker.com/get-docker/) with Compose 2.24 or newer
- A Denon receiver on the same network. Set **Setup → Network → Network Control** on it to *Always On*, so it can be switched on from standby

No receiver at hand? Demo Mode needs nothing.

## Quick start

### Docker Compose

```bash
git clone https://github.com/TRENX-TB/Denon-AVR-Web-App.git
cd Denon-AVR-Web-App
cp .env.example .env          # optional: a password goes in here
docker compose up -d --build
```

Open `http://YOUR-SERVER:24660`.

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

Then **Docker → Add Container → Template → denon-avr-web**, check the port and the appdata folder, and **Apply**. The last command
is for the first time only: it would replace the settings Unraid saved for the container.

**On br0 (a custom network)** the container has an IP address of its own, and Unraid ignores the port mapping. Give it a **Fixed IP
address** that nothing else uses, outside your router's DHCP range, and open `http://THAT-IP:24660`, not your server's address. The
container's log shows the address. Unraid itself usually can't reach br0 containers.

### The first start

A setup page looks for your receiver, or starts the demo. Then you choose the theme. Everything can be changed later under **More**, including
**Demo Mode** (More → Setup and Demo).

<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/setup-small.webp">
    <img src="docs/setup.webp" width="100%" alt="Four steps of the setup on an iPhone: Welcome, Your Receiver, Theme, and Ready">
  </picture><br>
  <sub>The setup page: Welcome, your receiver, the theme, and a last look</sub>
</p>

### On your iPhone and iPad

Open the app in Safari and choose **Share → Add to Home Screen**. On Android it's **Install app** in the browser's menu.

## Connecting your receiver

The setup page finds the receiver by itself. If it doesn't, type its address in: it's under **Setup → Network → Information** on the receiver.

- **Give it a fixed address** in your router, so the app always finds it.
- **It usually accepts one Telnet connection.** Close other apps that control it.
- **A new address, or another receiver?** **More → Network → Change AVR Address**.
- **Another model?** Settings yours doesn't have may show as not available. Tried it with another one?
  [Tell us how it went](https://github.com/TRENX-TB/Denon-AVR-Web-App/issues).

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

## Security

The app is made for a home network. Out of the box **anyone on that network can use it**, as with a remote on the table.

- **Ask for a password:** set `APP_PASSWORD`. The browser then asks for it, with the name in `APP_USERNAME` (`admin`).
- **From outside your home**, use a VPN, or a reverse proxy with HTTPS and a login that passes on WebSockets. Don't forward the port to the internet.
- **Opened by a domain name of your own?** Put it in `ALLOWED_HOSTS`. An unknown name is refused, because a website could otherwise point its own name at
  your server.

[SECURITY.md](SECURITY.md) has the details, and how to report a problem.

## Your data

One small file, `settings.json` in `/config`: the receiver's address and whether the demo and the update check are on. Names, order and looks are kept by
each browser.

The app runs as the user `99:100`, not as root. A volume needs nothing. **A folder of your own must belong to that user:** `chown -R 99:100 /path/to/folder`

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

## If something doesn't work

- **The page doesn't open.** The container's log says which address to open. On br0 that is the container's own address, not your server's.
- **"This name isn't allowed."** You opened the app by a name that isn't in `ALLOWED_HOSTS`. Add it there.
- **"Settings can't be saved."** The log says which command puts it right, see [Your data](#your-data).
- **The search finds nothing.** Switch the receiver on, and open the app by your server's IP address. Or type the receiver's address in, see
  [Connecting your receiver](#connecting-your-receiver).
- **It stays on Connecting or Offline.** The receiver usually accepts one Telnet connection. Close other apps that control it, or an old copy of
  this container.
- **Something else?** Set `LOG_LEVEL=DEBUG`, try again, and [open an issue](https://github.com/TRENX-TB/Denon-AVR-Web-App/issues) with your
  version, your receiver's model and what the log says.

## API

Everything the page does goes through a small JSON API, which scripts can use too. With a password set, send it as HTTP Basic
(`curl -u admin:PASSWORD`).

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
app/                    the server: Python and FastAPI
web/                    the page: one readable file, and the script that makes it small
tests/                  pytest, with a stand-in receiver
unraid/                 template for Unraid
Dockerfile, compose.yaml, .env.example
```

`python app/main.py` starts it on `http://localhost:24660`; [CONTRIBUTING.md](CONTRIBUTING.md) says what to install first, and how to run it
without a receiver.

## Sources and dependencies

**Libraries the app uses** (exact versions are in `requirements.txt`)

| | For | Licence |
|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) | the web pages and API | MIT |
| [Uvicorn](https://github.com/encode/uvicorn) | the web server | BSD-3-Clause |
| [websockets](https://github.com/python-websockets/websockets) | live updates on the page | BSD-3-Clause |
| [HTTPX](https://github.com/encode/httpx) | reading the receiver's description, and the update check | BSD-3-Clause |
| [defusedxml](https://github.com/tiran/defusedxml) | reading that description safely | PSF |
| [esbuild](https://github.com/evanw/esbuild) | only to make the page small | MIT |

**In the image:** [Python](https://github.com/docker-library/python) on [Debian](https://www.debian.org). The page itself uses no libraries.

**Projects it builds on**

- [liquid_prism](https://github.com/rehmatsg/liquid_prism), [liquid_glass_widgets](https://github.com/sdegenaar/liquid_glass_widgets)
  and [liquidum](https://github.com/mohamedalsamrai/liquidum): the glass effect

## Contributing

Bug reports, fixes and news about other receivers are welcome: [CONTRIBUTING.md](CONTRIBUTING.md) says how. [CHANGELOG.md](CHANGELOG.md) has
all the changes.

## Licence

[MIT](LICENSE). The glass effect builds on three open-source projects, credited in [THIRD_PARTY.md](THIRD_PARTY.md): keep that file
with the app.
