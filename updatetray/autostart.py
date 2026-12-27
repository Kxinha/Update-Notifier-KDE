# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Starting the tray icon when the user logs in (XDG autostart).

This is only about the icon. Whether the distribution installs updates on its
own is a different thing entirely, lives in systemd, and is on the System tab.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .config import APP_ID, APP_NAME

AUTOSTART_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart"
AUTOSTART_FILE = AUTOSTART_DIR / f"{APP_ID}.desktop"

# Old versions of this program shipped under a different name; a leftover entry
# from one of those would start a second icon at every login.
LEGACY_FILES = [
    AUTOSTART_DIR / "update-fedora-rawhide.desktop",
    AUTOSTART_DIR / "update-notifier.desktop",
]


def _exec_command() -> str:
    launcher = shutil.which(APP_ID)
    if launcher:
        return launcher
    return f"{sys.executable} -m updatetray"


DESKTOP = """\
[Desktop Entry]
Type=Application
Name={name}
Comment=Watch for system updates from the tray
Exec={exec}
Icon={icon}
Terminal=false
Categories=System;PackageManager;
X-GNOME-Autostart-enabled=true
"""


def is_enabled() -> bool:
    return AUTOSTART_FILE.is_file()


def clean_legacy() -> None:
    for path in LEGACY_FILES:
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass


def set_enabled(enabled: bool) -> bool:
    try:
        if enabled:
            AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
            AUTOSTART_FILE.write_text(
                DESKTOP.format(name=APP_NAME, exec=_exec_command(), icon=APP_ID),
                encoding="utf-8")
            clean_legacy()
        elif AUTOSTART_FILE.exists():
            AUTOSTART_FILE.unlink()
        return True
    except OSError:
        return False
