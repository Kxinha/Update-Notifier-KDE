# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Persistent configuration for Update Notifier."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

APP_NAME = "Update Notifier"
APP_ID = "update-notifier-tray"
PROJECT_URL = "https://gitlab.com/kxinha/update-check-fedora-rawhide"
PROJECT_URL_GITHUB = "https://github.com/Kxinha/Update-Notifier-KDE"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP_ID
CONFIG_FILE = CONFIG_DIR / "config.json"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / APP_ID

ACCENT = "#4a9eff"

# The states the icon can be in.  Everything configurable per state - colour
# and animation - uses exactly these keys, and the tray picks one of them with
# the precedence in STATE_ORDER below.
STATES = [
    ("unknown", "Not checked yet"),
    ("checking", "Checking"),
    ("uptodate", "Up to date"),
    ("updates", "Updates available"),
    ("security", "Security updates"),
    ("critical", "Kernel or driver update"),
    ("installing", "Installing"),
    ("reboot", "Reboot required"),
    ("appupdate", "A new version of this app"),
    ("error", "Check failed"),
    ("offline", "Repositories unreachable"),
]

STATE_KEYS = [k for k, _ in STATES]

# Most urgent first. The tray walks this list and takes the first one that is
# true, so "installing" always wins over "3 updates" and a failed check is
# never hidden behind a stale count.
STATE_ORDER = [
    "installing", "checking", "error", "offline", "reboot",
    "critical", "security", "updates", "appupdate", "uptodate", "unknown",
]

# Colour presets, offered in the settings dialog. Every one covers every state,
# so switching preset never leaves a state on somebody else's colour.
COLOR_PRESETS: dict[str, dict[str, str]] = {
    "Classic (default)": {
        "unknown": "#8b949e", "checking": "#8b949e", "uptodate": "#3fb950",
        "updates": "#f85149", "security": "#f0883e", "critical": "#d29922",
        "installing": "#58a6ff", "reboot": "#a371f7", "appupdate": ACCENT,
        "error": "#f85149", "offline": "#6e7681",
    },
    "Traffic light": {
        "unknown": "#8b949e", "checking": "#e3b341", "uptodate": "#2ecc71",
        "updates": "#e74c3c", "security": "#e67e22", "critical": "#f1c40f",
        "installing": "#3498db", "reboot": "#9b59b6", "appupdate": "#1abc9c",
        "error": "#c0392b", "offline": "#7f8c8d",
    },
    "Calm blue": {
        "unknown": "#5a6472", "checking": "#7aa2c2", "uptodate": "#77b6a5",
        "updates": "#4a9eff", "security": "#6fb1ff", "critical": "#9ec8ff",
        "installing": "#8fd0ff", "reboot": "#b3a5e0", "appupdate": "#63c7d6",
        "error": "#d98a8a", "offline": "#4d5566",
    },
    "Amber mono": {
        "unknown": "#6b5d52", "checking": "#c98f2f", "uptodate": "#9b8f6a",
        "updates": "#ffb354", "security": "#e07b39", "critical": "#e0a94a",
        "installing": "#d9a03d", "reboot": "#b08968", "appupdate": "#ffd08a",
        "error": "#c94f4f", "offline": "#4a423b",
    },
    "Neon": {
        "unknown": "#3a3a4a", "checking": "#00e5ff", "uptodate": "#39ff14",
        "updates": "#ff1744", "security": "#ff9500", "critical": "#ffcc00",
        "installing": "#00e5ff", "reboot": "#c400ff", "appupdate": "#14ffec",
        "error": "#ff1744", "offline": "#4a4a5a",
    },
    "Monochrome light": {
        "unknown": "#9aa0a6", "checking": "#c9d1d9", "uptodate": "#e6edf3",
        "updates": "#ffffff", "security": "#ffffff", "critical": "#ffffff",
        "installing": "#c9d1d9", "reboot": "#e6edf3", "appupdate": "#c9d1d9",
        "error": "#ffffff", "offline": "#6e7681",
    },
    "Monochrome dark": {
        "unknown": "#6b7280", "checking": "#4b5563", "uptodate": "#374151",
        "updates": "#111827", "security": "#111827", "critical": "#1f2937",
        "installing": "#4b5563", "reboot": "#374151", "appupdate": "#4b5563",
        "error": "#111827", "offline": "#9ca3af",
    },
    "High contrast": {
        "unknown": "#808080", "checking": "#00ffff", "uptodate": "#00ff00",
        "updates": "#ff0000", "security": "#ff8800", "critical": "#ffff00",
        "installing": "#00ffff", "reboot": "#ff00ff", "appupdate": "#00ff88",
        "error": "#ff0000", "offline": "#808080",
    },
}

DEFAULT_COLORS = dict(COLOR_PRESETS["Classic (default)"])

# An animation of "none" is how a state is kept still - there is no second,
# global switch for it. There used to be, and it silently overrode whatever
# was chosen here, so picking an animation for "Up to date" did nothing and
# said nothing about why.
DEFAULT_ANIMATIONS = {
    "unknown": "none",
    "checking": "spin",
    "uptodate": "none",
    "updates": "drop",
    "security": "pulse",
    "critical": "alarm",
    "installing": "progress",
    "reboot": "breathe",
    "appupdate": "sparkle",
    "error": "blink",
    "offline": "breathe",
}

# Package names that mean a reboot is coming. Both families are covered:
# Fedora ships the kernel as "kernel*" and the driver as "akmod-nvidia" or
# "kmod-nvidia"; Arch calls the kernel "linux", "linux-lts", "linux-cachyos"
# and the driver "nvidia", "nvidia-dkms", "nvidia-open"; Debian has
# "linux-image-*". systemd and glibc also want a restart of everything.
DEFAULT_CRITICAL_PATTERN = (
    r"^(kernel|kernel-.*|akmod-.*|kmod-.*|linux|linux-.*|.*-nvidia.*|nvidia.*|"
    r"mesa.*|systemd|systemd-.*|glibc|dbus|xorg-x11-server-.*|plasma-workspace)$"
)

DEFAULTS: dict = {
    # ---------------- appearance ----------------
    "icon_style": "arrow_tray",
    "colors": DEFAULT_COLORS,
    "animations": DEFAULT_ANIMATIONS,
    "animation_speed": 1.0,          # 0.25 .. 3.0
    "animation_fps": 20,             # 5 .. 60
    "icon_thickness": 1.0,           # 0.4 .. 2.5, stroke weight multiplier
    "icon_padding": 0.04,            # 0.0 .. 0.30, margin inside the icon
    "icon_scale": 1.12,              # 0.6 .. 1.6, how much of the cell to fill
    "monochrome": False,             # ignore per-state colour, paint one colour
    "monochrome_color": "#c9d1d9",
    "state_dot": True,               # corner dot when the style is fixed-colour

    # ---------------- count badge ----------------
    "show_badge": True,
    "badge_source": "pending",       # pending | security | critical
    "badge_style": "circle",         # circle | pill | plain | dot
    "badge_position": "br",          # tl | tr | bl | br
    "badge_when_zero": False,
    "badge_color": "#0d1117",
    "badge_text_color": "#ffffff",

    # ---------------- checking ----------------
    "check_interval_min": 30,        # minutes between automatic checks
    "check_on_start": True,
    "check_delay_s": 20,             # wait this long after login before the first
    "refresh_metadata": True,        # ask the package manager to refresh first
    "critical_pattern": DEFAULT_CRITICAL_PATTERN,
    "ignore_pattern": "",            # packages to leave out of the count
    "package_limit": 20,             # how many to list in the tray menu

    # ---------------- behaviour ----------------
    "click_action": "menu",          # menu | settings | check | install | nothing
    "confirm_install": True,
    "tooltip_details": True,
    "hide_when_uptodate": False,
    "terminal": "",                  # "" = pick whatever is installed
    "upgrade_assume_yes": True,      # pass -y / --noconfirm to the upgrade
    "upgrade_extra_args": "",        # appended to the upgrade command

    # ---------------- notifications ----------------
    "notifications_enabled": True,
    "notify_on_updates": True,
    "notify_on_security": True,
    "notify_on_critical": True,
    "notify_on_reboot": True,
    "notify_on_uptodate": False,
    "notify_on_error": False,
    "notify_on_app_update": True,
    "notify_threshold": 1,           # stay quiet below this many packages
    "renotify_hours": 0,             # 0 = only when the count first goes up

    # ---------------- this app's own updates ----------------
    "selfupdate_source": "gitlab",   # gitlab | github
    "selfupdate_check": "startup",   # never | startup | daily | weekly
    "selfupdate_format": "auto",     # auto | rpm | deb | pkg | appimage
    "selfupdate_prerelease": False,
    "selfupdate_last_check": 0,      # unix time of the last successful check
}


def _merge(base: dict, incoming: dict) -> dict:
    """Shallow merge, but recurse one level into the nested dicts."""
    out = copy.deepcopy(base)
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **value}
        else:
            out[key] = value
    return out


class Config:
    def __init__(self) -> None:
        self._data = copy.deepcopy(DEFAULTS)
        self.load()

    # -- dict-ish access -------------------------------------------------
    def __getitem__(self, key: str):
        return self._data.get(key, DEFAULTS.get(key))

    def __setitem__(self, key: str, value) -> None:
        self._data[key] = value

    def get(self, key: str, default=None):
        return self._data.get(key, DEFAULTS.get(key, default))

    def update(self, values: dict) -> None:
        self._data = _merge(self._data, values)

    def as_dict(self) -> dict:
        return copy.deepcopy(self._data)

    def reset(self) -> None:
        self._data = copy.deepcopy(DEFAULTS)

    # -- per-state helpers -----------------------------------------------
    def color_for(self, state: str) -> str:
        if self._data.get("monochrome"):
            return self._data.get("monochrome_color", "#c9d1d9")
        colors = self._data.get("colors") or {}
        return colors.get(state) or DEFAULT_COLORS.get(state, ACCENT)

    def animation_for(self, state: str) -> str:
        anims = self._data.get("animations") or {}
        return anims.get(state) or DEFAULT_ANIMATIONS.get(state, "none")

    # -- persistence -------------------------------------------------------
    def load(self) -> None:
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            self._data = _merge(DEFAULTS, raw)

    def save(self) -> None:
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            tmp = CONFIG_FILE.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
            tmp.replace(CONFIG_FILE)
        except OSError:
            pass
