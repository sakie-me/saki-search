# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Point every folder the program uses at a temporary one; import this before its modules."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(tempfile.mkdtemp(prefix="saki-tests-"))
atexit.register(shutil.rmtree, HOME, ignore_errors=True)

FOLDERS = {"HOME": ".", "XDG_CONFIG_HOME": ".config", "XDG_DATA_HOME": ".local/share", "XDG_CACHE_HOME": ".cache",
           "XDG_STATE_HOME": ".local/state", "XDG_RUNTIME_DIR": "run"}
for name, folder in FOLDERS.items():
    (HOME / folder).mkdir(parents=True, exist_ok=True)
    os.environ[name] = str(HOME / folder)
for name in ("DISPLAY", "WAYLAND_DISPLAY", "LANGUAGE", "LC_ALL", "LC_MESSAGES"):
    os.environ.pop(name, None)
os.environ["LANG"] = "en_US.UTF-8"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
# No session bus: a test never reaches the real desktop.
os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={HOME}/run/none"

sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "search"))
