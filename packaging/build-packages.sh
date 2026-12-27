#!/usr/bin/env bash
# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds every package into dist/:  .rpm (Fedora), .deb (Debian/Ubuntu),
# .pkg.tar.zst (Arch) and an .AppImage.
#
# The AppImage is thin: it carries this program but uses the system's python3
# and PySide6. A fat one would be ~150 MB of Qt to run a tray icon, and every
# distribution this targets already packages PySide6.
set -euo pipefail

NAME=update-notifier-tray
VERSION=2.0.3
RELEASE=1
MAINT="Gabriel Marques Ferrarezi <110578985+gabrielmf1998@users.noreply.github.com>"
URL="https://gitlab.com/kxinha/update-check-fedora-rawhide"
SUMMARY="Tray icon that watches for system updates"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST="$ROOT/dist"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
say() { printf '\033[1m==>\033[0m %s\n' "$*"; }

rm -rf "$DIST"; mkdir -p "$DIST"

stage_tree() {
    local d="$1"
    install -d "$d/usr/share/$NAME/updatetray"
    install -m 0644 "$ROOT"/updatetray/*.py       "$d/usr/share/$NAME/updatetray/"
    install -Dm 0755 "$ROOT/packaging/$NAME"      "$d/usr/bin/$NAME"
    install -Dm 0644 "$ROOT/packaging/$NAME.desktop" \
        "$d/usr/share/applications/$NAME.desktop"
    for s in 48 64 128 256 512; do
        install -Dm 0644 "$ROOT/assets/$NAME-${s}.png" \
            "$d/usr/share/icons/hicolor/${s}x${s}/apps/$NAME.png"
    done
    install -Dm 0644 "$ROOT/assets/$NAME.svg" \
        "$d/usr/share/icons/hicolor/scalable/apps/$NAME.svg"
    install -Dm 0644 "$ROOT/LICENSE"   "$d/usr/share/licenses/$NAME/LICENSE"
    install -Dm 0644 "$ROOT/README.md" "$d/usr/share/doc/$NAME/README.md"
}

# ── source tarball (for the RPM) ────────────────────────────
say "source tarball"
SRCDIR="$WORK/$NAME-$VERSION"; mkdir -p "$SRCDIR"
cp -r "$ROOT"/{updatetray,assets,packaging,LICENSE,README.md,install.sh,install-online.sh} \
      "$SRCDIR/"
rm -rf "$SRCDIR/updatetray/__pycache__" "$SRCDIR/packaging/build-packages.sh" \
       "$SRCDIR/assets/gen_icons.py"
tar -C "$WORK" -czf "$WORK/$NAME-$VERSION.tar.gz" "$NAME-$VERSION"

# ── RPM ─────────────────────────────────────────────────────
if command -v rpmbuild >/dev/null; then
    say "RPM"
    TOP="$WORK/rpm"; mkdir -p "$TOP"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS}
    cp "$WORK/$NAME-$VERSION.tar.gz" "$TOP/SOURCES/"
    cp "$ROOT/packaging/fedora/$NAME.spec" "$TOP/SPECS/"
    rpmbuild --define "_topdir $TOP" -bb "$TOP/SPECS/$NAME.spec" >"$WORK/rpm.log" 2>&1 \
        || { tail -40 "$WORK/rpm.log"; exit 1; }
    find "$TOP/RPMS" -name '*.rpm' -exec cp {} "$DIST/" \;
else
    say "rpmbuild unavailable — skipping the RPM"
fi

# ── DEB ─────────────────────────────────────────────────────
if command -v dpkg-deb >/dev/null; then
    say "DEB"
    DEB="$WORK/deb"; stage_tree "$DEB"
    mkdir -p "$DEB/DEBIAN"
    cat > "$DEB/DEBIAN/control" <<CONTROL
Package: $NAME
Version: $VERSION-$RELEASE
Architecture: all
Maintainer: $MAINT
Section: admin
Priority: optional
Homepage: $URL
Depends: python3, python3-pyside6.qtwidgets, python3-pyside6.qtnetwork, policykit-1 | polkitd
Recommends: curl, apt
Suggests: konsole | gnome-terminal | xterm
Description: $SUMMARY
 A system tray icon that says, at a glance, whether this machine has updates
 waiting - and which of them matter.
 .
 The count is split three ways: how many packages are pending, how many carry
 a security advisory, and how many are kernel or driver packages that will
 force a reboot.
 .
 dnf, apt, pacman and zypper are all understood; the right one is detected at
 startup. Checking is read-only and runs as your own user, so nothing asks for
 a password in the background and no daemon runs as root. Only the upgrade is
 privileged, and it opens in a terminal under pkexec where it can be read and
 aborted.
 .
 The icon is painted at runtime rather than loaded from files: 41 shapes, 33
 animations, a colour and an animation for each of eleven states, eight colour
 presets and a count badge. Every option in the settings window previews
 itself live.
CONTROL
    dpkg-deb --root-owner-group --build "$DEB" \
        "$DIST/${NAME}_${VERSION}-${RELEASE}_all.deb" >/dev/null
else
    say "dpkg-deb unavailable — skipping the DEB"
fi

# ── Arch ────────────────────────────────────────────────────
say "Arch package"
PKG="$WORK/pkg"; stage_tree "$PKG"
SIZE=$(du -sb "$PKG" | cut -f1)
cat > "$PKG/.PKGINFO" <<PKGINFO
pkgname = $NAME
pkgbase = $NAME
pkgver = $VERSION-$RELEASE
pkgdesc = $SUMMARY
url = $URL
builddate = $(date +%s)
packager = $MAINT
size = $SIZE
arch = any
license = GPL-3.0-or-later
depend = python
depend = pyside6
depend = polkit
optdepend = pacman-contrib: check for updates without a password
optdepend = curl: check for new releases of this program
optdepend = konsole: a terminal to run the upgrade in
PKGINFO
( cd "$PKG"
  TAROPTS=(--no-xattrs --no-fflags --uid 0 --gid 0 --uname root --gname root)
  LANG=C bsdtar "${TAROPTS[@]}" -czf .MTREE --format=mtree \
      --options='!all,use-set,type,uid,gid,mode,time,size,md5,sha256,link' \
      .PKGINFO usr
  LANG=C bsdtar "${TAROPTS[@]}" -cf - .PKGINFO .MTREE usr |
      zstd -q -c -T0 -18 > "$DIST/$NAME-$VERSION-$RELEASE-any.pkg.tar.zst" )

# ── AppImage ────────────────────────────────────────────────
say "AppImage"
if AT="$(command -v appimagetool 2>/dev/null)"; then :; else
    AT="$WORK/appimagetool"
    curl -fsSL -o "$AT" \
        https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage \
        && chmod +x "$AT" || AT=""
fi
if [ -n "$AT" ]; then
    APPDIR="$WORK/AppDir"
    install -d "$APPDIR/usr/share/$NAME/updatetray"
    install -m 0644 "$ROOT"/updatetray/*.py "$APPDIR/usr/share/$NAME/updatetray/"
    install -Dm 0644 "$ROOT/assets/$NAME-256.png" "$APPDIR/$NAME.png"
    install -Dm 0644 "$ROOT/assets/$NAME-256.png" \
        "$APPDIR/usr/share/icons/hicolor/256x256/apps/$NAME.png"
    install -Dm 0644 "$ROOT/packaging/$NAME.desktop" "$APPDIR/$NAME.desktop"
    cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
# Update Notifier AppImage: a thin wrapper around the system python3+PySide6.
HERE="$(dirname "$(readlink -f "$0")")"
if ! python3 -c "import PySide6.QtWidgets" 2>/dev/null; then
    echo "Update Notifier needs PySide6 installed on the system:" >&2
    echo "  Fedora:        sudo dnf install python3-pyside6" >&2
    echo "  Debian/Ubuntu: sudo apt install python3-pyside6.qtwidgets" >&2
    echo "  Arch:          sudo pacman -S pyside6" >&2
    echo "  openSUSE:      sudo zypper install python3-pyside6" >&2
    exit 1
fi
export PYTHONPATH="$HERE/usr/share/update-notifier-tray${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m updatetray "$@"
APPRUN
    chmod +x "$APPDIR/AppRun"
    ARCH=x86_64 "$AT" --appimage-extract-and-run "$APPDIR" \
        "$DIST/Update-Notifier-x86_64.AppImage" >"$WORK/appimage.log" 2>&1 \
        && say "AppImage built" || { say "AppImage build failed:"; tail -20 "$WORK/appimage.log"; }
else
    say "appimagetool unavailable — skipping the AppImage"
fi

# ── checksums ───────────────────────────────────────────────
( cd "$DIST" && sha256sum ./*.rpm ./*.deb ./*.pkg.tar.zst ./*.AppImage \
    > SHA256SUMS 2>/dev/null || true )
say "done. Artifacts in dist/:"
ls -1sh "$DIST"
