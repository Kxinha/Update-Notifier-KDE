# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""The tray icon itself: menu, tooltip, animation loop and notifications."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
)

from . import __version__, autostart, icons, pkgman, selfupdate, system
from .config import APP_NAME, CONFIG_FILE, PROJECT_URL, PROJECT_URL_GITHUB, STATES

STATE_LABELS = dict(STATES)


def fmt_clock(when: float) -> str:
    return time.strftime("%H:%M", time.localtime(when)) if when else "never"


def fmt_ago(when: float) -> str:
    if not when:
        return "never"
    delta = max(0, int(time.time() - when))
    if delta < 90:
        return "just now"
    if delta < 3600:
        return f"{delta // 60} min ago"
    if delta < 86400:
        return f"{delta // 3600} h ago"
    return f"{delta // 86400} d ago"


class UpdateTray(QObject):
    def __init__(self, cfg, monitor, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.monitor = monitor
        self.priv = system.Privileged(self)
        self.updates = selfupdate.SelfUpdateChecker(cfg, self)
        self.settings_dialog = None

        self.phase = 0.0
        self._menu_fingerprint_cache: tuple | None = None
        self._pending_install: tuple[str, str] = ("", "")

        self.tray = QSystemTrayIcon(parent)
        self.tray.setIcon(icons.app_icon())
        self.tray.activated.connect(self._on_activated)

        self.menu = QMenu()
        self.tray.setContextMenu(self.menu)
        self.menu.aboutToShow.connect(self.rebuild_menu)

        self.anim = QTimer(self)
        self.anim.timeout.connect(self._tick)

        monitor.changed.connect(self.refresh)
        monitor.stateChanged.connect(self._on_state)
        monitor.checkFinished.connect(self._on_check_finished)
        self.updates.checked.connect(self._on_selfupdate_checked)
        self.updates.downloaded.connect(self._on_downloaded)
        self.priv.result.connect(self._on_priv)

        self.apply_settings()
        self.rebuild_menu()
        self.refresh()

    # ------------------------------------------------------------------ setup
    def show(self) -> None:
        self.tray.show()

    def start_selfupdate_schedule(self) -> None:
        """Check this app's own releases according to the chosen policy."""
        when = str(self.cfg.get("selfupdate_check", "startup"))
        if when == "never":
            return
        last = float(self.cfg.get("selfupdate_last_check", 0) or 0)
        period = {"startup": 0, "daily": 86400, "weekly": 604800}.get(when, 0)
        if period and time.time() - last < period:
            return
        QTimer.singleShot(45000, lambda: self.updates.check())

    # --------------------------------------------------- waiting for a panel
    def wait_for_tray(self) -> None:
        """Keep trying until somewhere to put the icon turns up.

        Qt answers isSystemTrayAvailable() from whatever is on the session bus
        at that instant, so an app started from autostart routinely gets told
        there is no tray on a desktop that certainly has one. Poll, say nothing
        for the first few seconds, and only explain if it really is not coming.
        """
        self._tray_wait_elapsed = 0
        self._tray_notice = None
        QApplication.instance().setQuitOnLastWindowClosed(True)
        self._tray_timer = QTimer(self)
        self._tray_timer.timeout.connect(self._poll_for_tray)
        self._tray_timer.start(1000)

    def _poll_for_tray(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray_timer.stop()
            QApplication.instance().setQuitOnLastWindowClosed(False)
            self.tray.show()
            self.refresh()
            if self._tray_notice is not None:
                self._tray_notice.done(0)
                self._tray_notice = None
            return
        self._tray_wait_elapsed += 1
        if self._tray_wait_elapsed == 15:
            self._explain_no_tray()
        elif self._tray_wait_elapsed == 60:
            self._tray_timer.setInterval(5000)

    def _explain_no_tray(self) -> None:
        box = QMessageBox(QMessageBox.Information, APP_NAME, "")
        box.setWindowIcon(icons.app_icon())
        box.setTextFormat(Qt.RichText)
        box.setText(
            "<b>Nothing is offering a system tray yet.</b><br><br>"
            "A panel publishes one on the session bus when it starts, and this "
            "can simply be running ahead of it — at login that is routine. "
            "The icon will appear on its own the moment a tray shows up; "
            "nothing needs restarting.<br><br>"
            "If it never does, something has to provide one:<br>"
            "• KDE Plasma, Xfce, LXQt, Cinnamon and MATE all do<br>"
            "• GNOME needs the <i>AppIndicator and KStatusNotifierItem "
            "Support</i> extension<br>"
            "• Sway, Hyprland and i3 need a bar with a tray module, such as "
            "waybar; on X11, <tt>stalonetray</tt> or <tt>trayer</tt> also work")
        open_window = box.addButton("Open the window instead", QMessageBox.AcceptRole)
        box.addButton("Wait in the background", QMessageBox.RejectRole)
        self._tray_notice = box
        box.exec()
        self._tray_notice = None
        if box.clickedButton() is open_window:
            self.open_settings()

    def apply_settings(self) -> None:
        fps = max(1, min(60, int(self.cfg.get("animation_fps", 20))))
        self.anim.setInterval(int(1000 / fps))
        self.monitor.reload_intervals()
        self._restart_anim_if_needed()
        self.refresh()

    # ------------------------------------------------------------- animation
    def _current_animation(self) -> str:
        """The animation for the state we are in, and nothing else.

        This used to also consult an "animate when idle" switch that could
        veto the choice made per state. Two controls for one decision meant
        the honest one lost: picking an animation for "Up to date" applied
        cleanly, saved, previewed correctly in the settings window - and then
        did nothing in the tray, with nowhere to see why. A state is kept
        still by setting its animation to None.
        """
        return self.cfg.animation_for(self.monitor.state())

    def _restart_anim_if_needed(self) -> None:
        if self._current_animation() == "none":
            self.anim.stop()
            self.phase = 0.0
        elif not self.anim.isActive():
            self.anim.start()

    def _tick(self) -> None:
        fps = max(1, min(60, int(self.cfg.get("animation_fps", 20))))
        speed = max(0.1, min(4.0, float(self.cfg.get("animation_speed", 1.0))))
        self.phase = (self.phase + speed / (fps * 2.0)) % 1.0
        self._paint()

    # ------------------------------------------------------------------ paint
    def _ctx(self) -> icons.RenderCtx:
        snap = self.monitor.snapshot()
        style = str(self.cfg.get("icon_style", "arrow_tray"))
        source = str(self.cfg.get("badge_source", "pending"))
        count = self.monitor.count_for(source)

        badge = bool(self.cfg.get("show_badge", True))
        if count == 0 and not self.cfg.get("badge_when_zero", False):
            badge = False

        dot = ""
        if style in icons.FIXED_BRAND_STYLES and self.cfg.get("state_dot", True):
            dot = self.cfg.color_for(snap["state"])

        return icons.RenderCtx(
            pending=snap["pending"],
            security=snap["security"],
            critical=snap["critical"],
            progress=-1.0,
            thickness=float(self.cfg.get("icon_thickness", 1.0)),
            padding=float(self.cfg.get("icon_padding", 0.04)),
            scale=float(self.cfg.get("icon_scale", 1.12)),
            badge=badge,
            badge_text=str(count),
            badge_style=str(self.cfg.get("badge_style", "circle")),
            badge_position=str(self.cfg.get("badge_position", "br")),
            badge_color=str(self.cfg.get("badge_color", "#0d1117")),
            badge_text_color=str(self.cfg.get("badge_text_color", "#ffffff")),
            state_dot=dot,
        )

    def _paint(self) -> None:
        state = self.monitor.state()
        self.tray.setIcon(icons.render_icon(
            str(self.cfg.get("icon_style", "arrow_tray")),
            self.cfg.color_for(state),
            self._current_animation(),
            self.phase,
            self._ctx(),
        ))

    def refresh(self) -> None:
        snap = self.monitor.snapshot()
        snap["app_update"] = self.updates.release.version if self.updates.available else ""
        self.monitor.app_update = snap["app_update"]

        if self.cfg.get("hide_when_uptodate", False) and snap["state"] == "uptodate":
            self.tray.hide()
        elif not self.tray.isVisible():
            self.tray.show()
        self._restart_anim_if_needed()
        self._paint()
        self.tray.setToolTip(self._tooltip(snap))

        # Keep the exported menu in step with reality, not only with the last
        # time somebody opened it: a D-Bus tray hands the panel whatever layout
        # it was given, and a stale one says "up to date" for ever.
        fingerprint = self._menu_fingerprint(snap)
        if fingerprint != self._menu_fingerprint_cache and not self.menu.isVisible():
            self._menu_fingerprint_cache = fingerprint
            self.rebuild_menu()

    def _menu_fingerprint(self, snap: dict) -> tuple:
        return (
            snap["state"], snap["pending"], snap["security"], snap["critical"],
            snap["reboot"], snap["busy"], snap["installing"],
            int(snap["last_check"]), snap["last_error"], snap["app_update"],
            autostart.is_enabled(),
            tuple(p.name for p in snap["packages"][:40]),
        )

    def _tooltip(self, snap: dict) -> str:
        head = f"{APP_NAME} — {STATE_LABELS.get(snap['state'], snap['state'])}"
        if not self.cfg.get("tooltip_details", True):
            return head
        lines = [head]
        if snap["last_error"] == "offline":
            lines.append("The repositories could not be reached.")
        elif snap["last_error"]:
            lines.append(snap["last_error"][:200])
        if snap["pending"]:
            lines.append(f"{snap['pending']} package"
                         f"{'s' if snap['pending'] != 1 else ''} to upgrade")
            if snap["security"]:
                lines.append(f"{snap['security']} with a security advisory")
            if snap["critical"]:
                names = ", ".join(p.name for p in snap["packages"]
                                  if p.critical)[:120]
                lines.append(f"Kernel or driver: {names}")
        elif snap["last_check"]:
            lines.append("Nothing to upgrade.")
        if snap["reboot"]:
            lines.append("A reboot is required to finish an earlier update.")
        if snap["app_update"]:
            lines.append(f"{APP_NAME} {snap['app_update']} is out.")
        lines.append(f"{self.monitor.backend.display} · checked {fmt_ago(snap['last_check'])}")
        return "\n".join(lines)

    # ------------------------------------------------------------------- menu
    def rebuild_menu(self) -> None:
        snap = self.monitor.snapshot()
        snap["app_update"] = self.updates.release.version if self.updates.available else ""
        self._menu_fingerprint_cache = self._menu_fingerprint(snap)
        m = self.menu
        m.clear()

        if snap["app_update"]:
            act = m.addAction(f"{APP_NAME} {snap['app_update']} is out — update…")
            act.setToolTip("A newer release of this tray is available.")
            act.triggered.connect(self._offer_selfupdate)
            m.addSeparator()

        header = m.addAction(self._headline(snap))
        header.setEnabled(False)

        if snap["security"]:
            sec = m.addAction(f"    {snap['security']} with a security advisory")
            sec.setEnabled(False)
        if snap["critical"]:
            names = ", ".join(p.name for p in snap["packages"] if p.critical)
            crit = m.addAction(f"    kernel or driver: {names[:60]}"
                               + ("…" if len(names) > 60 else ""))
            crit.setToolTip("Updating these means the machine has to be "
                            "restarted before they take effect.")
            crit.setEnabled(False)
        if snap["last_error"] and snap["last_error"] != "offline":
            err = m.addAction(f"    {snap['last_error'][:70]}")
            err.setEnabled(False)

        when = m.addAction(self._timing_line(snap))
        when.setEnabled(False)

        # ---- actions ---------------------------------------------------
        m.addSeparator()
        check = m.addAction("Check now")
        check.setEnabled(not snap["busy"] and not snap["installing"])
        check.triggered.connect(lambda: self.check_now())

        install = m.addAction("Install updates…")
        install.setEnabled(bool(snap["pending"]) and not snap["installing"])
        install.setToolTip("Opens a terminal running the upgrade under pkexec, "
                           "so it can be read and stopped.")
        install.triggered.connect(self.install_updates)

        download = m.addAction("Download without installing")
        download.setEnabled(bool(snap["pending"]) and not snap["installing"])
        download.setToolTip("Fetches the packages now so the actual upgrade is "
                            "quick and works offline.")
        download.triggered.connect(self.download_updates)

        if snap["packages"]:
            self._add_package_menu(m, snap)

        if snap["reboot"]:
            m.addSeparator()
            reb = m.addAction("A reboot is required")
            reb.setEnabled(False)
            m.addAction("Reboot now…", self._reboot)

        # ---- appearance and the rest -----------------------------------
        m.addSeparator()
        style_menu = m.addMenu("Icon")
        group = QActionGroup(style_menu)
        group.setExclusive(True)
        current = str(self.cfg.get("icon_style", "arrow_tray"))
        for key, label in icons.ICON_STYLES:
            act = QAction(label, style_menu)
            act.setCheckable(True)
            act.setChecked(key == current)
            act.triggered.connect(lambda _c=False, k=key: self._set_style(k))
            group.addAction(act)
            style_menu.addAction(act)

        boot = QAction("Start with system", m)
        boot.setCheckable(True)
        boot.setChecked(autostart.is_enabled())
        boot.setToolTip("Write a desktop entry into ~/.config/autostart so this "
                        "icon is there at the next login, without opening it by "
                        "hand.")
        boot.toggled.connect(self._set_autostart)
        m.addAction(boot)

        quiet = QAction("Silence notifications", m)
        quiet.setCheckable(True)
        quiet.setChecked(not self.cfg.get("notifications_enabled", True))
        quiet.toggled.connect(self._set_quiet)
        m.addAction(quiet)

        m.addAction("Settings…", self.open_settings)

        m.addSeparator()
        m.addAction("Copy status", self._copy_status)
        m.addAction("Open config folder", self._open_config)
        m.addAction(f"Check for {APP_NAME} updates", self.check_app_updates)
        m.addAction("About", self._about)
        m.addAction("Quit", self._quit)

    def _headline(self, snap: dict) -> str:
        if snap["installing"]:
            return f"{APP_NAME} — installing…"
        if snap["busy"]:
            return f"{APP_NAME} — checking…"
        if snap["last_error"] == "offline":
            return f"{APP_NAME} — the repositories are unreachable"
        if snap["last_error"]:
            return f"{APP_NAME} — the check failed"
        if not snap["last_check"]:
            return f"{APP_NAME} — not checked yet"
        n = snap["pending"]
        if n == 0:
            return f"{APP_NAME} — the system is up to date"
        return f"{APP_NAME} — {n} update{'s' if n != 1 else ''} available"

    def _timing_line(self, snap: dict) -> str:
        parts = [f"{self.monitor.backend.display}",
                 f"checked {fmt_ago(snap['last_check'])}"]
        if snap["next_check"] and not snap["busy"]:
            parts.append(f"next at {fmt_clock(snap['next_check'])}")
        return "    " + "  ·  ".join(parts)

    def _add_package_menu(self, m: QMenu, snap: dict) -> None:
        limit = max(1, int(self.cfg.get("package_limit", 20)))
        packages = snap["packages"]
        sub = m.addMenu(f"Packages ({len(packages)})")
        # Security first, then the reboot-forcing ones, then the rest: the
        # order answers "does this matter?" without reading every line.
        ordered = (sorted([p for p in packages if p.security], key=lambda p: p.name)
                   + sorted([p for p in packages if p.critical and not p.security],
                            key=lambda p: p.name)
                   + sorted([p for p in packages if not p.security and not p.critical],
                            key=lambda p: p.name))
        for pkg in ordered[:limit]:
            mark = "!" if pkg.security else ("*" if pkg.critical else " ")
            act = sub.addAction(f"{mark} {pkg.label}")
            if pkg.security:
                act.setToolTip("Has a security advisory.")
            elif pkg.critical:
                act.setToolTip("Kernel or driver: a reboot will be needed.")
            act.triggered.connect(lambda _c=False, v=pkg.name:
                                  self._copy(v, f"{v} copied."))
        if len(ordered) > limit:
            more = sub.addAction(f"…and {len(ordered) - limit} more")
            more.setEnabled(False)
        sub.addSeparator()
        sub.addAction("Copy the whole list", self._copy_packages)

    # ------------------------------------------------------------------ acts
    def check_now(self) -> None:
        if not self.monitor.check(manual=True):
            self._notify(APP_NAME, "A check is already running.")

    def install_updates(self) -> None:
        if self.cfg.get("confirm_install", True):
            snap = self.monitor.snapshot()
            extra = ""
            if snap["critical"]:
                extra = ("\n\nThis includes a kernel or driver package, so the "
                         "machine will have to be restarted afterwards.")
            box = QMessageBox(
                QMessageBox.Question, APP_NAME,
                f"Install {snap['pending']} update"
                f"{'s' if snap['pending'] != 1 else ''} now?\n\n"
                f"A terminal opens running:\n  "
                f"{pkgman.privileged_shell(self.monitor.upgrade_command())}"
                f"\n\nYou can read it and stop it there.{extra}",
                QMessageBox.Yes | QMessageBox.No)
            box.setWindowIcon(icons.app_icon())
            if box.exec() != QMessageBox.Yes:
                return
        if not self.monitor.install():
            self._warn("No terminal", self._no_terminal_text())

    def download_updates(self) -> None:
        if not self.monitor.download():
            self._warn("No terminal", self._no_terminal_text())

    @staticmethod
    def _no_terminal_text() -> str:
        return ("The upgrade runs in a terminal window so you can watch it and "
                "stop it, and no terminal emulator was found.\n\n"
                "Install one — konsole, gnome-terminal, alacritty, kitty, foot "
                "and xterm are all understood — or run the upgrade yourself.")

    def _reboot(self) -> None:
        box = QMessageBox(QMessageBox.Question, APP_NAME,
                          "Restart the machine now?\n\n"
                          "Everything unsaved is lost.",
                          QMessageBox.Yes | QMessageBox.No)
        box.setWindowIcon(icons.app_icon())
        if box.exec() != QMessageBox.Yes:
            return
        system.run(["systemctl", "reboot"], timeout=10)

    def _copy(self, value: str, note: str) -> None:
        QApplication.clipboard().setText(value)
        self._notify(APP_NAME, note)

    def _copy_packages(self) -> None:
        lines = []
        for pkg in sorted(self.monitor.pending(), key=lambda p: p.name):
            flags = []
            if pkg.security:
                flags.append("security")
            if pkg.critical:
                flags.append("reboot")
            suffix = f"   [{', '.join(flags)}]" if flags else ""
            lines.append(pkg.label + suffix)
        QApplication.clipboard().setText("\n".join(lines))
        self._notify(APP_NAME, f"{len(lines)} packages copied.")

    def _copy_status(self) -> None:
        snap = self.monitor.snapshot()
        lines = [
            f"{APP_NAME} {__version__}",
            f"  state    : {STATE_LABELS.get(snap['state'], snap['state'])}",
            f"  manager  : {snap['backend_display']} ({self.monitor.backend.version()})",
            f"  pending  : {snap['pending']}",
            f"  security : {snap['security']}",
            f"  critical : {snap['critical']}",
            f"  reboot   : {'yes' if snap['reboot'] else 'no'}",
            f"  checked  : {fmt_clock(snap['last_check'])} ({fmt_ago(snap['last_check'])})",
        ]
        if snap["last_error"]:
            lines.append(f"  error    : {snap['last_error']}")
        for pkg in sorted(snap["packages"], key=lambda p: p.name):
            lines.append(f"  package  : {pkg.label}")
        QApplication.clipboard().setText("\n".join(lines))
        self._notify(APP_NAME, "Status copied to the clipboard.")

    def _set_quiet(self, quiet: bool) -> None:
        self.cfg["notifications_enabled"] = not quiet
        self.cfg.save()

    def _set_autostart(self, enabled: bool) -> None:
        """Toggle the login entry from the menu.

        It lives in the settings window too, but the menu is where anybody
        looks for it - 1.x had it there and the rewrite left it behind, so the
        only way to stop opening the tray by hand every login was to know it
        was on the Behaviour tab.
        """
        if not autostart.set_enabled(enabled):
            self._warn("Autostart",
                       "Could not write the autostart entry in "
                       f"{autostart.AUTOSTART_DIR}.")
            return
        self._notify(APP_NAME, "It will start with your session."
                     if enabled else "It will no longer start on its own.")
        # Keep an open settings window from showing the stale value.
        if self.settings_dialog is not None:
            self.settings_dialog.tray_autostart.setChecked(autostart.is_enabled())
        self._menu_fingerprint_cache = None

    def _set_style(self, key: str) -> None:
        self.cfg["icon_style"] = key
        self.cfg.save()
        self._paint()

    def _open_config(self) -> None:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(CONFIG_FILE.parent)))

    # ------------------------------------------------------- this app's own
    def check_app_updates(self) -> None:
        if not self.updates.check():
            self._notify(APP_NAME, "That check is already running.")

    def _on_selfupdate_checked(self, ok: bool, message: str) -> None:
        self.cfg.save()
        self._menu_fingerprint_cache = None
        if not ok:
            self._warn("Could not check for updates", message)
        elif self.updates.available:
            if self.cfg.get("notify_on_app_update", True):
                self._notify(APP_NAME, message)
            self._offer_selfupdate()
        else:
            self._notify(APP_NAME, message)
        self.refresh()

    def _offer_selfupdate(self) -> None:
        rel = self.updates.release
        fmt = self.updates.wanted_format()
        asset = self.updates.wanted_asset()
        label = dict(selfupdate.FORMATS).get(fmt, fmt)

        box = QMessageBox(QMessageBox.NoIcon, f"{APP_NAME} — update", "")
        box.setWindowIcon(icons.app_icon())
        box.setTextFormat(Qt.RichText)
        box.setIconPixmap(icons.render_pixmap(
            64, "arrow_tile", icons.ACCENT, "none", 0.0,
            icons.RenderCtx(padding=0.02)))
        body = (f"<b>{APP_NAME} {rel.version} is out.</b><br>"
                f"You are running {__version__}.<br><br>")
        if asset is not None:
            body += (f"This machine takes <b>{label}</b>, and that release has "
                     f"one: <tt>{asset.name}</tt>.<br><br>"
                     "Downloading it fetches the file with curl and then hands "
                     "it to your package manager.")
        else:
            body += ("That release has no asset for this machine, so the "
                     "one-line installer is the way in:<br><br>"
                     f"<tt>{self.updates.install_command()}</tt>")
        box.setText(body)

        get = None
        if asset is not None:
            get = box.addButton(f"Download and install {label}",
                                QMessageBox.AcceptRole)
        copy_it = box.addButton("Copy the install command", QMessageBox.ActionRole)
        page = box.addButton("Open the release page", QMessageBox.ActionRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()

        clicked = box.clickedButton()
        if get is not None and clicked is get:
            self._notify(APP_NAME, f"Downloading {asset.name}…")
            self.updates.download(asset)
        elif clicked is copy_it:
            self._copy(self.updates.install_command(), "Install command copied.")
        elif clicked is page:
            QDesktopServices.openUrl(QUrl(rel.page or self.updates.project_page))

    def _on_downloaded(self, ok: bool, path: str, message: str) -> None:
        if not ok:
            self._warn("Download failed", message)
            return
        fmt = self.updates.wanted_format()
        command, needs_root = selfupdate.install_command_for(fmt, path)
        if not command:
            self._notify(APP_NAME, f"Downloaded to {path}.")
            return
        box = QMessageBox(QMessageBox.Question, APP_NAME,
                          f"{message}\n\nInstall it now?\n\n"
                          f"{'pkexec ' if needs_root else ''}{command}",
                          QMessageBox.Yes | QMessageBox.No)
        box.setWindowIcon(icons.app_icon())
        if box.exec() != QMessageBox.Yes:
            self._notify(APP_NAME, f"Left in {path}.")
            return
        if needs_root:
            # In a terminal, so a package manager that wants to ask something
            # has somewhere to ask it.
            if not system.run_in_terminal(f"pkexec sh -c {system.shell_quote(command)}",
                                          str(self.cfg.get("terminal", ""))):
                self._warn("No terminal", self._no_terminal_text())
                return
            self._notify(APP_NAME, "Installing in the terminal window.")
        else:
            code, out, err = system.run(["sh", "-c", command], timeout=120)
            if code == 0:
                self._notify(APP_NAME, out or "Installed.")
            else:
                self._warn("Could not install", err or out)

    def _on_priv(self, ok: bool, message: str) -> None:
        if not ok and message:
            self._warn("That did not work", message)
        elif ok and message:
            self._notify(APP_NAME, message)
        self.refresh()

    # -------------------------------------------------------------- settings
    def open_settings(self) -> None:
        from .settings import SettingsDialog
        if self.settings_dialog is None:
            self.settings_dialog = SettingsDialog(
                self.cfg, self.monitor, self.priv, self.updates)
            self.settings_dialog.applied.connect(self._on_settings_applied)
        self.settings_dialog.load_from_config()
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def _on_settings_applied(self) -> None:
        self.cfg.save()
        self.apply_settings()
        self._menu_fingerprint_cache = None
        self.rebuild_menu()

    def _about(self) -> None:
        box = QMessageBox(QMessageBox.NoIcon, f"About {APP_NAME}", "")
        box.setWindowIcon(icons.app_icon())
        box.setTextFormat(Qt.RichText)
        box.setIconPixmap(icons.render_pixmap(
            72, "arrow_tile", icons.ACCENT, "none", 0.0,
            icons.RenderCtx(padding=0.02)))
        box.setText(
            f"<b>{APP_NAME}</b> {__version__}<br><br>"
            "A tray icon that watches your package manager. It says how many "
            "updates are waiting, which of them carry a security advisory and "
            "which will force a reboot, and it runs the upgrade in a terminal "
            "you can read.<br><br>"
            f"Detected here: <b>{self.monitor.backend.display}</b>. "
            "dnf, apt, pacman and zypper are all understood.<br><br>"
            "Checking is read-only and runs as you, so nothing asks for a "
            "password in the background and no daemon runs as root. The only "
            "outbound request the program ever makes is the optional check for "
            "a newer version of itself.<br><br>"
            f"<a href='{PROJECT_URL}'>{PROJECT_URL}</a><br>"
            f"<a href='{PROJECT_URL_GITHUB}'>{PROJECT_URL_GITHUB}</a>")
        box.exec()

    def _quit(self) -> None:
        self.monitor.shutdown()
        QApplication.quit()

    def _on_activated(self, reason) -> None:
        if reason != QSystemTrayIcon.Trigger:
            return
        action = str(self.cfg.get("click_action", "menu"))
        if action == "settings":
            self.open_settings()
        elif action == "check":
            self.check_now()
        elif action == "install":
            if self.monitor.pending():
                self.install_updates()
            else:
                self.check_now()
        elif action == "menu":
            self.menu.popup(self.tray.geometry().center())

    # ------------------------------------------------------- notifications
    def _notify(self, title: str, body: str) -> None:
        if not self.cfg.get("notifications_enabled", True):
            return
        self.tray.showMessage(title, body, QSystemTrayIcon.Information, 6000)

    def _on_state(self, old: str, new: str) -> None:
        if new == "reboot" and old != "reboot" and \
                self.cfg.get("notify_on_reboot", True):
            self._notify(APP_NAME, "A reboot is required to finish an update.")
        elif new == "uptodate" and old in ("updates", "security", "critical",
                                           "installing") and \
                self.cfg.get("notify_on_uptodate", False):
            self._notify(APP_NAME, "The system is up to date.")
        self.refresh()

    def _on_check_finished(self, ok: bool, message: str) -> None:
        if not ok:
            if self.cfg.get("notify_on_error", False):
                self._notify(APP_NAME, message if message != "offline"
                             else "The repositories could not be reached.")
            self.refresh()
            return

        snap = self.monitor.snapshot()
        if snap["pending"] and self.monitor.should_notify():
            if snap["critical"] and self.cfg.get("notify_on_critical", True):
                names = ", ".join(p.name for p in snap["packages"] if p.critical)
                self._notify(APP_NAME,
                             f"{message}\nKernel or driver: {names[:120]}")
            elif snap["security"] and self.cfg.get("notify_on_security", True):
                self._notify(APP_NAME, message)
            elif self.cfg.get("notify_on_updates", True):
                self._notify(APP_NAME, message)
        elif not snap["pending"]:
            self.monitor.reset_notify()
        self.refresh()

    def _warn(self, title: str, text: str) -> None:
        box = QMessageBox(QMessageBox.Warning, title, text or "Unknown error.")
        box.setWindowIcon(icons.app_icon())
        box.exec()
