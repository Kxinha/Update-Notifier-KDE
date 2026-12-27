#!/bin/sh
# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Update Notifier — online installer.
#
#   curl -fsSL https://gitlab.com/kxinha/update-check-fedora-rawhide/-/raw/main/install-online.sh | sh
#
# Works out which package this machine takes, pulls that asset from the latest
# release and hands it to the local package manager. Unknown distributions get
# the AppImage in ~/.local/bin.
set -eu

GITLAB_PROJECT="kxinha%2Fupdate-check-fedora-rawhide"
GITHUB_PROJECT="Kxinha/Update-Notifier-KDE"
GITLAB_API="https://gitlab.com/api/v4/projects/$GITLAB_PROJECT/releases?per_page=1"
GITHUB_API="https://api.github.com/repos/$GITHUB_PROJECT/releases/latest"

info() { printf '\033[1m==>\033[0m %s\n' "$*" >&2; }
warn() { printf '\033[1;33m==>\033[0m %s\n' "$*" >&2; }
err()  { printf 'error: %s\n' "$*" >&2; exit 1; }

command -v curl >/dev/null 2>&1 || err "curl is required"

fam=""
[ -r /etc/os-release ] && . /etc/os-release
for t in "${ID:-}" ${ID_LIKE:-}; do
    case "$t" in
        fedora|rhel|centos|rocky|almalinux|ol) fam=rpm; break ;;
        debian|ubuntu|linuxmint|pop|raspbian)  fam=deb; break ;;
        arch|manjaro|endeavouros|cachyos|garuda) fam=arch; break ;;
        suse|opensuse|opensuse-tumbleweed|sles) fam=suse; break ;;
    esac
done

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

# ── PySide6 first ───────────────────────────────────────────
# Every package depends on it, and the AppImage refuses to start without it.
install_pyside() {
    if python3 -c "import PySide6.QtWidgets" 2>/dev/null; then
        info "PySide6 is already installed"
        return
    fi
    info "installing PySide6"
    case "$fam" in
        rpm)  $SUDO dnf install -y python3-pyside6 ;;
        deb)  $SUDO apt-get update -qq || true
              $SUDO apt-get install -y python3-pyside6.qtwidgets \
                                       python3-pyside6.qtnetwork ;;
        arch) $SUDO pacman -S --needed --noconfirm pyside6 ;;
        suse) $SUDO zypper --non-interactive install python3-pyside6 ;;
        *)    warn "unknown distribution: install PySide6 for python3 yourself" ;;
    esac
}

# ── find the asset ──────────────────────────────────────────
# GitLab first because that is where the project lives; GitHub is the mirror,
# and either one alone is enough to install from.
asset_url() {
    suffix="$1"
    url="$(curl -fsSL --max-time 30 -A update-notifier "$GITLAB_API" 2>/dev/null \
        | tr ',' '\n' | grep '"direct_asset_url"' | cut -d'"' -f4 \
        | grep -- "$suffix\$" | head -1)"
    if [ -z "$url" ]; then
        url="$(curl -fsSL --max-time 30 -A update-notifier "$GITHUB_API" 2>/dev/null \
            | tr ',' '\n' | grep '"browser_download_url"' | cut -d'"' -f4 \
            | grep -- "$suffix\$" | head -1)"
    fi
    printf '%s' "$url"
}

fetch() {
    suffix="$1"
    url="$(asset_url "$suffix")"
    [ -n "$url" ] || err "no asset ending in '$suffix' in the latest release"
    out="$tmp/${url##*/}"
    info "downloading ${url##*/}"
    curl -fL --progress-bar -A update-notifier "$url" -o "$out" \
        || err "download failed: $url"
    printf '%s' "$out"
}

install_pyside

case "$fam" in
    rpm)
        pkg="$(fetch .noarch.rpm)"
        info "installing with dnf"
        $SUDO dnf install -y "$pkg" ;;
    suse)
        pkg="$(fetch .noarch.rpm)"
        info "installing with zypper"
        $SUDO zypper --non-interactive install --allow-unsigned-rpm "$pkg" ;;
    deb)
        pkg="$(fetch _all.deb)"
        info "installing with apt"
        $SUDO apt-get update -qq || true
        $SUDO apt-get install -y "$pkg" \
            || { $SUDO dpkg -i "$pkg"; $SUDO apt-get -f install -y; } ;;
    arch)
        pkg="$(fetch .pkg.tar.zst)"
        info "installing with pacman"
        $SUDO pacman -U --noconfirm "$pkg"
        command -v checkupdates >/dev/null 2>&1 \
            || warn "install pacman-contrib too: it provides checkupdates, which is what lets the tray look for updates without a password" ;;
    *)
        info "unknown distribution — installing the AppImage into ~/.local/bin"
        pkg="$(fetch .AppImage)"
        mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
        install -m 0755 "$pkg" "$HOME/.local/bin/update-notifier-tray"
        cat > "$HOME/.local/share/applications/update-notifier-tray.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Update Notifier
Comment=Watch for system updates from the tray
Exec=$HOME/.local/bin/update-notifier-tray
Icon=system-software-update
Terminal=false
Categories=System;PackageManager;
DESKTOP
        warn "the AppImage uses the system python3 and PySide6" ;;
esac

info "done — run it with:  update-notifier-tray"
info "tick 'Start this tray when I log in' in its settings to keep it around"
