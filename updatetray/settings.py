# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""The settings window: everything the tray can do, without touching a terminal."""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFontMetrics,
    QIcon,
    QPainter,
    QPalette,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__, autostart, icons, pkgman, selfupdate, system
from .config import APP_NAME, COLOR_PRESETS, DEFAULT_CRITICAL_PATTERN, STATES

PREVIEW_PX = 40
TILE_PX = 40
TILE_W = 96


class ColorButton(QPushButton):
    """A swatch that opens a colour picker."""

    changed = Signal(str)

    def __init__(self, color: str, parent=None) -> None:
        super().__init__(parent)
        self._color = color
        self.setFixedSize(46, 24)
        self.clicked.connect(self._pick)
        self._refresh()

    def color(self) -> str:
        return self._color

    def set_color(self, color: str) -> None:
        self._color = color
        self._refresh()

    def _refresh(self) -> None:
        c = QColor(self._color)
        text = "#000000" if c.lightnessF() > 0.55 else "#ffffff"
        self.setStyleSheet(
            f"background-color:{self._color}; color:{text};"
            "border:1px solid rgba(128,128,128,0.6); border-radius:4px;"
            "font-size:10px; font-family:monospace;")
        self.setText(self._color.lstrip("#").upper())

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self, "Pick a colour")
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit(self._color)


class StatePreview(QLabel):
    """One animated swatch showing exactly what the tray will look like."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(PREVIEW_PX + 6, PREVIEW_PX + 6)
        self.setAlignment(Qt.AlignCenter)
        self.style_key = "arrow_tray"
        self.color = icons.ACCENT
        self.animation = "none"
        self.ctx = icons.RenderCtx()

    def paint(self, phase: float) -> None:
        self.setPixmap(icons.render_pixmap(PREVIEW_PX, self.style_key, self.color,
                                           self.animation, phase, self.ctx))


class GalleryTile(QToolButton):
    """One clickable, live-rendered option in a gallery.

    Fixed width so the grid stays square whatever the label says, and the full
    name goes in the tooltip when it has to be elided.
    """

    def __init__(self, key: str, label: str, parent=None) -> None:
        super().__init__(parent)
        self.key = key
        self.full_label = label
        self.setCheckable(True)
        self.setAutoRaise(True)
        self.setToolTip(label)
        self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.setIconSize(QSize(TILE_PX, TILE_PX))
        self.setFixedWidth(TILE_W)
        font = self.font()
        font.setPointSizeF(max(7.0, font.pointSizeF() - 1.0))
        self.setFont(font)
        self.setText(QFontMetrics(font).elidedText(label, Qt.ElideRight, TILE_W - 8))


class Gallery(QWidget):
    """A grid of options you pick by looking at them rather than by name."""

    picked = Signal(str)

    def __init__(self, entries, columns: int, parent=None) -> None:
        super().__init__(parent)
        self.tiles: dict[str, GalleryTile] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        grid = QGridLayout(self)
        grid.setSpacing(2)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, (key, label) in enumerate(entries):
            tile = GalleryTile(key, label)
            tile.clicked.connect(lambda _c=False, k=key: self.picked.emit(k))
            self._group.addButton(tile)
            self.tiles[key] = tile
            grid.addWidget(tile, i // columns, i % columns)

    def current(self) -> str:
        for key, tile in self.tiles.items():
            if tile.isChecked():
                return key
        return next(iter(self.tiles), "")

    def set_current(self, key: str | None) -> None:
        """None leaves nothing checked.

        An exclusive QButtonGroup refuses to let its last checked button go, so
        clearing has to happen with exclusivity off - otherwise a gallery whose
        options disagree would sit there claiming they all match the first one.
        """
        self._group.setExclusive(False)
        for candidate, tile in self.tiles.items():
            tile.setChecked(candidate == key)
        self._group.setExclusive(True)

    def repaint_tiles(self, render) -> None:
        """render(key) -> QPixmap, called for every tile."""
        for key, tile in self.tiles.items():
            tile.setIcon(QIcon(render(key)))


class StateStrip(QWidget):
    """Every state at once, drawn exactly the way the tray draws it."""

    def __init__(self, dialog, parent=None) -> None:
        super().__init__(parent)
        self.dialog = dialog
        self.phase = 0.0
        self.setMinimumHeight(78)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        size = 42
        step = self.width() / max(1, len(STATES))
        font = self.font()
        font.setPointSizeF(max(6.5, font.pointSizeF() - 1.5))
        painter.setFont(font)
        metrics = QFontMetrics(font)
        for i, (key, label) in enumerate(STATES):
            pixmap = self.dialog.render_state(key, size, self.phase)
            painter.drawPixmap(int(step * i + step / 2 - size / 2), 4, pixmap)
            painter.setPen(QColor(140, 140, 140))
            painter.drawText(
                QRectF(step * i, size + 8, step, 20),
                Qt.AlignHCenter | Qt.AlignTop,
                metrics.elidedText(label, Qt.ElideRight, int(step) - 4))
        painter.end()


def _scroll(inner: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.NoFrame)
    area.setWidget(inner)
    return area


def _wrap(label: QLabel) -> QLabel:
    """Let a word-wrapped QLabel have the height it asks for.

    QLabel only reports a heightForWidth when its size policy says it has one,
    and setWordWrap() does not turn that on. Inside a QFormLayout the result is
    a label clipped to a single line - which is how a three-line hint becomes
    an empty gap and a long command loses its tail.
    """
    label.setWordWrap(True)
    policy = label.sizePolicy()
    policy.setHeightForWidth(True)
    label.setSizePolicy(policy)
    return label


def _hint(text: str) -> QLabel:
    """Explanatory small print.

    The colour is mixed from the palette rather than named: "palette(mid)" is
    all but invisible against Breeze Dark's window background, which turned
    every hint in this dialog into blank space.
    """
    lab = _wrap(QLabel(text))
    palette = lab.palette()
    colour = palette.color(QPalette.WindowText)
    colour.setAlpha(150)
    palette.setColor(QPalette.WindowText, colour)
    palette.setColor(QPalette.Text, colour)
    lab.setPalette(palette)
    return lab


class SettingsDialog(QDialog):
    applied = Signal()

    def __init__(self, cfg, monitor, priv, checker, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.monitor = monitor
        self.priv = priv
        self.updates = checker
        self.setWindowTitle(f"{APP_NAME} settings")
        self.setWindowIcon(icons.app_icon())
        self.resize(920, 760)

        self._phase = 0.0
        self._previews: dict[str, StatePreview] = {}
        self._color_buttons: dict[str, ColorButton] = {}
        self._anim_combos: dict[str, QComboBox] = {}

        self.strip = StateStrip(self)
        self.tabs = tabs = QTabWidget(self)
        tabs.addTab(self._build_appearance(), "Appearance")
        tabs.addTab(self._build_states(), "States")
        tabs.addTab(self._build_packages(), "Packages")
        tabs.addTab(self._build_behaviour(), "Behaviour")
        tabs.addTab(self._build_selfupdate(), "This app")
        tabs.addTab(self._build_system(), "System")
        tabs.currentChanged.connect(lambda _i: self._refresh_live())

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Apply |
            QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Apply).clicked.connect(self._apply)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self._restore)

        root = QVBoxLayout(self)
        root.addWidget(self.strip)
        root.addWidget(tabs)
        root.addWidget(buttons)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._animate)
        self._timer.start(50)

        self._live = QTimer(self)
        self._live.timeout.connect(self._refresh_live)
        self._live.start(2500)

        monitor.changed.connect(self._refresh_live)
        self.updates.checked.connect(self._on_selfupdate_checked)
        self.load_from_config()

    # ------------------------------------------------------------ appearance
    def _build_appearance(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)

        picker = QGroupBox("Icon")
        pick_lay = QVBoxLayout(picker)
        self.style_gallery = Gallery(icons.ICON_STYLES, columns=8)
        self.style_gallery.picked.connect(lambda _k: self._sync_previews())
        pick_lay.addWidget(self.style_gallery)
        pick_lay.addWidget(_hint(
            f"{len(icons.ICON_STYLES)} shapes, drawn by the same painter the "
            "tray uses, at the colour of the <i>Updates available</i> state. "
            "Click one."))
        lay.addWidget(picker)

        motion = QGroupBox("Motion")
        motion_lay = QVBoxLayout(motion)
        self.anim_gallery = Gallery(icons.ANIMATIONS, columns=8)
        self.anim_gallery.picked.connect(self._pick_animation_for_all)
        motion_lay.addWidget(self.anim_gallery)
        motion_lay.addWidget(_hint(
            f"{len(icons.ANIMATIONS)} of them, moving right now, in the shape "
            "you picked. Clicking one gives it to <b>every</b> state — the "
            "States tab sets them one by one, which is where a different "
            "animation per state is worth it."))
        lay.addWidget(motion)

        shape = QGroupBox("Shape and size")
        form = QFormLayout(shape)

        self.thickness = QDoubleSpinBox()
        self.thickness.setRange(0.4, 2.5)
        self.thickness.setSingleStep(0.05)
        self.thickness.valueChanged.connect(self._sync_previews)
        form.addRow("Stroke weight", self.thickness)

        self.padding = QDoubleSpinBox()
        self.padding.setRange(0.0, 0.30)
        self.padding.setSingleStep(0.01)
        self.padding.valueChanged.connect(self._sync_previews)
        form.addRow("Inner margin", self.padding)

        self.scale = QDoubleSpinBox()
        self.scale.setRange(0.6, 1.6)
        self.scale.setSingleStep(0.02)
        self.scale.valueChanged.connect(self._sync_previews)
        form.addRow("Fill of the tray cell", self.scale)
        form.addRow(_hint(
            "The panel decides how many pixels the icon gets; these three "
            "decide what happens inside them. Raise the fill to make the icon "
            "look bigger without changing the panel."))

        self.state_dot = QCheckBox(
            "Corner dot for the state when the icon keeps its own colours")
        self.state_dot.toggled.connect(self._sync_previews)
        form.addRow("", self.state_dot)
        lay.addWidget(shape)

        colour = QGroupBox("Colour")
        cform = QFormLayout(colour)
        self.monochrome = QCheckBox("Use one colour for every state")
        self.monochrome.toggled.connect(self._sync_previews)
        cform.addRow("", self.monochrome)
        self.mono_color = ColorButton("#c9d1d9")
        self.mono_color.changed.connect(lambda _c: self._sync_previews())
        cform.addRow("That colour", self.mono_color)
        cform.addRow(_hint(
            "With one colour the shape and the badge still change, so the icon "
            "keeps working on a panel where a colourful tray would look wrong."))
        lay.addWidget(colour)

        badge = QGroupBox("Count badge")
        bform = QFormLayout(badge)
        self.show_badge = QCheckBox("Show the number of updates on the icon")
        self.show_badge.toggled.connect(self._sync_previews)
        bform.addRow("", self.show_badge)

        self.badge_source = QComboBox()
        self.badge_source.addItem("All pending packages", "pending")
        self.badge_source.addItem("Only the security ones", "security")
        self.badge_source.addItem("Only kernel and drivers", "critical")
        self.badge_source.currentIndexChanged.connect(self._sync_previews)
        bform.addRow("Count", self.badge_source)

        self.badge_style = QComboBox()
        for key, label in icons.BADGE_STYLES:
            self.badge_style.addItem(label, key)
        self.badge_style.currentIndexChanged.connect(self._sync_previews)
        bform.addRow("Badge shape", self.badge_style)

        self.badge_position = QComboBox()
        for key, label in icons.BADGE_POSITIONS:
            self.badge_position.addItem(label, key)
        self.badge_position.currentIndexChanged.connect(self._sync_previews)
        bform.addRow("Corner", self.badge_position)

        self.badge_when_zero = QCheckBox("Show it when the count is zero")
        self.badge_when_zero.toggled.connect(self._sync_previews)
        bform.addRow("", self.badge_when_zero)

        self.badge_color = ColorButton("#0d1117")
        self.badge_color.changed.connect(lambda _c: self._sync_previews())
        bform.addRow("Badge background", self.badge_color)
        self.badge_text_color = ColorButton("#ffffff")
        self.badge_text_color.changed.connect(lambda _c: self._sync_previews())
        bform.addRow("Badge text", self.badge_text_color)
        lay.addWidget(badge)

        speed = QGroupBox("Playback")
        mform = QFormLayout(speed)
        self.anim_speed = QDoubleSpinBox()
        self.anim_speed.setRange(0.25, 3.0)
        self.anim_speed.setSingleStep(0.05)
        mform.addRow("Animation speed", self.anim_speed)
        self.anim_fps = QSpinBox()
        self.anim_fps.setRange(5, 60)
        self.anim_fps.setSuffix(" fps")
        mform.addRow("Redraw rate", self.anim_fps)
        mform.addRow(_hint(
            "Every redraw repaints the icon at six sizes. 20 fps is smooth and "
            "costs almost nothing; 60 is there if you want it.<br><br>"
            "To keep a state still, give it the <i>None</i> animation on the "
            "States tab — that stops the timer altogether. By default the two "
            "resting states, <i>Up to date</i> and <i>Not checked yet</i>, are "
            "already set that way."))
        lay.addWidget(speed)

        lay.addStretch(1)
        return _scroll(page)

    # ---------------------------------------------------------------- states
    def _build_states(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(_hint(
            "A colour and an animation for every state the icon can be in. "
            "The swatch beside each row is the real renderer, at tray size. "
            "The strip at the top of this window shows all of them at once."))

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Colour preset"))
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("(keep my colours)", "")
        for name in COLOR_PRESETS:
            self.preset_combo.addItem(name, name)
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)
        preset_row.addWidget(self.preset_combo, 1)

        preset_row.addWidget(QLabel("Set every animation to"))
        self.bulk_anim = QComboBox()
        self.bulk_anim.addItem("(leave them alone)", "")
        for key, label in icons.ANIMATIONS:
            self.bulk_anim.addItem(label, key)
        self.bulk_anim.currentIndexChanged.connect(self._bulk_animation)
        preset_row.addWidget(self.bulk_anim, 1)
        lay.addLayout(preset_row)

        grid_box = QGroupBox("Per state")
        grid = QGridLayout(grid_box)
        grid.addWidget(QLabel("<b>State</b>"), 0, 0)
        grid.addWidget(QLabel("<b>Colour</b>"), 0, 1)
        grid.addWidget(QLabel("<b>Animation</b>"), 0, 2)
        grid.addWidget(QLabel("<b>Preview</b>"), 0, 3)
        for row, (key, label) in enumerate(STATES, start=1):
            name = QLabel(label)
            name.setToolTip(STATE_HELP.get(key, ""))
            grid.addWidget(name, row, 0)

            btn = ColorButton(self.cfg.color_for(key))
            btn.changed.connect(lambda _c, k=key: self._sync_previews())
            self._color_buttons[key] = btn
            grid.addWidget(btn, row, 1)

            combo = QComboBox()
            for akey, alabel in icons.ANIMATIONS:
                combo.addItem(alabel, akey)
            combo.currentIndexChanged.connect(lambda _i: self._sync_previews())
            self._anim_combos[key] = combo
            grid.addWidget(combo, row, 2)

            prev = StatePreview()
            prev.setToolTip(STATE_HELP.get(key, ""))
            self._previews[key] = prev
            grid.addWidget(prev, row, 3)
        grid.setColumnStretch(2, 1)
        lay.addWidget(grid_box)
        lay.addWidget(_hint(
            "When more than one is true at once the most urgent wins, in this "
            "order: installing, checking, failed, unreachable, reboot needed, "
            "kernel or driver, security, plain updates, a new version of this "
            "app, up to date."))
        lay.addStretch(1)
        return _scroll(page)

    def _bulk_animation(self) -> None:
        key = self.bulk_anim.currentData()
        if not key:
            return
        for combo in self._anim_combos.values():
            _set_data(combo, key)
        self.bulk_anim.blockSignals(True)
        self.bulk_anim.setCurrentIndex(0)
        self.bulk_anim.blockSignals(False)
        self._sync_previews()

    def _apply_preset(self, _index: int) -> None:
        name = self.preset_combo.currentData()
        if not name:
            return
        for key, value in COLOR_PRESETS[name].items():
            if key in self._color_buttons:
                self._color_buttons[key].set_color(value)
        self._sync_previews()

    # -------------------------------------------------------------- packages
    def _build_packages(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)

        top = QHBoxLayout()
        self.lbl_summary = QLabel("-")
        self.lbl_summary.setStyleSheet("font-weight: bold;")
        top.addWidget(self.lbl_summary, 1)
        self.btn_check = QPushButton("Check now")
        self.btn_check.clicked.connect(self._do_check)
        top.addWidget(self.btn_check)
        self.btn_install = QPushButton("Install updates…")
        self.btn_install.clicked.connect(self._do_install)
        top.addWidget(self.btn_install)
        self.btn_download = QPushButton("Download only")
        self.btn_download.clicked.connect(self._do_download)
        top.addWidget(self.btn_download)
        lay.addLayout(top)

        self.pkg_table = QTableWidget(0, 5)
        self.pkg_table.setHorizontalHeaderLabels(
            ["Package", "Installed", "Available", "Repository", "Flags"])
        _tidy_table(self.pkg_table)
        lay.addWidget(self.pkg_table, 1)

        row = QHBoxLayout()
        copy_btn = QPushButton("Copy the list")
        copy_btn.clicked.connect(self._copy_packages)
        row.addWidget(copy_btn)
        row.addStretch(1)
        lay.addLayout(row)

        rules = QGroupBox("What counts as important")
        rform = QFormLayout(rules)
        self.critical_pattern = QLineEdit()
        self.critical_pattern.setToolTip(
            "A regular expression matched against the package name.")
        rform.addRow("Kernel and driver names", self.critical_pattern)
        reset_row = QHBoxLayout()
        reset_btn = QPushButton("Back to the default pattern")
        reset_btn.clicked.connect(
            lambda: self.critical_pattern.setText(DEFAULT_CRITICAL_PATTERN))
        reset_row.addWidget(reset_btn)
        reset_row.addStretch(1)
        rform.addRow("", reset_row)
        rform.addRow(_hint(
            "Anything matching this is called out separately, because it is "
            "what decides whether a reboot is coming. Rawhide takes a new "
            "kernel most days, and a new kernel means the out-of-tree NVIDIA "
            "module has to be rebuilt before the machine comes back."))

        self.ignore_pattern = QLineEdit()
        self.ignore_pattern.setPlaceholderText("e.g. ^(google-chrome|steam)")
        rform.addRow("Packages to ignore", self.ignore_pattern)
        rform.addRow(_hint(
            "Left out of the count and the list entirely. An invalid "
            "expression is ignored rather than obeyed, so a typo here cannot "
            "hide every update."))

        self.package_limit = QSpinBox()
        self.package_limit.setRange(1, 200)
        rform.addRow("Packages listed in the tray menu", self.package_limit)
        lay.addWidget(rules)
        return page

    def _do_check(self) -> None:
        if not self.monitor.check(manual=True):
            self._warn("Busy", "A check is already running.")
        self._refresh_live()

    def _do_install(self) -> None:
        if not self.monitor.pending():
            self._warn("Nothing to do", "There are no updates waiting.")
            return
        if not self.monitor.install():
            self._warn("No terminal",
                       "The upgrade runs in a terminal window so you can watch "
                       "it and stop it, and no terminal emulator was found.")

    def _do_download(self) -> None:
        if not self.monitor.download():
            self._warn("No terminal", "No terminal emulator was found.")

    def _copy_packages(self) -> None:
        lines = [p.label for p in sorted(self.monitor.pending(), key=lambda x: x.name)]
        QApplication.clipboard().setText("\n".join(lines))

    # ------------------------------------------------------------- behaviour
    def _build_behaviour(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)

        checking = QGroupBox("Checking")
        cform = QFormLayout(checking)
        self.check_interval = QSpinBox()
        self.check_interval.setRange(1, 1440)
        self.check_interval.setSuffix(" min")
        cform.addRow("Check every", self.check_interval)
        self.check_on_start = QCheckBox("Check once shortly after starting")
        cform.addRow("", self.check_on_start)
        self.check_delay = QSpinBox()
        self.check_delay.setRange(0, 600)
        self.check_delay.setSuffix(" s")
        cform.addRow("Wait this long first", self.check_delay)
        cform.addRow(_hint(
            "At login the network is often not up yet, and a check that runs "
            "into that reports the repositories as unreachable. The delay is "
            "there so the first answer is a real one."))
        self.refresh_metadata = QCheckBox(
            "Refresh the repository metadata on every check")
        self.refresh_metadata.setToolTip(
            "Accurate but slower, and it downloads a few megabytes each time.")
        cform.addRow("", self.refresh_metadata)
        lay.addWidget(checking)

        tray_box = QGroupBox("The tray icon")
        form = QFormLayout(tray_box)
        self.tray_autostart = QCheckBox("Start this tray when I log in")
        self.tray_autostart.setToolTip(
            "Writes a desktop entry into ~/.config/autostart. The same switch "
            "is in the tray menu.")
        form.addRow("", self.tray_autostart)
        self.click_action = QComboBox()
        self.click_action.addItem("Open the menu", "menu")
        self.click_action.addItem("Open settings", "settings")
        self.click_action.addItem("Check now", "check")
        self.click_action.addItem("Install updates", "install")
        self.click_action.addItem("Do nothing", "nothing")
        form.addRow("Left click", self.click_action)
        self.tooltip_details = QCheckBox("Put the whole status in the tooltip")
        form.addRow("", self.tooltip_details)
        self.hide_when_uptodate = QCheckBox(
            "Hide the icon while the system is up to date")
        self.hide_when_uptodate.setToolTip(
            "It comes back the moment something is waiting.")
        form.addRow("", self.hide_when_uptodate)
        lay.addWidget(tray_box)

        upgrade = QGroupBox("Installing")
        uform = QFormLayout(upgrade)
        self.confirm_install = QCheckBox("Ask before starting an upgrade")
        uform.addRow("", self.confirm_install)
        self.assume_yes = QCheckBox("Answer yes to the package manager's prompts")
        self.assume_yes.setToolTip("Adds -y, or --noconfirm on pacman.")
        uform.addRow("", self.assume_yes)
        self.terminal = QComboBox()
        self.terminal.addItem("(whatever is installed)", "")
        for name, _argv in system.available_terminals():
            self.terminal.addItem(name, name)
        uform.addRow("Terminal to use", self.terminal)
        self.upgrade_extra = QLineEdit()
        self.upgrade_extra.setPlaceholderText("e.g. --exclude=kernel*")
        uform.addRow("Extra arguments", self.upgrade_extra)
        self.lbl_upgrade_cmd = QLabel("-")
        _wrap(self.lbl_upgrade_cmd)
        self.lbl_upgrade_cmd.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_upgrade_cmd.setStyleSheet("font-family: monospace;")
        uform.addRow(QLabel("Which runs:"))
        uform.addRow(self.lbl_upgrade_cmd)
        self.assume_yes.toggled.connect(self._sync_upgrade_command)
        self.upgrade_extra.textChanged.connect(self._sync_upgrade_command)
        uform.addRow(_hint(
            "It opens in a terminal, under pkexec, and nothing else in this "
            "program ever runs as root. Watching the upgrade is the point: a "
            "tray icon that silently replaced your kernel would be worse, not "
            "better."))
        lay.addWidget(upgrade)

        notif = QGroupBox("Notifications")
        nform = QVBoxLayout(notif)
        self.notifications_enabled = QCheckBox("Show notifications at all")
        self.notifications_enabled.toggled.connect(self._sync_notif_enabled)
        nform.addWidget(self.notifications_enabled)
        self.notify_on_updates = QCheckBox("Updates are waiting")
        nform.addWidget(self.notify_on_updates)
        self.notify_on_security = QCheckBox("One of them has a security advisory")
        nform.addWidget(self.notify_on_security)
        self.notify_on_critical = QCheckBox("A kernel or driver update is among them")
        nform.addWidget(self.notify_on_critical)
        self.notify_on_reboot = QCheckBox("A reboot is required")
        nform.addWidget(self.notify_on_reboot)
        self.notify_on_uptodate = QCheckBox("The system became up to date")
        nform.addWidget(self.notify_on_uptodate)
        self.notify_on_error = QCheckBox("A check failed")
        nform.addWidget(self.notify_on_error)
        self.notify_on_app_update = QCheckBox(f"A new {APP_NAME} was released")
        nform.addWidget(self.notify_on_app_update)

        thr = QFormLayout()
        self.notify_threshold = QSpinBox()
        self.notify_threshold.setRange(1, 500)
        thr.addRow("Stay quiet below", self.notify_threshold)
        self.renotify_hours = QSpinBox()
        self.renotify_hours.setRange(0, 168)
        self.renotify_hours.setSuffix(" h")
        self.renotify_hours.setSpecialValueText("only when the count goes up")
        thr.addRow("Say it again after", self.renotify_hours)
        nform.addLayout(thr)
        nform.addWidget(_hint(
            "By default a notification happens when the number of waiting "
            "packages goes <i>up</i>, not on every check — otherwise a check "
            "every half hour would say the same thing all day."))
        lay.addWidget(notif)

        lay.addStretch(1)
        return _scroll(page)

    def _sync_notif_enabled(self) -> None:
        on = self.notifications_enabled.isChecked()
        for box in (self.notify_on_updates, self.notify_on_security,
                    self.notify_on_critical, self.notify_on_reboot,
                    self.notify_on_uptodate, self.notify_on_error,
                    self.notify_on_app_update, self.notify_threshold,
                    self.renotify_hours):
            box.setEnabled(on)

    def _sync_upgrade_command(self) -> None:
        command = self.monitor.backend.upgrade_command(
            self.assume_yes.isChecked(), self.upgrade_extra.text().strip())
        self.lbl_upgrade_cmd.setText(
            pkgman.privileged_shell(command) if command else "-")

    # ------------------------------------------------------- this app itself
    def _build_selfupdate(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)

        cur = QGroupBox("This application")
        cform = QFormLayout(cur)
        cform.addRow("Installed version", QLabel(f"<b>{__version__}</b>"))
        self.lbl_native = QLabel("-")
        cform.addRow("This machine takes", self.lbl_native)
        self.lbl_update = QLabel("Not checked.")
        _wrap(self.lbl_update)
        cform.addRow("Latest release", self.lbl_update)
        lay.addWidget(cur)

        src = QGroupBox("Where to look")
        sform = QFormLayout(src)
        self.selfupdate_source = QComboBox()
        for key, label, url in selfupdate.SOURCES:
            self.selfupdate_source.addItem(f"{label}  —  {url}", key)
        self.selfupdate_source.currentIndexChanged.connect(self._sync_selfupdate_ui)
        sform.addRow("Source", self.selfupdate_source)

        self.selfupdate_check = QComboBox()
        self.selfupdate_check.addItem("Never — only when I ask", "never")
        self.selfupdate_check.addItem("Once, shortly after starting", "startup")
        self.selfupdate_check.addItem("At most once a day", "daily")
        self.selfupdate_check.addItem("At most once a week", "weekly")
        sform.addRow("Check", self.selfupdate_check)

        self.selfupdate_format = QComboBox()
        for key, label in selfupdate.FORMATS:
            self.selfupdate_format.addItem(label, key)
        self.selfupdate_format.currentIndexChanged.connect(self._sync_selfupdate_ui)
        sform.addRow("Package to fetch", self.selfupdate_format)

        self.selfupdate_prerelease = QCheckBox(
            "Include pre-releases (GitHub only)")
        sform.addRow("", self.selfupdate_prerelease)
        lay.addWidget(src)

        act = QGroupBox("Now")
        aform = QVBoxLayout(act)
        row = QHBoxLayout()
        self.btn_check_update = QPushButton("Check for updates")
        self.btn_check_update.clicked.connect(self._check_updates)
        row.addWidget(self.btn_check_update)
        self.btn_get_update = QPushButton("Download and install")
        self.btn_get_update.clicked.connect(self._get_update)
        self.btn_get_update.setEnabled(False)
        row.addWidget(self.btn_get_update)
        self.btn_copy_install = QPushButton("Copy the install command")
        self.btn_copy_install.clicked.connect(self._copy_install_command)
        row.addWidget(self.btn_copy_install)
        self.btn_open_release = QPushButton("Open the release page")
        self.btn_open_release.clicked.connect(self._open_release)
        row.addWidget(self.btn_open_release)
        row.addStretch(1)
        aform.addLayout(row)

        self.lbl_install_cmd = QLabel("-")
        _wrap(self.lbl_install_cmd)
        self.lbl_install_cmd.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_install_cmd.setStyleSheet("font-family: monospace;")
        aform.addWidget(self.lbl_install_cmd)

        self.lbl_assets = QLabel("-")
        _wrap(self.lbl_assets)
        aform.addWidget(self.lbl_assets)
        lay.addWidget(act)

        notes = QGroupBox("Release notes")
        nlay = QVBoxLayout(notes)
        self.release_notes = QPlainTextEdit()
        self.release_notes.setReadOnly(True)
        self.release_notes.setPlaceholderText(
            "They appear here after a check.")
        nlay.addWidget(self.release_notes)
        lay.addWidget(notes, 1)

        lay.addWidget(_hint(
            "The check is one unauthenticated GET with curl against a public "
            "releases endpoint. Nothing about this machine, its packages or "
            "its repositories goes with it, and with <i>Never</i> chosen above "
            "the program makes no outbound request at all.<br><br>"
            "Downloading fetches the asset for your packaging format — .rpm, "
            ".deb, .pkg.tar.zst or .AppImage — with curl, and then hands it to "
            "your package manager in a terminal. The AppImage installs into "
            "~/.local/bin and needs no password."))
        return _scroll(page)

    def _sync_selfupdate_ui(self) -> None:
        self.updates.cfg["selfupdate_source"] = self.selfupdate_source.currentData()
        self.updates.cfg["selfupdate_format"] = self.selfupdate_format.currentData()
        self.lbl_install_cmd.setText(self.updates.install_command())
        fmt = selfupdate.resolve_format(self.selfupdate_format.currentData() or "auto")
        native = selfupdate.native_format()
        label = dict(selfupdate.FORMATS).get(native, native)
        self.lbl_native.setText(
            f"{label}   ({system.distro().get('PRETTY_NAME', 'unknown system')})")
        self.selfupdate_prerelease.setEnabled(
            self.selfupdate_source.currentData() == "github")
        asset = self.updates.release.asset_for(fmt)
        if self.updates.release.version:
            names = ", ".join(a.name for a in self.updates.release.assets) or "none"
            self.lbl_assets.setText(f"Assets in that release: {names}")
        self.btn_get_update.setEnabled(asset is not None and self.updates.available)

    def _check_updates(self) -> None:
        if not self.updates.check():
            return
        self.btn_check_update.setEnabled(False)
        self.btn_check_update.setText("Checking…")

    def _on_selfupdate_checked(self, ok: bool, message: str) -> None:
        self.btn_check_update.setEnabled(True)
        self.btn_check_update.setText("Check for updates")
        self.lbl_update.setText(message)
        self.lbl_update.setStyleSheet(
            "font-weight: bold;" if ok and self.updates.available else "")
        if ok and self.updates.release.notes:
            self.release_notes.setPlainText(self.updates.release.notes)
        self._sync_selfupdate_ui()

    def _get_update(self) -> None:
        if not self.updates.download():
            return
        self.btn_get_update.setEnabled(False)
        self.btn_get_update.setText("Downloading…")
        QTimer.singleShot(2000, self._restore_get_button)

    def _restore_get_button(self) -> None:
        if not self.updates.downloading:
            self.btn_get_update.setText("Download and install")
            self._sync_selfupdate_ui()
        else:
            QTimer.singleShot(2000, self._restore_get_button)

    def _copy_install_command(self) -> None:
        QApplication.clipboard().setText(self.updates.install_command())

    def _open_release(self) -> None:
        page = self.updates.release.page or self.updates.project_page
        QDesktopServices.openUrl(_url(page))

    # ---------------------------------------------------------------- system
    def _build_system(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)

        machine = QGroupBox("This machine")
        mform = QFormLayout(machine)
        self.lbl_distro = QLabel("-")
        mform.addRow("Distribution", self.lbl_distro)
        self.lbl_kernel = QLabel("-")
        mform.addRow("Running kernel", self.lbl_kernel)
        self.lbl_manager = QLabel("-")
        mform.addRow("Package manager", self.lbl_manager)
        self.lbl_manager_note = QLabel("")
        _wrap(self.lbl_manager_note)
        self.lbl_manager_note.setStyleSheet("color: palette(mid);")
        mform.addRow("", self.lbl_manager_note)
        self.lbl_reboot = QLabel("-")
        mform.addRow("Reboot", self.lbl_reboot)
        self.lbl_last = QLabel("-")
        mform.addRow("Last check", self.lbl_last)
        lay.addWidget(machine)

        auto = QGroupBox("The distribution's own automatic updates")
        aform = QFormLayout(auto)
        self.lbl_timer = QLabel("-")
        _wrap(self.lbl_timer)
        aform.addRow(self.lbl_timer)
        arow = QHBoxLayout()
        self.btn_timer_on = QPushButton("Enable and start it")
        self.btn_timer_on.clicked.connect(lambda: self._timer_unit(True))
        arow.addWidget(self.btn_timer_on)
        self.btn_timer_off = QPushButton("Stop and disable it")
        self.btn_timer_off.clicked.connect(lambda: self._timer_unit(False))
        arow.addWidget(self.btn_timer_off)
        arow.addStretch(1)
        aform.addRow("", arow)
        aform.addRow(_hint(
            "This is your distribution's own unattended updater — "
            "dnf-automatic on Fedora, unattended-upgrades on Debian and "
            "Ubuntu — not part of this program. It is shown here because it is "
            "the thing that quietly changes the answer this tray gives. Each "
            "button asks for a password once, through polkit."))
        lay.addWidget(auto)

        curl = QGroupBox("curl")
        clay = QVBoxLayout(curl)
        self.lbl_curl = QLabel("-")
        _wrap(self.lbl_curl)
        clay.addWidget(self.lbl_curl)
        clay.addWidget(_hint(
            "Used for one thing only: asking the project's releases endpoint "
            "whether a newer version of this tray exists, and fetching it if "
            "you say so."))
        lay.addWidget(curl)

        lay.addStretch(1)
        return _scroll(page)

    def _timer_unit(self, enable: bool) -> None:
        unit = _auto_update_unit()
        if not unit:
            self._warn("Nothing to drive",
                       "No automatic-update timer from a supported "
                       "distribution is installed here.")
            return
        args = (["systemctl", "enable", "--now", unit] if enable
                else ["systemctl", "disable", "--now", unit])
        if not self.priv.run(args):
            self._warn("One at a time",
                       "A password prompt for the last action is still open.")
        QTimer.singleShot(2500, self._refresh_live)

    # ------------------------------------------------------------ load/save
    def load_from_config(self) -> None:
        cfg = self.cfg
        self.style_gallery.set_current(str(cfg.get("icon_style")))
        self.thickness.setValue(float(cfg.get("icon_thickness", 1.0)))
        self.padding.setValue(float(cfg.get("icon_padding", 0.04)))
        self.scale.setValue(float(cfg.get("icon_scale", 1.12)))
        self.state_dot.setChecked(bool(cfg.get("state_dot", True)))
        self.monochrome.setChecked(bool(cfg.get("monochrome", False)))
        self.mono_color.set_color(str(cfg.get("monochrome_color", "#c9d1d9")))

        self.show_badge.setChecked(bool(cfg.get("show_badge", True)))
        _set_data(self.badge_source, cfg.get("badge_source"))
        _set_data(self.badge_style, cfg.get("badge_style"))
        _set_data(self.badge_position, cfg.get("badge_position"))
        self.badge_when_zero.setChecked(bool(cfg.get("badge_when_zero", False)))
        self.badge_color.set_color(str(cfg.get("badge_color", "#0d1117")))
        self.badge_text_color.set_color(str(cfg.get("badge_text_color", "#ffffff")))

        self.anim_speed.setValue(float(cfg.get("animation_speed", 1.0)))
        self.anim_fps.setValue(int(cfg.get("animation_fps", 20)))

        for key, _ in STATES:
            self._color_buttons[key].set_color(cfg.color_for(key))
            _set_data(self._anim_combos[key], cfg.animation_for(key))
        self._sync_anim_gallery()

        self.critical_pattern.setText(str(cfg.get("critical_pattern", "")))
        self.ignore_pattern.setText(str(cfg.get("ignore_pattern", "")))
        self.package_limit.setValue(int(cfg.get("package_limit", 20)))

        self.check_interval.setValue(int(cfg.get("check_interval_min", 30)))
        self.check_on_start.setChecked(bool(cfg.get("check_on_start", True)))
        self.check_delay.setValue(int(cfg.get("check_delay_s", 20)))
        self.refresh_metadata.setChecked(bool(cfg.get("refresh_metadata", True)))

        _set_data(self.click_action, cfg.get("click_action"))
        self.tooltip_details.setChecked(bool(cfg.get("tooltip_details", True)))
        self.hide_when_uptodate.setChecked(bool(cfg.get("hide_when_uptodate", False)))
        self.tray_autostart.setChecked(autostart.is_enabled())

        self.confirm_install.setChecked(bool(cfg.get("confirm_install", True)))
        self.assume_yes.setChecked(bool(cfg.get("upgrade_assume_yes", True)))
        _set_data(self.terminal, cfg.get("terminal"))
        self.upgrade_extra.setText(str(cfg.get("upgrade_extra_args", "")))
        self._sync_upgrade_command()

        self.notifications_enabled.setChecked(bool(cfg.get("notifications_enabled", True)))
        self.notify_on_updates.setChecked(bool(cfg.get("notify_on_updates", True)))
        self.notify_on_security.setChecked(bool(cfg.get("notify_on_security", True)))
        self.notify_on_critical.setChecked(bool(cfg.get("notify_on_critical", True)))
        self.notify_on_reboot.setChecked(bool(cfg.get("notify_on_reboot", True)))
        self.notify_on_uptodate.setChecked(bool(cfg.get("notify_on_uptodate", False)))
        self.notify_on_error.setChecked(bool(cfg.get("notify_on_error", False)))
        self.notify_on_app_update.setChecked(bool(cfg.get("notify_on_app_update", True)))
        self.notify_threshold.setValue(int(cfg.get("notify_threshold", 1)))
        self.renotify_hours.setValue(int(cfg.get("renotify_hours", 0)))
        self._sync_notif_enabled()

        _set_data(self.selfupdate_source, cfg.get("selfupdate_source"))
        _set_data(self.selfupdate_check, cfg.get("selfupdate_check"))
        _set_data(self.selfupdate_format, cfg.get("selfupdate_format"))
        self.selfupdate_prerelease.setChecked(
            bool(cfg.get("selfupdate_prerelease", False)))
        self._sync_selfupdate_ui()

        self._sync_previews()
        self._refresh_live()

    def _collect(self) -> dict:
        colors = {k: b.color() for k, b in self._color_buttons.items()}
        anims = {k: c.currentData() for k, c in self._anim_combos.items()}
        return {
            "icon_style": self.style_gallery.current(),
            "icon_thickness": self.thickness.value(),
            "icon_padding": self.padding.value(),
            "icon_scale": self.scale.value(),
            "state_dot": self.state_dot.isChecked(),
            "monochrome": self.monochrome.isChecked(),
            "monochrome_color": self.mono_color.color(),
            "colors": colors,
            "animations": anims,
            "animation_speed": self.anim_speed.value(),
            "animation_fps": self.anim_fps.value(),

            "show_badge": self.show_badge.isChecked(),
            "badge_source": self.badge_source.currentData(),
            "badge_style": self.badge_style.currentData(),
            "badge_position": self.badge_position.currentData(),
            "badge_when_zero": self.badge_when_zero.isChecked(),
            "badge_color": self.badge_color.color(),
            "badge_text_color": self.badge_text_color.color(),

            "critical_pattern": self.critical_pattern.text().strip(),
            "ignore_pattern": self.ignore_pattern.text().strip(),
            "package_limit": self.package_limit.value(),

            "check_interval_min": self.check_interval.value(),
            "check_on_start": self.check_on_start.isChecked(),
            "check_delay_s": self.check_delay.value(),
            "refresh_metadata": self.refresh_metadata.isChecked(),

            "click_action": self.click_action.currentData(),
            "tooltip_details": self.tooltip_details.isChecked(),
            "hide_when_uptodate": self.hide_when_uptodate.isChecked(),
            "confirm_install": self.confirm_install.isChecked(),
            "upgrade_assume_yes": self.assume_yes.isChecked(),
            "terminal": self.terminal.currentData() or "",
            "upgrade_extra_args": self.upgrade_extra.text().strip(),

            "notifications_enabled": self.notifications_enabled.isChecked(),
            "notify_on_updates": self.notify_on_updates.isChecked(),
            "notify_on_security": self.notify_on_security.isChecked(),
            "notify_on_critical": self.notify_on_critical.isChecked(),
            "notify_on_reboot": self.notify_on_reboot.isChecked(),
            "notify_on_uptodate": self.notify_on_uptodate.isChecked(),
            "notify_on_error": self.notify_on_error.isChecked(),
            "notify_on_app_update": self.notify_on_app_update.isChecked(),
            "notify_threshold": self.notify_threshold.value(),
            "renotify_hours": self.renotify_hours.value(),

            "selfupdate_source": self.selfupdate_source.currentData(),
            "selfupdate_check": self.selfupdate_check.currentData(),
            "selfupdate_format": self.selfupdate_format.currentData(),
            "selfupdate_prerelease": self.selfupdate_prerelease.isChecked(),
        }

    def _apply(self) -> bool:
        self.cfg.update(self._collect())
        if not autostart.set_enabled(self.tray_autostart.isChecked()):
            self._warn("Autostart", "Could not write the autostart entry.")
        self.applied.emit()
        return True

    def _ok(self) -> None:
        if self._apply():
            self.accept()

    def _restore(self) -> None:
        if QMessageBox.question(self, APP_NAME,
                                "Put every setting back to its default?") \
                != QMessageBox.Yes:
            return
        self.cfg.reset()
        self.load_from_config()
        self.applied.emit()

    # -------------------------------------------------------------- live view
    def _refresh_live(self) -> None:
        if not self.isVisible():
            return
        snap = self.monitor.snapshot()

        # -- packages tab
        if snap["busy"]:
            summary = "Checking…"
        elif snap["last_error"] == "offline":
            summary = "The repositories could not be reached."
        elif snap["last_error"]:
            summary = snap["last_error"]
        elif not snap["last_check"]:
            summary = "Not checked yet."
        elif snap["pending"] == 0:
            summary = "The system is up to date."
        else:
            bits = [f"{snap['pending']} update"
                    f"{'s' if snap['pending'] != 1 else ''}"]
            if snap["security"]:
                bits.append(f"{snap['security']} security")
            if snap["critical"]:
                bits.append(f"{snap['critical']} kernel/driver")
            summary = "  ·  ".join(bits)
        self.lbl_summary.setText(summary)
        self.btn_check.setEnabled(not snap["busy"])
        self.btn_install.setEnabled(bool(snap["pending"]) and not snap["installing"])
        self.btn_download.setEnabled(bool(snap["pending"]) and not snap["installing"])
        self._fill_packages(snap)

        # -- system tab
        info = system.distro()
        self.lbl_distro.setText(info.get("PRETTY_NAME") or info.get("NAME") or "unknown")
        self.lbl_kernel.setText(system.kernel_release())
        version = self.monitor.backend.version()
        self.lbl_manager.setText(
            f"{snap['backend_display']}" + (f"  ({version})" if version else ""))
        self.lbl_manager_note.setText(snap["backend_note"])
        self.lbl_manager_note.setVisible(bool(snap["backend_note"]))
        self.lbl_reboot.setText(
            "required — a core package was replaced since boot" if snap["reboot"]
            else "not required")
        if snap["last_check"]:
            self.lbl_last.setText(
                time.strftime("%H:%M:%S", time.localtime(snap["last_check"]))
                + (f"   ·   next at "
                   + time.strftime("%H:%M", time.localtime(snap["next_check"]))
                   if snap["next_check"] else ""))
        else:
            self.lbl_last.setText("never")

        unit = _auto_update_unit()
        if not unit:
            self.lbl_timer.setText("No supported automatic-update timer is installed.")
            self.btn_timer_on.setEnabled(False)
            self.btn_timer_off.setEnabled(False)
        else:
            active, enabled = system.unit_state(unit)
            self.lbl_timer.setText(
                f"{unit}: {active or 'unknown'}, {enabled or 'not enabled'}")
            self.btn_timer_on.setEnabled(enabled != "enabled" or active != "active")
            self.btn_timer_off.setEnabled(active == "active" or enabled == "enabled")

        self.lbl_curl.setText(
            f"curl is at {system.which('curl')}." if system.curl_available()
            else "curl is not installed, so this app cannot check its own "
                 "releases. Everything else works without it.")

    def _fill_packages(self, snap: dict) -> None:
        rows = sorted(snap["packages"], key=lambda p: (not p.security,
                                                       not p.critical, p.name))
        table = self.pkg_table
        table.setRowCount(len(rows))
        for row, pkg in enumerate(rows):
            flags = []
            if pkg.security:
                flags.append("security")
            if pkg.critical:
                flags.append("reboot")
            values = [pkg.name, pkg.old_version or "-", pkg.new_version or "-",
                      pkg.repo or "-", ", ".join(flags) or "-"]
            for col, value in enumerate(values):
                item = _cell(value)
                if pkg.security and col == 0:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                table.setItem(row, col, item)

    # -------------------------------------------------------------- previews
    def _sync_anim_gallery(self) -> None:
        """Tick a motion tile only when every state agrees on it.

        States are free to differ, and usually do, so "none of them" is a real
        answer here - showing one ticked would claim a uniformity that is not
        there.
        """
        chosen = {c.currentData() for c in self._anim_combos.values()}
        self.anim_gallery.set_current(chosen.pop() if len(chosen) == 1 else None)

    def _base_ctx(self) -> icons.RenderCtx:
        """The geometry every preview shares, so they are all comparable."""
        return icons.RenderCtx(
            pending=max(1, len(self.monitor.pending()) or 7),
            security=len(self.monitor.security_packages()) or 2,
            critical=len(self.monitor.critical_packages()) or 1,
            progress=0.62,
            thickness=self.thickness.value(),
            padding=self.padding.value(),
            scale=self.scale.value(),
        )

    def _preview_color(self, state: str) -> str:
        if self.monochrome.isChecked():
            return self.mono_color.color()
        button = self._color_buttons.get(state)
        return button.color() if button else icons.ACCENT

    def _badge_text(self) -> str:
        source = self.badge_source.currentData() or "pending"
        count = self.monitor.count_for(source)
        return str(count if count else {"pending": 7, "security": 2,
                                        "critical": 1}.get(source, 7))

    def render_state(self, state: str, size: int, phase: float):
        """One state, exactly as the tray would paint it. Used by the strip."""
        style = self.style_gallery.current() or "arrow_tray"
        color = self._preview_color(state)
        ctx = self._base_ctx()
        ctx.badge = self.show_badge.isChecked()
        ctx.badge_text = self._badge_text()
        ctx.badge_style = self.badge_style.currentData() or "circle"
        ctx.badge_position = self.badge_position.currentData() or "br"
        ctx.badge_color = self.badge_color.color()
        ctx.badge_text_color = self.badge_text_color.color()
        if style in icons.FIXED_BRAND_STYLES and self.state_dot.isChecked():
            ctx.state_dot = color
        combo = self._anim_combos.get(state)
        animation = (combo.currentData() if combo else "none") or "none"
        return icons.render_pixmap(size, style, color, animation, phase, ctx)

    def _sync_previews(self) -> None:
        self._sync_anim_gallery()
        self._repaint_galleries()
        style = self.style_gallery.current() or "arrow_tray"
        mono = self.monochrome.isChecked()
        base = self._base_ctx()
        base.badge = self.show_badge.isChecked()
        base.badge_text = self._badge_text()
        base.badge_style = self.badge_style.currentData() or "circle"
        base.badge_position = self.badge_position.currentData() or "br"
        base.badge_color = self.badge_color.color()
        base.badge_text_color = self.badge_text_color.color()
        for key, prev in self._previews.items():
            prev.style_key = style
            prev.color = (self.mono_color.color() if mono
                          else self._color_buttons[key].color())
            prev.animation = self._anim_combos[key].currentData() or "none"
            dot = ""
            if style in icons.FIXED_BRAND_STYLES and self.state_dot.isChecked():
                dot = prev.color
            prev.ctx = icons.RenderCtx(**{**base.__dict__, "state_dot": dot})

    def _repaint_galleries(self) -> None:
        """Shapes stand still so they compare; motion moves, because that is
        the whole point of looking at it."""
        colour = self._preview_color("updates")
        ctx = self._base_ctx()
        style = self.style_gallery.current() or "arrow_tray"

        self.style_gallery.repaint_tiles(
            lambda key: icons.render_pixmap(TILE_PX, key, colour, "none", 0.0, ctx))
        self.anim_gallery.repaint_tiles(
            lambda key: icons.render_pixmap(TILE_PX, style, colour, key,
                                            self._phase, ctx))

    def _pick_animation_for_all(self, key: str) -> None:
        for combo in self._anim_combos.values():
            _set_data(combo, key)
        self._sync_previews()

    def _animate(self) -> None:
        if not self.isVisible():
            return
        speed = max(0.1, min(4.0, self.anim_speed.value()))
        self._phase = (self._phase + speed / 40.0) % 1.0
        for prev in self._previews.values():
            prev.paint(self._phase)
        self.strip.phase = self._phase
        self.strip.update()
        if self.tabs.currentIndex() == 0:      # only the Appearance tab is looking
            self._repaint_galleries()

    def _warn(self, title: str, text: str) -> None:
        box = QMessageBox(QMessageBox.Warning, title, text or "Unknown error.",
                          parent=self)
        box.setWindowIcon(icons.app_icon())
        box.exec()


STATE_HELP = {
    "unknown": "Nothing has been checked yet this session.",
    "checking": "A check is running right now.",
    "uptodate": "The last check found nothing to install.",
    "updates": "Packages are waiting, none of them flagged.",
    "security": "At least one waiting package carries a security advisory.",
    "critical": "A kernel or driver update is waiting: a reboot is coming.",
    "installing": "An upgrade is running in a terminal window.",
    "reboot": "A core package was replaced and the machine has not restarted.",
    "appupdate": "A newer release of this application is out.",
    "error": "The last check failed for a reason other than the network.",
    "offline": "The repositories could not be reached.",
}


def _auto_update_unit() -> str:
    """The distribution's own unattended-update timer, if one is installed."""
    for unit in ("dnf-automatic.timer", "dnf5-automatic.timer",
                 "dnf-automatic-install.timer", "unattended-upgrades.service",
                 "apt-daily-upgrade.timer"):
        if system.unit_exists(unit):
            return unit
    return ""


def _url(text: str):
    from PySide6.QtCore import QUrl
    return QUrl(text)


def _set_data(combo: QComboBox, value) -> None:
    index = combo.findData(value)
    combo.setCurrentIndex(index if index >= 0 else 0)


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
    return item


def _tidy_table(table: QTableWidget) -> None:
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
