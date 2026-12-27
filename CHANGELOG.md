# Changelog

## 2.4.3

- The icon of the chosen tab no longer flashes white when you change tabs.

## 2.4.2

- No more haptics: the phone doesn't tick when you tap, and the switch for it is gone from App Settings.

## 2.4.1

- The title in the top bar is in the middle of the screen, and stays still while the address shrinks.
- The theme button in the top bar is gone. The theme is under More → Appearance.

## 2.4.0

- The remote and the volume are the first card on a phone. If you arranged the cards yourself, yours stay as they are.
- More room at the top: when you scroll and the title appears, the address shrinks to its coloured dot. Tapping it still works.
- "Z2 On" stays on one line.

## 2.3.1

- The search for a receiver only looks in places the app knows. Before, a device on your network could forge an answer that chose the page to open.
- With a password set, a stolen login cookie no longer helps with guessing the password. You sign in once more after this update.

## 2.3.0

- The browser's tab shows the name of your receiver, as the receiver itself gives it.
- Fixed: a refused request could end in a broken connection instead of the reason.
- The project's home on GitHub is now `TRENX-TB/Denon-AVR-Web-App`.

## 2.2.0

- **A setup page on the first start:** it finds your receiver on the network, or takes its address, and tries it before going on. Then the theme.
- **Finding the receiver also works in Docker's bridge mode:** if nothing announces itself, each address of your home network is tried.
- **Connecting, Online or Offline:** the app says Connecting… while it is still trying, and Offline after 45 seconds, with a notice.
- **Demo Mode** (More → Setup and Demo): a pretend receiver to try the app with. Your real one is kept for when you turn it off.
- **Software Update** (More → About): shows whether there is a newer version and what is new. Your server looks once a day; you can turn that off.
- **An address typed into the app is kept.** Before, it was forgotten at the next restart.
- **An optional password** for the whole app: `APP_PASSWORD`.
- The page only runs its own scripts, each known by its fingerprint.
- The container runs as `99:100` and keeps one small settings file in `/config`. It no longer needs a compiler to build, and six packages are gone.
- **The port is now 24660** instead of 8088, which other apps use. There is a template for Unraid, and the app works on br0.

Fixed

- A receiver that lost its power went on looking connected. It is now noticed within 30 seconds.
- A receiver found by the search that got another address was never found again without a restart.
- The app called itself connected as soon as a port opened, before a receiver had answered.
- A change made while no receiver was connected stayed on the screen. It now goes back.
- "Open Receiver Web Setup" opened a broken address while the app was still searching.
- With the receiver switched off, the log got a new line every few seconds.

**Updating from an earlier version**

- There is no setup page if you already use the app. Your names, order and looks are kept.
- The app stays on the port you have: `WEB_PORT` still works, and without it 8088 is answered too. Stay there if you can: a browser keeps names, order
  and looks for one address, so at another port it starts afresh.
- Map a folder or volume to `/config`, or a new container starts from `AVR_IP` again.

## 2.1.0

- Hardened for release: other websites can't use the app through your browser, one value is always one command, the receiver's address has to be on a home
  network, and requests have limits.
- The container isn't root any more, can't write to its disk, and has a health check.

## 2.0

- The iOS 27 look, with Liquid Glass drawn by the graphics chip. Every glass quality draws at the screen's full speed.
