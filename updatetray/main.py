# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Application entry point."""

from __future__ import annotations

import argparse
import signal
import sys

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from . import __version__, autostart, icons
from .config import APP_ID, APP_NAME, Config
from .pkgman import UpdateMonitor
from .tray import UpdateTray


def _already_running(server_name: str) -> bool:
    probe = QLocalSocket()
    probe.connectToServer(server_name)
    if probe.waitForConnected(250):
        probe.close()
        return True
    QLocalServer.removeServer(server_name)
    return False


def _cli(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=APP_ID,
        description=f"{APP_NAME} - a tray icon that watches for system updates.")
    parser.add_argument("--version", action="version",
                        version=f"{APP_NAME} {__version__}")
    parser.add_argument("--check", action="store_true",
                        help="print what is pending and exit, without a tray")
    parser.add_argument("--settings", action="store_true",
                        help="open the settings window straight away")
    return parser.parse_known_args(argv[1:])[0]


def _headless_check(cfg: Config) -> int:
    """--check: one look at the package manager, printed, no GUI.

    Useful in a script or a status bar that is not a tray, and it is also the
    quickest way to see whether the parsing works on a given distribution.
    """
    app = QApplication.instance() or QApplication([])
    monitor = UpdateMonitor(cfg)
    result = {"code": 1}

    def done(ok: bool, message: str) -> None:
        snap = monitor.snapshot()
        print(f"{monitor.backend.display}: {message}")
        for pkg in sorted(snap["packages"], key=lambda p: p.name):
            flags = []
            if pkg.security:
                flags.append("security")
            if pkg.critical:
                flags.append("reboot")
            suffix = f"   [{', '.join(flags)}]" if flags else ""
            print(f"  {pkg.label}{suffix}")
        if snap["reboot"]:
            print("A reboot is required to finish an earlier update.")
        result["code"] = 0 if ok else 1
        app.quit()

    monitor.checkFinished.connect(done)
    if not monitor.check(manual=True):
        print(monitor.backend.note or "Nothing to check with.", file=sys.stderr)
        return 1
    app.exec()
    return result["code"]


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv)
    args = _cli(argv)

    if args.check:
        return _headless_check(Config())

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(icons.app_icon())
    app.setQuitOnLastWindowClosed(False)

    if _already_running(APP_ID):
        print(f"{APP_NAME} is already running.", file=sys.stderr)
        return 0
    guard = QLocalServer()
    guard.listen(APP_ID)

    autostart.clean_legacy() if autostart.is_enabled() else None

    cfg = Config()
    monitor = UpdateMonitor(cfg)
    tray = UpdateTray(cfg, monitor)
    tray.show()
    monitor.start()
    tray.start_selfupdate_schedule()

    # Not having a tray *yet* is normal: a panel registers its
    # StatusNotifierWatcher on the session bus some time after login, and an
    # app started from autostart routinely wins that race. Refusing to run is
    # the wrong answer - wait for it instead, and stay useful meanwhile.
    if not QSystemTrayIcon.isSystemTrayAvailable():
        tray.wait_for_tray()

    if args.settings:
        QTimer.singleShot(0, tray.open_settings)

    signal.signal(signal.SIGINT, lambda *_: app.quit())
    wake = QTimer()
    wake.start(400)
    wake.timeout.connect(lambda: None)

    app.aboutToQuit.connect(monitor.shutdown)
    return app.exec()
