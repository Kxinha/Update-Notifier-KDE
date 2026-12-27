# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""The package manager on this machine, and the loop that watches it.

Checking is always read-only and always runs as the user: "dnf check-update",
"checkupdates", "apt list --upgradable", "zypper list-updates". None of them
needs a password, so nothing in the background ever asks for one.

Only the upgrade itself is privileged, and that is deliberately not run from
here - it goes to a terminal window through pkexec, where it can be read and
aborted. A tray icon silently replacing the kernel is not a feature.
"""

from __future__ import annotations

import json
import re
import shlex
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QTimer, Signal

from . import system
from .config import STATE_ORDER


@dataclass
class Package:
    name: str
    arch: str = ""
    new_version: str = ""
    old_version: str = ""
    repo: str = ""
    security: bool = False
    critical: bool = False

    @property
    def label(self) -> str:
        if self.old_version and self.new_version:
            return f"{self.name}  {self.old_version} → {self.new_version}"
        if self.new_version:
            return f"{self.name}  {self.new_version}"
        return self.name


# --------------------------------------------------------------------------
# backends
# --------------------------------------------------------------------------
class Backend:
    """One package manager. Subclasses fill in the commands and the parsing."""

    key = ""
    display = ""
    family = ""                 # rpm | deb | arch | suse
    security_supported = False
    passwordless_check = True
    note = ""                   # shown in the settings when something is off

    def check_argv(self, refresh: bool) -> list[str]:
        raise NotImplementedError

    def parse(self, out: str) -> list[Package]:
        raise NotImplementedError

    def security_argv(self) -> list[str] | None:
        return None

    def parse_security(self, out: str) -> set[str]:
        return set()

    def installed_versions(self) -> dict[str, str]:
        return {}

    def upgrade_command(self, assume_yes: bool, extra: str) -> str:
        raise NotImplementedError

    def download_command(self) -> str:
        raise NotImplementedError

    def reboot_needed(self) -> bool | None:
        return None

    def version(self) -> str:
        return ""


class DnfBackend(Backend):
    key = "dnf"
    display = "dnf"
    family = "rpm"
    security_supported = True

    def __init__(self) -> None:
        # dnf5 rewrote the advisory subcommand; dnf4 still calls it updateinfo.
        self.five = bool(system.which("dnf5"))
        code, out, _ = system.run(["dnf", "--version"], timeout=10)
        if code == 0 and out:
            self.five = self.five or out.lower().startswith("dnf5")
            self._version = out.splitlines()[0].strip()
        else:
            self._version = ""

    def version(self) -> str:
        return self._version

    def check_argv(self, refresh: bool) -> list[str]:
        argv = ["dnf", "check-update"]
        if refresh:
            argv.append("--refresh")
        return argv

    # "name.arch  version  repo", with the repository loading chatter filtered
    # out by the anchor: those lines all start with a space or a capital word
    # that has no ".arch" in it.
    _LINE = re.compile(
        r"^([A-Za-z0-9_.+@-]+)\.([a-z0-9_]+)\s+(\S*\d\S*)\s+(\S+)\s*$")

    def parse(self, out: str) -> list[Package]:
        pkgs: list[Package] = []
        seen: set[str] = set()
        for line in out.splitlines():
            m = self._LINE.match(line)
            if not m:
                continue
            name, arch, version, repo = m.groups()
            if name in seen:
                continue
            seen.add(name)
            pkgs.append(Package(name=name, arch=arch, new_version=version,
                                repo=repo))
        return pkgs

    def security_argv(self) -> list[str] | None:
        if self.five:
            return ["dnf", "advisory", "list", "--available", "--security",
                    "--json"]
        return ["dnf", "updateinfo", "list", "--security"]

    def parse_security(self, out: str) -> set[str]:
        names: set[str] = set()
        text = out.strip()
        if not text:
            return names
        if text.startswith("[") or text.startswith("{"):
            try:
                data = json.loads(text)
            except ValueError:
                return names
            entries = data if isinstance(data, list) else [data]
            for adv in entries:
                for coll in adv.get("collections", []) or []:
                    for pkg in coll.get("packages", []) or []:
                        name = pkg.get("name")
                        if name:
                            names.add(str(name))
                for pkg in adv.get("packages", []) or []:
                    name = pkg.get("name") if isinstance(pkg, dict) else pkg
                    if name:
                        names.add(str(name))
            return names
        # dnf4: "FEDORA-2026-abc  security  firefox-1.2-3.fc46.x86_64"
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            nevra = parts[-1]
            base = nevra.rsplit(".", 2)[0]          # drop .fcXX.arch
            base = re.sub(r"-[^-]+-[^-]+$", "", base)   # drop -version-release
            if base:
                names.add(base)
        return names

    def installed_versions(self) -> dict[str, str]:
        code, out, _ = system.run(
            ["rpm", "-qa", "--qf", "%{NAME}\t%{EVR}\n"], timeout=30)
        if code != 0:
            return {}
        table: dict[str, str] = {}
        for line in out.splitlines():
            name, _, evr = line.partition("\t")
            if name:
                table[name] = evr
        return table

    def upgrade_command(self, assume_yes: bool, extra: str) -> str:
        return " ".join(x for x in
                        ["dnf", "upgrade", "--refresh",
                         "-y" if assume_yes else "", extra] if x)

    def download_command(self) -> str:
        return "dnf upgrade --refresh --downloadonly -y"

    def reboot_needed(self) -> bool | None:
        # needs-restarting -r exits 1 when a reboot is called for, 0 when not.
        code, _, err = system.run(["dnf", "needs-restarting", "-r"], timeout=120)
        if code in (0, 1):
            return code == 1
        if "needs-restarting" in err.lower() or code == 127:
            return None
        return None


class AptBackend(Backend):
    key = "apt"
    display = "apt"
    family = "deb"
    security_supported = True
    note = ("apt only refreshes its lists as root, so the count can lag until "
            "the next upgrade or the system's own timer runs. Everything this "
            "tray does stays passwordless.")

    def version(self) -> str:
        code, out, _ = system.run(["apt-get", "--version"], timeout=10)
        return out.splitlines()[0].strip() if code == 0 and out else ""

    def check_argv(self, refresh: bool) -> list[str]:
        # No --refresh: "apt-get update" needs root, and asking for a password
        # every half hour in the background is not acceptable.
        return ["apt", "list", "--upgradable"]

    _LINE = re.compile(
        r"^([^/\s]+)/(\S+)\s+(\S+)\s+(\S+)"
        r"(?:\s+\[upgradable from:\s*([^\]]+)\])?")

    def parse(self, out: str) -> list[Package]:
        pkgs: list[Package] = []
        seen: set[str] = set()
        for line in out.splitlines():
            if line.startswith("Listing") or not line.strip():
                continue
            m = self._LINE.match(line.strip())
            if not m:
                continue
            name, repo, new, arch, old = m.groups()
            if name in seen:
                continue
            seen.add(name)
            pkgs.append(Package(name=name, arch=arch, new_version=new,
                                old_version=(old or "").strip(), repo=repo,
                                security="security" in repo.lower()))
        return pkgs

    def parse_security(self, out: str) -> set[str]:
        return set()

    def upgrade_command(self, assume_yes: bool, extra: str) -> str:
        yes = "-y " if assume_yes else ""
        return f"apt-get update && apt-get {yes}upgrade {extra}".strip()

    def download_command(self) -> str:
        return "apt-get update && apt-get -y -d upgrade"

    def reboot_needed(self) -> bool | None:
        import os
        return os.path.exists("/var/run/reboot-required")


class PacmanBackend(Backend):
    key = "pacman"
    display = "pacman"
    family = "arch"
    security_supported = False

    def __init__(self) -> None:
        # checkupdates, from pacman-contrib, syncs into a temporary database
        # instead of touching the system one, so it needs no password. Without
        # it "pacman -Qu" only sees what was already synced, and the count goes
        # stale between upgrades.
        self.has_checkupdates = bool(system.which("checkupdates"))
        self.passwordless_check = True
        if not self.has_checkupdates:
            self.note = ("Install pacman-contrib for the checkupdates command. "
                         "Without it the count only reflects the last time the "
                         "package databases were synced.")

    def version(self) -> str:
        code, out, _ = system.run(["pacman", "--version"], timeout=10)
        if code != 0:
            return ""
        for line in out.splitlines():
            if "Pacman" in line:
                return line.strip().lstrip("<>. ")
        return ""

    def check_argv(self, refresh: bool) -> list[str]:
        return ["checkupdates"] if self.has_checkupdates else ["pacman", "-Qu"]

    _LINE = re.compile(r"^([A-Za-z0-9_.@+-]+)\s+(\S+)\s+->\s+(\S+)")

    def parse(self, out: str) -> list[Package]:
        pkgs: list[Package] = []
        for line in out.splitlines():
            m = self._LINE.match(line.strip())
            if m:
                name, old, new = m.groups()
                pkgs.append(Package(name=name, old_version=old, new_version=new))
        return pkgs

    def upgrade_command(self, assume_yes: bool, extra: str) -> str:
        yes = "--noconfirm " if assume_yes else ""
        return f"pacman -Syu {yes}{extra}".strip()

    def download_command(self) -> str:
        return "pacman -Syuw --noconfirm"

    def reboot_needed(self) -> bool | None:
        code, out, _ = system.run(["pacman", "-Q", "linux"], timeout=10)
        if code != 0 or not out:
            return None
        parts = out.split()
        if len(parts) < 2:
            return None
        installed = parts[1].split("-")[0]
        return installed not in system.kernel_release()


class ZypperBackend(Backend):
    key = "zypper"
    display = "zypper"
    family = "suse"
    security_supported = True

    def version(self) -> str:
        code, out, _ = system.run(["zypper", "--version"], timeout=10)
        return out.strip() if code == 0 else ""

    def check_argv(self, refresh: bool) -> list[str]:
        return ["zypper", "--non-interactive", "--quiet", "list-updates"]

    def parse(self, out: str) -> list[Package]:
        pkgs: list[Package] = []
        for line in out.splitlines():
            if "|" not in line or line.startswith("-"):
                continue
            cols = [c.strip() for c in line.split("|")]
            if len(cols) < 6 or cols[0] not in ("v", "S", ""):
                continue
            if cols[2].lower() in ("name", ""):
                continue
            pkgs.append(Package(name=cols[2], old_version=cols[3],
                                new_version=cols[4], arch=cols[5],
                                repo=cols[1]))
        return pkgs

    def security_argv(self) -> list[str] | None:
        return ["zypper", "--non-interactive", "--quiet", "list-patches",
                "--category", "security"]

    def parse_security(self, out: str) -> set[str]:
        names: set[str] = set()
        for line in out.splitlines():
            if "|" not in line:
                continue
            cols = [c.strip() for c in line.split("|")]
            if len(cols) > 1 and cols[1] and cols[1].lower() != "name":
                names.add(cols[1])
        return names

    def upgrade_command(self, assume_yes: bool, extra: str) -> str:
        yes = "--non-interactive " if assume_yes else ""
        return f"zypper refresh && zypper {yes}update {extra}".strip()

    def download_command(self) -> str:
        return "zypper refresh && zypper --non-interactive update --download-only"

    def reboot_needed(self) -> bool | None:
        code, _, _ = system.run(["zypper", "needs-rebooting"], timeout=30)
        return code == 102 if code in (0, 102) else None


class NoBackend(Backend):
    key = ""
    display = "none"
    note = ("No supported package manager was found. dnf, apt, pacman and "
            "zypper are the ones this understands.")

    def check_argv(self, refresh: bool) -> list[str]:
        return []

    def parse(self, out: str) -> list[Package]:
        return []

    def upgrade_command(self, assume_yes: bool, extra: str) -> str:
        return ""

    def download_command(self) -> str:
        return ""


def detect() -> Backend:
    """The package manager of this machine, picked once at startup."""
    if system.which("dnf"):
        return DnfBackend()
    if system.which("apt") or system.which("apt-get"):
        return AptBackend()
    if system.which("pacman"):
        return PacmanBackend()
    if system.which("zypper"):
        return ZypperBackend()
    return NoBackend()


def privileged_shell(command: str) -> str:
    """Wrap an upgrade command so the WHOLE of it runs as root.

    "pkexec apt-get update && apt-get upgrade" elevates only the first half:
    the shell splits on && before pkexec ever sees it, and the upgrade then
    runs as the user and fails. Every backend that chains commands hits this,
    so the whole string goes to one privileged shell.
    """
    return f"pkexec sh -c {shlex.quote(command)}"


# --------------------------------------------------------------------------
# the monitor
# --------------------------------------------------------------------------
class UpdateMonitor(QObject):
    """Runs the check on a timer and keeps the last answer.

    Nothing here blocks: every external command goes through QProcess, and the
    result comes back on the Qt event loop. A check that hangs on an
    unreachable mirror is killed by its own timeout and reported as offline
    rather than freezing the icon on "checking" for ever.
    """

    changed = Signal()                    # anything at all moved
    stateChanged = Signal(str, str)       # old, new
    checkStarted = Signal()
    checkFinished = Signal(bool, str)     # ok, message

    def __init__(self, cfg, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.backend = detect()

        self.packages: list[Package] = []
        self.last_check: float = 0.0
        self.last_error: str = ""
        self.busy = False
        self.installing = False
        self.reboot = False
        self.app_update = ""              # version string when one is out
        self._state = "unknown"
        self._notified_count = 0
        self._notified_at = 0.0
        self._job = None

        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.check(manual=False))

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self.reload_intervals()
        if self.cfg.get("check_on_start", True):
            delay = max(0, int(self.cfg.get("check_delay_s", 20))) * 1000
            QTimer.singleShot(delay, lambda: self.check(manual=False))

    def shutdown(self) -> None:
        self.timer.stop()
        if self._job is not None:
            self._job.kill()

    def reload_intervals(self) -> None:
        minutes = max(1, int(self.cfg.get("check_interval_min", 30)))
        self.timer.start(minutes * 60 * 1000)

    # ----------------------------------------------------------------- state
    def state(self) -> str:
        flags = {
            "installing": self.installing,
            "checking": self.busy,
            "error": bool(self.last_error) and self.last_error != "offline",
            "offline": self.last_error == "offline",
            "reboot": self.reboot,
            "critical": bool(self.critical_packages()),
            "security": bool(self.security_packages()),
            "updates": bool(self.pending()),
            "appupdate": bool(self.app_update),
            "uptodate": self.last_check > 0,
            "unknown": True,
        }
        for key in STATE_ORDER:
            if flags.get(key):
                return key
        return "unknown"

    def _publish(self) -> None:
        new = self.state()
        old, self._state = self._state, new
        if new != old:
            self.stateChanged.emit(old, new)
        self.changed.emit()

    # ------------------------------------------------------------- accessors
    def pending(self) -> list[Package]:
        return self.packages

    def security_packages(self) -> list[Package]:
        return [p for p in self.packages if p.security]

    def critical_packages(self) -> list[Package]:
        return [p for p in self.packages if p.critical]

    def count_for(self, source: str) -> int:
        if source == "security":
            return len(self.security_packages())
        if source == "critical":
            return len(self.critical_packages())
        return len(self.packages)

    def snapshot(self) -> dict:
        return {
            "state": self.state(),
            "backend": self.backend.key,
            "backend_display": self.backend.display,
            "backend_note": self.backend.note,
            "pending": len(self.packages),
            "security": len(self.security_packages()),
            "critical": len(self.critical_packages()),
            "packages": list(self.packages),
            "last_check": self.last_check,
            "last_error": self.last_error,
            "busy": self.busy,
            "installing": self.installing,
            "reboot": self.reboot,
            "app_update": self.app_update,
            "next_check": (self.last_check +
                           max(1, int(self.cfg.get("check_interval_min", 30))) * 60
                           if self.last_check else 0),
        }

    # ------------------------------------------------------------- the check
    def check(self, manual: bool = True) -> bool:
        """Ask the package manager what is pending. False if already running."""
        if self.busy or self.installing:
            return False
        if not self.backend.key:
            self.last_error = self.backend.note
            self._publish()
            return False
        self.busy = True
        self.checkStarted.emit()
        self._publish()

        refresh = bool(self.cfg.get("refresh_metadata", True))
        argv = self.backend.check_argv(refresh)
        # Generous: a Rawhide metadata refresh over a slow mirror is minutes,
        # and killing it early would report "offline" on a working machine.
        self._job = system.run_async(
            argv[0], argv[1:], lambda c, o, e: self._check_done(c, o, e, manual),
            self, timeout_ms=900000)
        return True

    def _check_done(self, code: int, out: str, err: str, manual: bool) -> None:
        self._job = None
        self.busy = False

        # dnf answers 100 when there are updates and 0 when there are none;
        # checkupdates answers 2 for "nothing to do". In neither case does the
        # exit code separate "no updates" from "it broke", so the output is
        # what counts - but a command that could not run at all does show up
        # here, and must not be reported as a clean, up-to-date system.
        failed = code not in (0, 100, 2) or code == 127
        packages = self.backend.parse(out)
        if failed and not packages:
            text = (err or out or "").strip()
            offline = any(w in text.lower() for w in (
                "could not resolve", "connection", "network", "timeout",
                "temporary failure", "unreachable", "no route", "failed to"))
            self.last_error = "offline" if offline else (text or "the check failed")
            self.checkFinished.emit(False, self.last_error)
            self._publish()
            return

        self.last_error = ""
        packages = self._apply_filters(packages)
        self._fill_versions(packages)
        self.packages = packages
        self.last_check = time.time()

        self._collect_security(manual)

    def _apply_filters(self, packages: list[Package]) -> list[Package]:
        ignore = str(self.cfg.get("ignore_pattern", "")).strip()
        if ignore:
            try:
                skip = re.compile(ignore, re.I)
                packages = [p for p in packages if not skip.search(p.name)]
            except re.error:
                pass
        pattern = str(self.cfg.get("critical_pattern", "")).strip()
        if pattern:
            try:
                critical = re.compile(pattern, re.I)
                for pkg in packages:
                    pkg.critical = bool(critical.match(pkg.name))
            except re.error:
                pass
        return packages

    def _fill_versions(self, packages: list[Package]) -> None:
        if not packages or all(p.old_version for p in packages):
            return
        table = self.backend.installed_versions()
        if not table:
            return
        for pkg in packages:
            if not pkg.old_version:
                pkg.old_version = table.get(pkg.name, "")

    def _collect_security(self, manual: bool) -> None:
        argv = self.backend.security_argv()
        if not argv or not self.packages:
            self._finish_check(manual)
            return
        self._job = system.run_async(
            argv[0], argv[1:],
            lambda c, o, e: self._security_done(c, o, manual),
            self, timeout_ms=300000)

    def _security_done(self, code: int, out: str, manual: bool) -> None:
        self._job = None
        if code in (0, 100):
            names = self.backend.parse_security(out)
            if names:
                for pkg in self.packages:
                    if pkg.name in names:
                        pkg.security = True
        self._check_reboot(manual)

    def _check_reboot(self, manual: bool) -> None:
        # Cheap on apt (a file), a subprocess elsewhere; either way it runs off
        # the event loop so a slow needs-restarting cannot stall the icon.
        needed = self.backend.reboot_needed()
        self.reboot = bool(needed)
        self._finish_check(manual)

    def _finish_check(self, manual: bool) -> None:
        self.checkFinished.emit(True, self._summary())
        self._publish()

    def _summary(self) -> str:
        n = len(self.packages)
        if n == 0:
            return "The system is up to date."
        bits = [f"{n} update{'s' if n != 1 else ''} available"]
        sec = len(self.security_packages())
        crit = len(self.critical_packages())
        if sec:
            bits.append(f"{sec} with a security advisory")
        if crit:
            bits.append(f"{crit} needing a reboot")
        return ", ".join(bits) + "."

    # -------------------------------------------------------- notify policy
    def should_notify(self) -> bool:
        """True when the pending set is worth interrupting the user about.

        The rule is "when it goes up", not "every time we look": a check every
        half hour that says the same thing every time is noise. A repeat can be
        asked for, and then it is time based.
        """
        count = len(self.packages)
        if count < max(1, int(self.cfg.get("notify_threshold", 1))):
            return False
        if count > self._notified_count:
            self._notified_count = count
            self._notified_at = time.time()
            return True
        hours = int(self.cfg.get("renotify_hours", 0))
        if hours and time.time() - self._notified_at >= hours * 3600:
            self._notified_at = time.time()
            return True
        return False

    def reset_notify(self) -> None:
        self._notified_count = 0
        self._notified_at = 0.0

    # ------------------------------------------------------------ installing
    def upgrade_command(self) -> str:
        return self.backend.upgrade_command(
            bool(self.cfg.get("upgrade_assume_yes", True)),
            str(self.cfg.get("upgrade_extra_args", "")))

    def install(self) -> bool:
        """Open a terminal running the upgrade under pkexec. False if there is
        no terminal installed to run it in."""
        command = self.upgrade_command()
        if not command:
            return False
        ok = system.run_in_terminal(
            privileged_shell(command), str(self.cfg.get("terminal", "")))
        if ok:
            self.installing = True
            self._publish()
            # There is no way to watch a detached terminal, so the state is
            # settled by re-checking rather than by waiting on a process.
            QTimer.singleShot(20000, self._installing_over)
        return ok

    def download(self) -> bool:
        command = self.backend.download_command()
        if not command:
            return False
        return system.run_in_terminal(
            privileged_shell(command), str(self.cfg.get("terminal", "")))

    def _installing_over(self) -> None:
        self.installing = False
        self.reset_notify()
        self.check(manual=False)
