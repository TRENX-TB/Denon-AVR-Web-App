"""Before the app is imported: settings of its own, and the stand-in as its receiver."""

import os
import tempfile

os.environ.update(CONFIG_DIR=tempfile.mkdtemp(), AVR_IP="127.0.0.1")
for name in ("APP_PASSWORD", "ALLOWED_HOSTS", "FRAME_ANCESTORS", "PORT", "WEB_PORT", "AVR_TELNET_PORT"):
    os.environ.pop(name, None)
