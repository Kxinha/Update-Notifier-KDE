# Update Notifier

A system tray icon that tells you, at a glance, whether this machine has
updates waiting — and **which of them matter**.

The count is split three ways:

| | |
|---|---|
| **How many packages** are pending | the number you already knew you wanted |
| **How many carry a security advisory** | the ones worth interrupting yourself for |
| **How many are kernel or driver packages** | the ones that mean a reboot |

On Rawhide that last number is the one that decides everything: a new kernel
lands most days, and every one of them means the out-of-tree NVIDIA module has
to be rebuilt before the machine comes back. Knowing that *before* starting the
upgrade is the whole point.

![Every state](docs/states.png)

**dnf**, **apt**, **pacman** and **zypper** are all understood — the right one
is detected at startup. Checking is read-only and runs as your own user, so
nothing asks for a password in the background and no daemon runs as root. Only
the upgrade itself is privileged, and it opens in a terminal under `pkexec`
where you can read it and stop it.

---

## Install

One line, on any of the four families. It picks the package your distribution
takes, pulls it from the latest release and hands it to your package manager:

```bash
curl -fsSL https://gitlab.com/kxinha/update-check-fedora-rawhide/-/raw/main/install-online.sh | sh
```

or from the GitHub mirror:

```bash
curl -fsSL https://raw.githubusercontent.com/Kxinha/Update-Notifier-KDE/main/install-online.sh | sh
```

### Or by hand, from the [releases page](https://gitlab.com/kxinha/update-check-fedora-rawhide/-/releases)

```bash
sudo dnf install ./update-notifier-tray-2.0.3-1.fc46.noarch.rpm     # Fedora, RHEL
sudo apt install ./update-notifier-tray_2.0.3-1_all.deb             # Debian, Ubuntu
sudo pacman -U ./update-notifier-tray-2.0.3-1-any.pkg.tar.zst       # Arch, CachyOS
chmod +x Update-Notifier-x86_64.AppImage && ./Update-Notifier-x86_64.AppImage
```

On **Arch and CachyOS**, install `pacman-contrib` as well. It provides
`checkupdates`, which syncs into a temporary database instead of the system one
— that is what lets the tray look for updates **without a password**. Without
it the count only reflects the last time the databases were synced.

```bash
sudo pacman -S --needed pacman-contrib
```

The AppImage is thin: it carries this program but uses the system's `python3`
and PySide6, both of which every target distribution packages. A fat one would
be 150 MB of Qt to draw a tray icon.

### From this checkout

```bash
./install.sh                # into /usr/local
./install.sh --user         # into ~/.local, no root
./install.sh --uninstall
```

### Uninstall

```bash
sudo dnf remove update-notifier-tray
sudo apt remove update-notifier-tray
sudo pacman -R update-notifier-tray
rm -f ~/.config/autostart/update-notifier-tray.desktop   # left behind on purpose: it is yours
```

---

## The icon

It is **painted at runtime**, not loaded from files. That is why there are no
SVGs in this repository and why every combination below actually works: 41
shapes × 33 animations × any colour, for each of 11 states, is not a set of
files anyone would ship.

### 41 shapes

![Icon styles](docs/icon-styles.png)

And the same set at real tray size, 22 px, which is the size that decides
whether a shape was worth adding:

![Icon styles at 22px](docs/icon-styles-22px.png)

### 33 animations

![Animations](docs/animations.png)

Two of them are driven by how much is actually pending — *Grow with the
backlog* and *Glow with the backlog* — so the icon gets more insistent as the
queue gets longer, and *Progress arc* follows a real percentage while an
upgrade runs.

### 11 states

Every one gets its own colour and its own animation. When more than one is
true at once, the most urgent wins, in this order:

> installing → checking → check failed → repositories unreachable → reboot
> required → kernel or driver → security → plain updates → a new version of
> this app → up to date → not checked yet

### 8 colour presets

![Colour presets](docs/color-presets.png)

Or set every colour yourself, or switch the whole thing to one colour with
**monochrome** — the shape and the badge still change, so the icon keeps
working on a panel where a colourful tray would look wrong.

---

## The settings window

Six tabs, and every control is a live preview of itself. Nothing is described
in words that can be shown instead.

### Appearance

Pick the shape and the motion by looking at them. Both galleries are rendered
by the same painter the tray uses, and the motion gallery is moving while you
look at it.

![Appearance](docs/tab-appearance.png)

Also here: stroke weight, inner margin, how much of the tray cell to fill,
redraw rate (5–60 fps), animation speed, and the count badge — four shapes,
four corners, its own two colours, and a choice of what it counts.

### States

A colour and an animation for each state, with the real renderer beside every
row and all eleven along the top of the window.

![States](docs/tab-states.png)

### Packages

What is actually waiting, with security first and kernel/driver next.

![Packages](docs/tab-packages.png)

The pattern that decides what counts as a kernel or driver package is a plain
regular expression you can edit — the default covers `kernel*`, `akmod-*`,
`kmod-*`, `linux*`, anything `nvidia`, `mesa*`, `systemd`, `glibc`, `dbus` and
the X server. There is a second one for packages to ignore entirely.

### Behaviour

![Behaviour](docs/tab-behaviour.png)

How often to check, whether to refresh repository metadata each time, what a
left click does, which terminal the upgrade opens in, extra arguments for it,
and which notifications you want. The command that will actually run is spelled
out, in full, before you ever press the button.

Notifications fire when the number of waiting packages goes **up**, not on
every check — otherwise a check every half hour would say the same thing all
day. There is a threshold, and an optional "say it again after N hours".

### This app

![This app](docs/tab-thisapp.png)

Update Notifier can check for new releases of **itself**, from GitLab or
GitHub, and fetch the right package for the machine it is running on:
`.rpm`, `.deb`, `.pkg.tar.zst` or `.AppImage`, chosen from `/etc/os-release`
or forced by hand.

The check is one unauthenticated `GET` with `curl` against a public releases
endpoint. Nothing about this machine, its packages or its repositories goes
with it. Set **Check** to *Never* and the program makes no outbound request at
all, ever.

Downloading fetches the asset with `curl` and then hands it to your package
manager in a terminal. The AppImage route installs into `~/.local/bin` and
needs no password at all.

### System

![System](docs/tab-system.png)

What was detected, whether a reboot is pending, and the state of your
distribution's *own* unattended updater — `dnf-automatic` on Fedora,
`unattended-upgrades` on Debian and Ubuntu. That is not part of this program;
it is shown because it is the thing that quietly changes the answer this tray
gives.

---

## The tray menu

| Item | What it does |
|---|---|
| **Check now** | Checks immediately, without waiting for the timer. |
| **Install updates…** | Opens a terminal running the upgrade under `pkexec`. |
| **Download without installing** | Fetches the packages now, so the real upgrade is quick and works offline. |
| **Packages (n)** | The list, security first, kernel/driver next. Click one to copy its name. |
| **Reboot now…** | Only appears when a reboot is actually pending. |
| **Icon** | Switch shape without opening settings. |
| **Start with system** | Puts the icon back at every login, so you never open it by hand. |
| **Silence notifications** | The master switch, one click away. |
| **Copy status** | The whole state as text, for a bug report or a note to yourself. |
| **Check for Update Notifier updates** | This app's own releases. |

---

## Without a tray

```bash
update-notifier-tray --check      # print what is pending and exit
update-notifier-tray --settings   # open the settings window straight away
update-notifier-tray --version
```

`--check` exits 0 when the check succeeded, 1 when it did not — usable from a
script or a status bar that is not a tray.

If nothing is offering a system tray *yet*, the program waits instead of
refusing to run: a panel publishes its `StatusNotifierWatcher` on the session
bus some time after login, and an app started from autostart routinely wins
that race. The icon appears on its own the moment a tray shows up.

KDE Plasma, Xfce, LXQt, Cinnamon and MATE all provide one. GNOME needs the
*AppIndicator and KStatusNotifierItem Support* extension. Sway, Hyprland and i3
need a bar with a tray module, such as waybar.

---

## What runs as root, and when

Nothing, until you ask.

* The **check** is `dnf check-update`, `checkupdates`, `apt list --upgradable`
  or `zypper list-updates` — all read-only, all as your own user, no password.
* The **upgrade** is the only privileged action. It opens in a terminal, under
  `pkexec`, and you watch it. A tray icon that silently replaced your kernel
  would be worse than one that made you press a button.
* The **automatic-update timer** on the System tab is `systemctl enable --now`
  through `pkexec`, once, if you press it.
* There is **no daemon, no helper binary and no polkit policy** shipped with
  this package. There is nothing left running as root when the tray is closed.

The whole privileged command is passed to one root shell, because
`pkexec apt-get update && apt-get upgrade` elevates only the first half.

---

## Building the packages

```bash
./packaging/build-packages.sh      # .rpm, .deb, .pkg.tar.zst and .AppImage into dist/
```

`rpmbuild`, `dpkg-deb`, `bsdtar`+`zstd` and `appimagetool` are each used if
present and skipped if not, so a Fedora machine can still build the `.deb` and
the Arch package. `appimagetool` is downloaded on demand.

```bash
python3 assets/gen_icons.py        # regenerate the application icon PNGs and SVG
```

---

## Requirements

* Python 3.9+
* PySide6 (`python3-pyside6`, `python3-pyside6.qtwidgets`, `pyside6`)
* polkit, for `pkexec`
* curl, only for this app's own update check
* A terminal emulator, only for running an upgrade — konsole, ptyxis,
  gnome-terminal, alacritty, kitty, wezterm, foot, xfce4-terminal, tilix,
  terminator and xterm are all recognised

---

## Repositories

* GitLab — <https://gitlab.com/kxinha/update-check-fedora-rawhide>
* GitHub — <https://github.com/Kxinha/Update-Notifier-KDE>

Version 2.0 was a rewrite: 1.x was a GTK AppIndicator with 35
SVG files, five shapes and seven colours.

## License

[GPL-3.0-or-later](LICENSE). Copyright (C) 2026 Kxinha.

You can use, change and share this project. If you share it, changed or not, the source code has to stay open under the same license, and the credit to Kxinha with the link to this repository has to stay. That credit is an additional term under section 7(b) of the GPL, written at the end of [LICENSE](LICENSE).
