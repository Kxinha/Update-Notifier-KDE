Name:           update-notifier-tray
Version:        2.0.3
Release:        1%{?dist}
Summary:        Tray icon that watches for system updates

License:        GPL-3.0-or-later
URL:            https://gitlab.com/kxinha/update-check-fedora-rawhide
Source0:        %{name}-%{version}.tar.gz

BuildArch:      noarch

# Nothing is compiled: the package is a Python program plus data files, so
# there are no BuildRequires. Listing python3-devel here would only force
# whoever builds it to install a development package that is never used.

Requires:       python3
Requires:       python3-pyside6
Requires:       polkit
# The package manager is detected at runtime; on Fedora dnf is guaranteed.
Requires:       dnf
# Checking the project's own releases, and fetching them.
Recommends:     curl
# "Install updates" opens a terminal so the upgrade can be watched.
Recommends:     konsole

# 1.x installed as update-fedora-rawhide, with a differently named binary.
Obsoletes:      update-fedora-rawhide < 2.0.0
Provides:       update-fedora-rawhide = %{version}-%{release}

%description
A system tray icon that says, at a glance, whether this machine has updates
waiting - and which of them matter.

The count is split three ways: how many packages are pending, how many carry a
security advisory, and how many are kernel or driver packages that will force a
reboot. On Rawhide, where a new kernel lands most days and every one of them
means the out-of-tree NVIDIA module has to be rebuilt, that last number is the
one that decides whether you can upgrade right now.

dnf, apt, pacman and zypper are all understood; the right one is detected at
startup. Checking is read-only and runs as your own user, so nothing asks for
a password in the background and no daemon runs as root. Only the upgrade is
privileged, and it opens in a terminal under pkexec where it can be read and
aborted.

The icon is painted at runtime rather than loaded from files, so it is fully
configurable: 41 shapes, 33 animations, a colour and an animation for each of
the eleven states, eight colour presets, a count badge with four shapes and
four corners, and controls for stroke weight, margin, fill and redraw rate.
Every option in the settings window is a live preview of itself.

It can also check for new releases of itself, from GitLab or GitHub, and fetch
the .rpm, .deb, .pkg.tar.zst or .AppImage that suits the machine it is running
on - with curl, on request, and never on a timer unless you ask for one.

%prep
%autosetup

%build
# Nothing to build.

%install
install -d %{buildroot}%{_datadir}/%{name}/updatetray
install -pm 0644 updatetray/*.py %{buildroot}%{_datadir}/%{name}/updatetray/
install -Dpm 0755 packaging/%{name} %{buildroot}%{_bindir}/%{name}
install -Dpm 0644 packaging/%{name}.desktop \
    %{buildroot}%{_datadir}/applications/%{name}.desktop

for s in 48 64 128 256 512; do
    install -Dpm 0644 assets/%{name}-${s}.png \
        %{buildroot}%{_datadir}/icons/hicolor/${s}x${s}/apps/%{name}.png
done
install -Dpm 0644 assets/%{name}.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{name}.svg

install -Dpm 0644 README.md %{buildroot}%{_docdir}/%{name}/README.md

# Fedora has file triggers that rebuild these caches on their own, but they
# live in packages that may not be installed on a lean machine. Calling them
# is cheap and idempotent, and it means the menu entry and its icon are there
# at the first login after installing, with nothing for the user to do.
%post
/usr/bin/update-desktop-database &>/dev/null || :
/usr/bin/gtk-update-icon-cache -qtf %{_datadir}/icons/hicolor &>/dev/null || :
/usr/bin/kbuildsycoca6 --noincremental &>/dev/null || :

%postun
if [ $1 -eq 0 ]; then
    /usr/bin/update-desktop-database &>/dev/null || :
    /usr/bin/gtk-update-icon-cache -qtf %{_datadir}/icons/hicolor &>/dev/null || :
fi

%files
%license LICENSE
%doc %{_docdir}/%{name}/README.md
%{_bindir}/%{name}
%{_datadir}/%{name}/
%{_datadir}/applications/%{name}.desktop
%{_datadir}/icons/hicolor/*/apps/%{name}.png
%{_datadir}/icons/hicolor/scalable/apps/%{name}.svg

%changelog
* Thu Dec 10 2026 Kxinha <110578985+Kxinha@users.noreply.github.com> - 2.0.3-1
- Point updates and links at the current GitHub and GitLab account names

* Sat Sep 05 2026 Gabriel <110578985+gabrielmf1998@users.noreply.github.com> - 2.0.2-1
- "Start with system" is back in the tray menu, where 1.x had it. It was
  still available in the settings window, but only if you knew to look on
  the Behaviour tab for it, so the obvious way to stop opening the icon by
  hand at every login had gone missing.

* Sat Sep 05 2026 Gabriel <110578985+gabrielmf1998@users.noreply.github.com> - 2.0.1-1
- An animation chosen per state is now the only thing that decides whether
  the icon moves. A second "animate when idle" switch could veto it, so
  picking an animation for "Up to date" applied, saved and previewed
  correctly and then did nothing in the tray, with nowhere to see why. To
  keep a state still, give it the None animation.

* Sat Sep 05 2026 Gabriel <110578985+gabrielmf1998@users.noreply.github.com> - 2.0.0-1
- Rewritten on Qt/PySide6. The icon is now painted at runtime: 41 shapes, 33
  animations, and a colour plus an animation for each of eleven states.
- A settings window with six tabs, every control previewing itself live.
- Security advisories are counted separately from plain updates, and kernel
  or driver packages separately again.
- apt and zypper join dnf and pacman.
- Checks for new releases of itself on GitLab or GitHub and can fetch the
  .rpm, .deb, .pkg.tar.zst or .AppImage for the machine it is on, with curl.
- Renamed from update-fedora-rawhide: the binary is update-notifier-tray,
  because Ubuntu already ships a /usr/bin/update-notifier of its own.

* Sat Aug 29 2026 Gabriel <empresagabriel24@gmail.com> - 1.5.0-1
- Support Arch based systems, CachyOS included.
