#!/bin/sh
# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Update Notifier — install straight from this checkout, no packaging.
#
#   ./install.sh            install into /usr/local
#   ./install.sh --user     install into ~/.local, no root needed
#   ./install.sh --uninstall
set -eu

NAME=update-notifier-tray
HERE="$(cd "$(dirname "$0")" && pwd)"
MODE=install
PREFIX=/usr/local
SUDO=""

for arg in "$@"; do
    case "$arg" in
        --user) PREFIX="$HOME/.local" ;;
        --uninstall) MODE=uninstall ;;
        --prefix=*) PREFIX="${arg#--prefix=}" ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done
case "$PREFIX" in "$HOME"/*) ;; *) [ "$(id -u)" -ne 0 ] && SUDO="sudo" ;; esac

info() { printf '\033[1m==>\033[0m %s\n' "$*" >&2; }

if [ "$MODE" = uninstall ]; then
    info "removing from $PREFIX"
    $SUDO rm -rf "$PREFIX/share/$NAME" \
                 "$PREFIX/bin/$NAME" \
                 "$PREFIX/share/applications/$NAME.desktop"
    for s in 48 64 128 256 512; do
        $SUDO rm -f "$PREFIX/share/icons/hicolor/${s}x${s}/apps/$NAME.png"
    done
    $SUDO rm -f "$PREFIX/share/icons/hicolor/scalable/apps/$NAME.svg"
    rm -f "$HOME/.config/autostart/$NAME.desktop"
    info "done. Settings are still in ~/.config/$NAME"
    exit 0
fi

python3 -c "import PySide6.QtWidgets" 2>/dev/null || {
    echo "PySide6 is missing. Install it first:" >&2
    echo "  Fedora:        sudo dnf install python3-pyside6" >&2
    echo "  Debian/Ubuntu: sudo apt install python3-pyside6.qtwidgets" >&2
    echo "  Arch:          sudo pacman -S pyside6" >&2
    exit 1
}

info "installing into $PREFIX"
$SUDO install -d "$PREFIX/share/$NAME/updatetray"
$SUDO install -m 0644 "$HERE"/updatetray/*.py "$PREFIX/share/$NAME/updatetray/"

# The packaged launcher hard-codes /usr/share; rewrite it for this prefix.
tmp="$(mktemp)"
sed "s#/usr/share/$NAME#$PREFIX/share/$NAME#" "$HERE/packaging/$NAME" > "$tmp"
$SUDO install -Dm 0755 "$tmp" "$PREFIX/bin/$NAME"
rm -f "$tmp"

tmp="$(mktemp)"
sed "s#/usr/bin/$NAME#$PREFIX/bin/$NAME#" "$HERE/packaging/$NAME.desktop" > "$tmp"
$SUDO install -Dm 0644 "$tmp" "$PREFIX/share/applications/$NAME.desktop"
rm -f "$tmp"

for s in 48 64 128 256 512; do
    $SUDO install -Dm 0644 "$HERE/assets/$NAME-${s}.png" \
        "$PREFIX/share/icons/hicolor/${s}x${s}/apps/$NAME.png"
done
$SUDO install -Dm 0644 "$HERE/assets/$NAME.svg" \
    "$PREFIX/share/icons/hicolor/scalable/apps/$NAME.svg"

command -v update-desktop-database >/dev/null 2>&1 \
    && $SUDO update-desktop-database "$PREFIX/share/applications" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null 2>&1 \
    && $SUDO gtk-update-icon-cache -qtf "$PREFIX/share/icons/hicolor" 2>/dev/null || true

info "done — run it with:  $PREFIX/bin/$NAME"
