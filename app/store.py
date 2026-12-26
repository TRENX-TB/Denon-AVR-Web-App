"""What has to survive a restart: one small file, settings.json, in the data folder."""

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger("denon-controller")

# host         the receiver's address, "" if none is known
# auto         search the network at every start (installs from before the setup page, without an address)
# demo         the pretend receiver is on; the address of the real one is kept
# env          the AVR_IP that was last seen, so a new one in the container's settings wins once
# salt         makes this install's login cookie its own; only there if a password was ever set
# setup_done   the setup page has been finished; setup_again: it was started again from the settings
DEFAULTS = {
    "host": "",
    "auto": False,
    "demo": False,
    "env": "",
    "setup_done": False,
    "setup_again": False,
    "update_check": True,
    "salt": "",
}


class Store:
    def __init__(self, folder: str | Path):
        self.path = Path(folder) / "settings.json"
        self.saved = True  # False: the folder can't be written to, so a restart forgets everything
        self.data = dict(DEFAULTS)
        try:
            found = json.loads(self.path.read_text(encoding="utf-8"))
            self.data.update(
                {k: v for k, v in found.items() if type(v) is type(DEFAULTS.get(k))}
            )  # only what is known, and of the right kind
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as err:
            logger.warning("%s can't be read (%s): starting without it", self.path, err)

    def __getitem__(self, key: str):
        return self.data[key]

    def set(self, **changes) -> None:
        self.data.update(changes)
        part = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(part, "w", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
                json.dump(self.data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            part.replace(self.path)  # in one go: a power cut leaves the old file or the new one, never half of one
            self.saved = True
        except OSError as err:
            if self.saved:
                logger.error(
                    "Settings can't be saved in %s (%s). Give the folder to the app's user: chown -R %s:%s <the folder on the host>",
                    self.path.parent, err.strerror, os.getuid(), os.getgid(),
                )  # fmt: skip
            self.saved = False
