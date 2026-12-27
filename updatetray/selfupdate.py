# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Asking GitLab or GitHub whether there is a newer release of this tray.

This is separate from everything else in the program on purpose: the rest
watches your distribution's packages, and this one watches this application.
Both live behind the same "Check for updates" idea, so the menu offers each
explicitly rather than one button that means two things.

The request goes out through curl - one unauthenticated GET against a public
releases endpoint. Nothing about the machine, its packages or its repositories
goes with it. It is off by default beyond a single check at startup, and can
be turned off entirely.

The release is expected to carry one asset per packaging format, and the
right one for this machine is picked from /etc/os-release:

    .rpm            Fedora, RHEL and friends
    .deb            Debian, Ubuntu and friends
    .pkg.tar.zst    Arch, CachyOS, Manjaro, EndeavourOS
    .AppImage       anything else
"""

from __future__ import annotations

import json
import os
import re
import shlex
import tempfile
from dataclasses import dataclass
from urllib.parse import quote

from PySide6.QtCore import QObject, Signal

from . import __version__, system
from .config import PROJECT_URL, PROJECT_URL_GITHUB

GITLAB_PROJECT = "kxinha/update-check-fedora-rawhide"
GITHUB_PROJECT = "Kxinha/Update-Notifier-KDE"

GITLAB_API = (f"https://gitlab.com/api/v4/projects/"
              f"{quote(GITLAB_PROJECT, safe='')}/releases?per_page=1")
GITHUB_API = f"https://api.github.com/repos/{GITHUB_PROJECT}/releases"

SOURCES = [
    ("gitlab", "GitLab", PROJECT_URL),
    ("github", "GitHub", PROJECT_URL_GITHUB),
]

# The one-liner that installs the right package for whatever distribution it
# is run on. It is the same script the repository ships as install-online.sh.
INSTALL_COMMANDS = {
    "gitlab": ("curl -fsSL https://gitlab.com/kxinha/"
               "update-check-fedora-rawhide/-/raw/main/install-online.sh | sh"),
    "github": ("curl -fsSL https://raw.githubusercontent.com/Kxinha/"
               "Update-Notifier-KDE/main/install-online.sh | sh"),
}

FORMATS = [
    ("auto", "Whatever suits this machine"),
    ("rpm", ".rpm  (Fedora, RHEL)"),
    ("deb", ".deb  (Debian, Ubuntu)"),
    ("pkg", ".pkg.tar.zst  (Arch, CachyOS)"),
    ("appimage", ".AppImage  (anything else)"),
]

FORMAT_SUFFIX = {
    "rpm": ".rpm",
    "deb": ".deb",
    "pkg": ".pkg.tar.zst",
    "appimage": ".AppImage",
}

FAMILY_FORMAT = {"rpm": "rpm", "deb": "deb", "arch": "pkg", "suse": "rpm"}


def native_format() -> str:
    """The packaging format this machine installs natively."""
    return FAMILY_FORMAT.get(system.distro_family(), "appimage")


def resolve_format(choice: str) -> str:
    return native_format() if choice in ("", "auto") else choice


def parse_version(text: str) -> tuple[int, ...]:
    """"v1.2.3" or "1.2.3-1" -> (1, 2, 3). Anything unparsable sorts lowest."""
    numbers = re.findall(r"\d+", (text or "").split("-")[0])
    return tuple(int(n) for n in numbers[:4]) or (0,)


def is_newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


@dataclass
class Asset:
    name: str
    url: str

    @property
    def format(self) -> str:
        low = self.name.lower()
        if low.endswith(".rpm"):
            return "rpm"
        if low.endswith(".deb"):
            return "deb"
        if low.endswith(".pkg.tar.zst"):
            return "pkg"
        if low.endswith(".appimage"):
            return "appimage"
        return ""


@dataclass
class Release:
    version: str = ""
    name: str = ""
    notes: str = ""
    page: str = ""
    assets: list = None

    def __post_init__(self) -> None:
        if self.assets is None:
            self.assets = []

    def asset_for(self, fmt: str) -> Asset | None:
        for asset in self.assets:
            if asset.format == fmt:
                return asset
        return None


def install_command_for(fmt: str, path: str) -> tuple[str, bool]:
    """(shell command, needs_root) that installs a downloaded package."""
    quoted = shlex.quote(path)
    if fmt == "rpm":
        if system.which("dnf"):
            return f"dnf install -y {quoted}", True
        if system.which("zypper"):
            return f"zypper --non-interactive install --allow-unsigned-rpm {quoted}", True
        return f"rpm -Uvh {quoted}", True
    if fmt == "deb":
        return (f"apt-get install -y {quoted} || "
                f"{{ dpkg -i {quoted}; apt-get -f install -y; }}"), True
    if fmt == "pkg":
        return f"pacman -U --noconfirm {quoted}", True
    if fmt == "appimage":
        # No root anywhere in this one: it is a file in the user's own bin.
        target = shlex.quote(os.path.expanduser("~/.local/bin/update-notifier-tray"))
        return (f"mkdir -p ~/.local/bin && install -m 0755 {quoted} {target} && "
                f"echo 'Installed to {target}'"), False
    return "", False


class SelfUpdateChecker(QObject):
    """One on-demand release lookup, and the download that may follow it."""

    checked = Signal(bool, str)             # ok, message to show
    downloaded = Signal(bool, str, str)     # ok, path, message

    def __init__(self, cfg, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.release = Release()
        self.error = ""
        self._busy = False
        self._downloading = False

    # ---------------------------------------------------------------- state
    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def downloading(self) -> bool:
        return self._downloading

    @property
    def available(self) -> bool:
        return bool(self.release.version) and is_newer(self.release.version)

    @property
    def source(self) -> str:
        return str(self.cfg.get("selfupdate_source", "gitlab"))

    @property
    def project_page(self) -> str:
        return PROJECT_URL if self.source == "gitlab" else PROJECT_URL_GITHUB

    def install_command(self) -> str:
        return INSTALL_COMMANDS.get(self.source, INSTALL_COMMANDS["gitlab"])

    # ---------------------------------------------------------------- check
    def check(self) -> bool:
        """Ask now. False when a check is already in flight or curl is absent."""
        if self._busy:
            return False
        if not system.curl_available():
            self.checked.emit(False, "curl is not installed, so this cannot ask.")
            return False
        self._busy = True
        url = GITLAB_API if self.source == "gitlab" else GITHUB_API
        if self.source == "github" and not self.cfg.get("selfupdate_prerelease", False):
            url = f"{GITHUB_API}/latest"
        system.run_async("curl", system.curl_args(url), self._finished, self,
                         timeout_ms=45000)
        return True

    def _finished(self, code: int, out: str, err: str) -> None:
        self._busy = False
        if code != 0:
            self.error = err or f"curl exited with {code}."
            self.checked.emit(False, f"Could not reach {self._source_label()}: "
                                     f"{self.error}")
            return
        try:
            data = json.loads(out)
        except ValueError:
            self.checked.emit(False, f"{self._source_label()} returned something "
                                     "that is not JSON.")
            return

        release = (self._parse_gitlab(data) if self.source == "gitlab"
                   else self._parse_github(data))
        if release is None:
            self.checked.emit(False, f"{self._source_label()} has no published "
                                     "release yet.")
            return

        self.release = release
        self.cfg["selfupdate_last_check"] = int(__import__("time").time())
        if self.available:
            self.checked.emit(True, f"Version {release.version} is out.")
        else:
            self.checked.emit(True, f"{__version__} is the latest release.")

    def _source_label(self) -> str:
        return "GitLab" if self.source == "gitlab" else "GitHub"

    # GitLab returns a list even for one release, and puts uploaded files under
    # assets.links - assets.sources is only the auto-generated tarballs.
    def _parse_gitlab(self, data) -> Release | None:
        entries = data if isinstance(data, list) else [data]
        if not entries or not isinstance(entries[0], dict):
            return None
        item = entries[0]
        tag = str(item.get("tag_name") or "").strip()
        if not tag:
            return None
        assets = []
        for link in (item.get("assets") or {}).get("links") or []:
            name = str(link.get("name") or "")
            url = str(link.get("direct_asset_url") or link.get("url") or "")
            if name and url:
                assets.append(Asset(name=name, url=url))
        page = str((item.get("_links") or {}).get("self") or
                   f"{PROJECT_URL}/-/releases/{tag}")
        return Release(version=tag.lstrip("vV"),
                       name=str(item.get("name") or tag),
                       notes=str(item.get("description") or ""),
                       page=page, assets=assets)

    def _parse_github(self, data) -> Release | None:
        item = data[0] if isinstance(data, list) and data else data
        if not isinstance(item, dict):
            return None
        tag = str(item.get("tag_name") or "").strip()
        if not tag:
            return None
        assets = [Asset(name=str(a.get("name") or ""),
                        url=str(a.get("browser_download_url") or ""))
                  for a in item.get("assets") or []
                  if a.get("name") and a.get("browser_download_url")]
        return Release(version=tag.lstrip("vV"),
                       name=str(item.get("name") or tag),
                       notes=str(item.get("body") or ""),
                       page=str(item.get("html_url") or
                                f"{PROJECT_URL_GITHUB}/releases/tag/{tag}"),
                       assets=assets)

    # ------------------------------------------------------------- download
    def wanted_format(self) -> str:
        return resolve_format(str(self.cfg.get("selfupdate_format", "auto")))

    def wanted_asset(self) -> Asset | None:
        return self.release.asset_for(self.wanted_format())

    def download(self, asset: Asset | None = None) -> bool:
        """Fetch one release asset into a temporary directory, with curl."""
        if self._downloading:
            return False
        asset = asset or self.wanted_asset()
        if asset is None:
            self.downloaded.emit(
                False, "",
                f"That release has no {FORMAT_SUFFIX.get(self.wanted_format(), '')} "
                "asset attached.")
            return False
        if not system.curl_available():
            self.downloaded.emit(False, "", "curl is not installed.")
            return False
        target = os.path.join(tempfile.mkdtemp(prefix="update-notifier-"),
                              os.path.basename(asset.name))
        self._downloading = True
        system.run_async(
            "curl", system.curl_download_args(asset.url, target),
            lambda c, o, e: self._download_done(c, e, target, asset),
            self, timeout_ms=900000)
        return True

    def _download_done(self, code: int, err: str, path: str, asset: Asset) -> None:
        self._downloading = False
        if code != 0 or not os.path.exists(path):
            self.downloaded.emit(False, "", err or f"curl exited with {code}.")
            return
        self.downloaded.emit(True, path, f"{asset.name} downloaded.")
