# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Talking to the rest of the system: subprocesses, terminals, systemd, curl.

Everything the tray does on its own is read-only and runs as the user. The
only privileged thing in the whole program is the actual upgrade, and that
goes through pkexec inside a terminal window the user can watch and abort -
there is no daemon, no helper and no root process left behind.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

# Terminals in order of preference, with the flag that makes them run a
# command. "hold" variants keep the window open after the command exits, which
# is what you want when the command is a package upgrade.
TERMINALS: list[tuple[str, list[str]]] = [
    ("konsole", ["konsole", "-e"]),
    ("ptyxis", ["ptyxis", "--"]),
    ("gnome-terminal", ["gnome-terminal", "--"]),
    ("kgx", ["kgx", "-e"]),
    ("alacritty", ["alacritty", "-e"]),
    ("kitty", ["kitty", "-e"]),
    ("wezterm", ["wezterm", "start", "--"]),
    ("foot", ["foot"]),
    ("xfce4-terminal", ["xfce4-terminal", "-x"]),
    ("lxterminal", ["lxterminal", "-e"]),
    ("mate-terminal", ["mate-terminal", "-x"]),
    ("tilix", ["tilix", "-e"]),
    ("terminator", ["terminator", "-x"]),
    ("xterm", ["xterm", "-e"]),
]


def which(prog: str) -> str | None:
    return shutil.which(prog)


def available_terminals() -> list[tuple[str, list[str]]]:
    return [(name, argv) for name, argv in TERMINALS if which(name)]


def terminal_argv(preferred: str = "") -> list[str] | None:
    """The command prefix that runs something in a terminal window."""
    if preferred:
        for name, argv in TERMINALS:
            if name == preferred and which(name):
                return argv
        if which(preferred):
            return [preferred, "-e"]
    found = available_terminals()
    return found[0][1] if found else None


def run(args: list[str], timeout: float = 15.0) -> tuple[int, str, str]:
    """Blocking run for one-shot reads. Never raises."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.SubprocessError):
        return 127, "", "could not run " + " ".join(args[:1])


def run_in_terminal(inner: str, preferred: str = "", hold: bool = True) -> bool:
    """Open a terminal running a shell command. False if nothing is installed.

    The command is wrapped so the window stays up at the end: an upgrade that
    fails would otherwise flash past and leave nothing to read.
    """
    argv = terminal_argv(preferred)
    if argv is None:
        return False
    script = inner
    if hold:
        script = (f"{inner}\n"
                  "printf '\\n\\033[1m--- finished. Press any key to close ---\\033[0m'\n"
                  "read -r -n1 _")
    try:
        subprocess.Popen([*argv, "bash", "-lc", script],
                         start_new_session=True)
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------
# asynchronous one-shot commands
# --------------------------------------------------------------------------
class AsyncRun(QObject):
    """One QProcess wrapped so callers get a single (code, out, err) callback.

    The instance keeps itself alive in a class-level set until it has fired,
    so a caller that does not hold a reference still gets its answer.
    """

    done = Signal(int, str, str)

    _live: set = set()

    def __init__(self, program: str, args: list[str], parent=None) -> None:
        super().__init__(parent)
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.SeparateChannels)
        self._proc.finished.connect(self._finished)
        self._proc.errorOccurred.connect(self._error)
        self._program = program
        self._args = args
        self._fired = False

    def start(self, timeout_ms: int = 120000) -> None:
        AsyncRun._live.add(self)
        self._proc.start(self._program, self._args)
        if timeout_ms > 0:
            QTimer.singleShot(timeout_ms, self._timeout)

    def kill(self) -> None:
        if self._proc.state() != QProcess.NotRunning:
            self._proc.kill()

    def _timeout(self) -> None:
        if not self._fired and self._proc.state() != QProcess.NotRunning:
            self._proc.kill()

    def _error(self, _err) -> None:
        if self._proc.state() == QProcess.NotRunning:
            self._emit(127, "", self._proc.errorString())

    def _finished(self, code: int, _status) -> None:
        out = bytes(self._proc.readAllStandardOutput()).decode(errors="replace")
        err = bytes(self._proc.readAllStandardError()).decode(errors="replace")
        self._emit(code, out.strip(), err.strip())

    def _emit(self, code: int, out: str, err: str) -> None:
        if self._fired:
            return
        self._fired = True
        self.done.emit(code, out, err)
        AsyncRun._live.discard(self)


def run_async(program: str, args: list[str], callback, parent=None,
              timeout_ms: int = 120000) -> AsyncRun:
    job = AsyncRun(program, args, parent)
    job.done.connect(callback)
    job.start(timeout_ms)
    return job


# --------------------------------------------------------------------------
# curl
# --------------------------------------------------------------------------
CURL_UA = "update-notifier"


def curl_available() -> bool:
    return which("curl") is not None


def curl_args(url: str, out: str = "", timeout: int = 20,
              extra: list[str] | None = None) -> list[str]:
    """The argument list for one polite, quiet curl request.

    -f so an HTTP error is a non-zero exit rather than a page of HTML in the
    output, -L so a redirect to a CDN is followed, and a real user agent
    because GitHub rejects requests without one and says so in plain text.
    """
    args = ["-fsSL", "--max-time", str(timeout),
            "-A", f"{CURL_UA}", "-H", "Accept: application/json"]
    if out:
        args += ["-o", out]
    if extra:
        args += extra
    args.append(url)
    return args


def curl_download_args(url: str, out: str, timeout: int = 900) -> list[str]:
    return ["-fL", "--max-time", str(timeout), "-A", CURL_UA, "-o", out, url]


# --------------------------------------------------------------------------
# systemd, for the distribution's own automatic-update timer
# --------------------------------------------------------------------------
def unit_exists(unit: str) -> bool:
    code, out, _ = run(["systemctl", "list-unit-files", unit], timeout=6)
    return code == 0 and unit.split(".")[0] in out


def unit_state(unit: str) -> tuple[str, str]:
    """(ActiveState, UnitFileState) - both "" when systemctl is unavailable."""
    code, out, _ = run(
        ["systemctl", "show", unit, "-p", "ActiveState", "-p", "UnitFileState",
         "--value"], timeout=6)
    if code != 0:
        return "", ""
    lines = out.splitlines()
    return (lines[0].strip() if lines else "",
            lines[1].strip() if len(lines) > 1 else "")


class Privileged(QObject):
    """One pkexec action at a time, reported as (ok, message).

    Used only for the few things the tray offers outside a terminal window -
    enabling the distribution's automatic-update timer, and installing a
    downloaded package of this app.
    """

    result = Signal(bool, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._busy = False

    @property
    def busy(self) -> bool:
        return self._busy

    def run(self, argv: list[str], timeout_ms: int = 600000) -> bool:
        if self._busy:
            return False
        if not which("pkexec"):
            self.result.emit(False, "pkexec is not installed.")
            return True
        self._busy = True
        job = AsyncRun("pkexec", argv, self)
        job._proc.setProcessEnvironment(_qt_env(os.environ.copy()))
        job.done.connect(self._finished)
        job.start(timeout_ms)
        return True

    def _finished(self, code: int, out: str, err: str) -> None:
        self._busy = False
        if code == 0:
            self.result.emit(True, out)
        elif code == 126:
            self.result.emit(False, "")            # prompt dismissed
        elif code == 127:
            self.result.emit(False, err or "Authentication failed.")
        else:
            self.result.emit(False, err or out or f"That exited with {code}.")


def _qt_env(env: dict):
    from PySide6.QtCore import QProcessEnvironment
    qenv = QProcessEnvironment()
    for k, v in env.items():
        qenv.insert(k, v)
    return qenv


# --------------------------------------------------------------------------
# the machine itself
# --------------------------------------------------------------------------
def distro() -> dict[str, str]:
    """/etc/os-release as a dict, empty when it cannot be read."""
    data: dict[str, str] = {}
    try:
        with open("/etc/os-release", encoding="utf-8") as fh:
            for line in fh:
                if "=" in line and not line.startswith("#"):
                    key, _, value = line.partition("=")
                    data[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return data


def distro_family() -> str:
    """rpm, deb, arch, suse or "" - which package family this machine is."""
    info = distro()
    ids = [info.get("ID", "")] + (info.get("ID_LIKE", "") or "").split()
    for token in ids:
        if token in ("fedora", "rhel", "centos", "rocky", "almalinux", "ol"):
            return "rpm"
        if token in ("debian", "ubuntu", "linuxmint", "pop", "raspbian"):
            return "deb"
        if token in ("arch", "manjaro", "endeavouros", "cachyos", "garuda"):
            return "arch"
        if token in ("suse", "opensuse", "opensuse-tumbleweed", "sles"):
            return "suse"
    return ""


def kernel_release() -> str:
    return os.uname().release


def booted_kernel_is_old(installed_kernels: list[str]) -> bool:
    """True when a kernel newer than the running one is already installed."""
    running = kernel_release()
    return any(k and k not in running for k in installed_kernels)


def shell_quote(text: str) -> str:
    return shlex.quote(text)
