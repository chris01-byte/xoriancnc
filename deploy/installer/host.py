"""Was der Rechner außer dem Programm selbst braucht: Pakete, Konten, Dienste, Regeln.

Alles davon ist ein Verweis durch ``current``. Deshalb wechselt es zusammen mit der Version,
vorwärts wie zurück. Nur hinzu kommt manchmal etwas, und das darf eine ältere nicht stören.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from installer.computer import Computer, Failure
from installer.releases import CURRENT, PROGRAM, Release

CONFIGURATION: Final = "/etc/xoriancnc"
UNITS: Final = "/etc/systemd/system"
SCREEN: Final = "xorian-screen.service"
SERVICE: Final = "xoriand.service"
SOCKET: Final = "xorian-machine.socket"
_WAY_BACK_UNIT: Final = "xorian-way-back.service"

_PACKAGES: Final = (
    "linuxcnc-uspace",
    # Das Fenster am Rechner. Die vier mit libqt6 verlangt PySide6 selbst nicht.
    *("cage", "seatd", "grim", "libgl1-mesa-dri", "python3-pyside6.qtwebenginewidgets"),
    *("libqt6waylandclient6", "libqt6wlshellintegration6", "libqt6svg6"),
    # Zum Holen und Bauen, und für das Zertifikat beim Zusehen im Netz.
    *("git", "nodejs", "npm", "python3-venv", "openssl"),
)
_REALTIME_KERNEL: Final = "linux-image-realtime"
_QUIETLY: Final = {"DEBIAN_FRONTEND": "noninteractive", "NEEDRESTART_SUSPEND": "1"}

_LINKS: Final[Mapping[str, str]] = {
    f"{UNITS}/{SERVICE}": SERVICE,
    f"{UNITS}/{SOCKET}": SOCKET,
    f"{UNITS}/xorian-machine@.service": "xorian-machine@.service",
    f"{UNITS}/{SCREEN}": SCREEN,
    f"{UNITS}/xorian-usb@.service": "xorian-usb@.service",
    "/etc/udev/rules.d/80-xoriancnc-usb.rules": "80-xoriancnc-usb.rules",
    "/etc/systemd/journald.conf.d/xoriancnc.conf": "xoriancnc.journald",
    "/etc/sysusers.d/xoriancnc.conf": "xoriancnc.sysusers",
    "/etc/tmpfiles.d/xoriancnc.conf": "xoriancnc.tmpfiles",
    "/etc/apt/apt.conf.d/90xoriancnc": "xoriancnc.apt",
    "/etc/needrestart/conf.d/xoriancnc.conf": "xoriancnc.needrestart",
    "/etc/default/grub.d/xoriancnc.cfg": "xoriancnc.grub",
    # So startet systemd sie beim Einschalten.
    f"{UNITS}/multi-user.target.wants/{SERVICE}": SERVICE,
    f"{UNITS}/sockets.target.wants/{SOCKET}": SOCKET,
    f"{UNITS}/multi-user.target.wants/{SCREEN}": SCREEN,
}
"""Ort im System und die Datei dazu in ``deploy/system``."""
_COMMAND: Final = "/usr/local/bin/xoriancnc"

_KIOSK: Final = "xorian-kiosk.service"
_FROM_BEFORE: Final = (
    f"{UNITS}/{_KIOSK}",
    f"{UNITS}/graphical.target.wants/{_KIOSK}",
    "/etc/chromium/policies/managed/xoriancnc.json",
    "/etc/chromium-browser/policies/managed/xoriancnc.json",
    "/etc/systemd/logind.conf.d/xoriancnc.conf",
    f"{CONFIGURATION}/setup-commit",
)
"""Das hat eine Installation von vor Version 0.15 hinterlassen."""
_PACKAGE_LOCKS: Final = (
    "/var/lib/dpkg/lock-frontend",
    "/var/lib/dpkg/lock",
    "/var/lib/apt/lists/lock",
    "/var/cache/apt/archives/lock",
)
_UBUNTU_SECONDS: Final = 1800
"""So lange dürfen die eigenen Updates von Ubuntu dauern. Nach Monaten im Regal sind es viele."""
_LOGIN: Final = "/etc/gdm3/custom.conf"
_LOGIN_BEFORE: Final = f"{_LOGIN}.xoriancnc-backup"
_PROGRAM_BEFORE: Final = "/opt/xoriancnc-before-0.15"


class Host:
    """Der Rechner, auf dem XorianCNC läuft."""

    def __init__(self, computer: Computer) -> None:
        self._computer = computer

    def check(self) -> None:
        """Lehne alles ab, wofür diese Installation nicht gemacht ist.

        Lieber gar nicht als halb: Auf einem anderen Ubuntu fehlen Pakete oder heißen anders.
        """
        values = dict(
            line.split("=", 1)
            for line in (self._computer.read("/etc/os-release") or "").splitlines()
            if "=" in line
        )
        system = values.get("ID", "").strip('"'), values.get("VERSION_ID", "").strip('"')
        if system != ("ubuntu", "26.04"):
            name = values.get("PRETTY_NAME", "etwas Unbekanntes").strip('"')
            raise Failure(f"XorianCNC braucht Ubuntu 26.04. Auf diesem Rechner läuft {name}.")
        if self._computer.run("uname", "-m").strip() != "x86_64":
            raise Failure("XorianCNC braucht einen Rechner mit einem Prozessor von Intel oder AMD.")

    def prepare(self, files: str, *, has_realtime_kernel: bool) -> None:
        """Richte ein, was die Version mit den Dateien in ``files`` braucht. Läuft beliebig oft.

        SAFETY: The rules for apt come first. Otherwise installing the packages restarts services.
        """
        for place in ("/etc/apt/apt.conf.d/90xoriancnc", "/etc/needrestart/conf.d/xoriancnc.conf"):
            if self._computer.target_of(place) is None:
                text = self._computer.read(f"{files}/{_LINKS[place]}")
                self._computer.write(place, text or "")
        self._install(_PACKAGES)
        self._computer.run("systemd-sysusers", f"{files}/xoriancnc.sysusers")
        self._computer.run("systemd-tmpfiles", "--create", f"{files}/xoriancnc.tmpfiles")
        if has_realtime_kernel:
            self._install([_REALTIME_KERNEL])

    def _install(self, wanted: list[str] | tuple[str, ...]) -> None:
        missing = [name for name in wanted if not self._is_installed(name)]
        if not missing:
            return
        self._wait_for_ubuntu()
        self._computer.say(f"Pakete von Ubuntu: {', '.join(missing)}. Das dauert einige Minuten.")
        # Ging der Strom mitten in apt aus, kommt es sonst nie mehr weiter.
        self._computer.run("dpkg", "--configure", "-a", environment=_QUIETLY)
        self._computer.run("apt-get", "update", "-q", environment=_QUIETLY)
        self._computer.run(
            *("apt-get", "install", "-q", "--yes", "--no-install-recommends"),
            *("-o", f"DPkg::Lock::Timeout={_UBUNTU_SECONDS}", *missing),
            environment=_QUIETLY,
        )

    def _wait_for_ubuntu(self) -> None:
        """Nach dem ersten Start holt es selbst Updates und lässt so lange niemanden heran."""
        computer, end = self._computer, self._computer.now() + _UBUNTU_SECONDS
        is_waiting = False
        while any(computer.is_locked(place) for place in _PACKAGE_LOCKS):
            if not is_waiting:
                computer.say(
                    "Ubuntu holt gerade selbst Updates. Es geht weiter, sobald es fertig ist."
                )
                is_waiting = True
            if computer.now() > end:
                raise Failure(
                    "Ubuntu wird mit seinen eigenen Updates nicht fertig. Zuerst den Rechner neu "
                    "starten, dann noch einmal beginnen."
                )
            computer.sleep(2.0)

    def _is_installed(self, package: str) -> bool:
        try:
            said = self._computer.run("dpkg-query", "-W", "-f=${Status}", package)
        except Failure:
            return False
        return said.strip() == "install ok installed"

    def link_up(self) -> None:
        """Lege alle Verweise durch ``current`` an. Was schon richtig ist, bleibt unberührt."""
        for place, name in _LINKS.items():
            self._point(place, f"{CURRENT}/deploy/system/{name}")
        self._point(_COMMAND, f"{CURRENT}/deploy/xoriancnc")

    def _point(self, place: str, target: str) -> None:
        if self._computer.target_of(place) != target:
            self._computer.link(place, target)

    def trust(self, release: Release) -> None:
        """Übernimm, was erst nach einer bestandenen Probezeit gelten darf.

        SAFETY: This unit brings back the old version if the power fails during a trial. So it must
        not come from the version on trial.
        """
        text = self._computer.read(f"{release.folder}/deploy/system/{_WAY_BACK_UNIT}")
        place = f"{UNITS}/{_WAY_BACK_UNIT}"
        if text is not None and self._computer.read(place) != text:
            self._computer.write(place, text)
        self._point(f"{UNITS}/multi-user.target.wants/{_WAY_BACK_UNIT}", place)
        self._computer.run("systemctl", "daemon-reload")

    def apply_rules(self) -> None:
        """Lass gelten, was nicht von selbst neu gelesen wird. Spätestens der nächste Start tut es.

        Deshalb scheitert daran nichts: Die neue Version läuft da schon.
        """
        commands = [
            ("udevadm", "control", "--reload"),
            ("systemctl", "restart", "systemd-journald.service"),
        ]
        if self._computer.path("/usr/sbin/update-grub").exists():
            commands.append(("update-grub",))
        for command in commands:
            try:
                self._computer.run(*command)
            except Failure as failure:
                self._computer.say(f"Gilt erst nach einem Neustart: {failure}")

    # ---- Bildschirm und Kernel -----------------------------------------------------------------

    @property
    def has_desktop(self) -> bool:
        """Melde, ob hier gerade eine grafische Anmeldung läuft."""
        return self._computer.succeeds(
            "systemctl", "is-active", "--quiet", "display-manager.service"
        )

    def leave_the_desktop(self) -> None:
        """Ab dem nächsten Einschalten gehört der Bildschirm der Steuerung."""
        self._computer.run("systemctl", "set-default", "multi-user.target")

    @property
    def runs_realtime_kernel(self) -> bool:
        """Melde, ob der Echtzeitkernel schon läuft."""
        return self._computer.run("uname", "-r").strip().endswith("-realtime")

    # ---- Eine Installation von vor Version 0.15 ------------------------------------------------

    @property
    def is_from_before(self) -> bool:
        """Melde, ob hier noch eine Installation von vor Version 0.15 eingerichtet ist."""
        unit = f"{UNITS}/{SERVICE}"
        is_old = self._computer.path(unit).exists() and self._computer.target_of(unit) is None
        return is_old or self._computer.path(f"{PROGRAM}/.git").exists()

    def leave_what_was_before(self) -> None:
        """Nimm sie außer Betrieb. Ihre Daten bleiben, und ihr Programm liegt danach daneben."""
        computer = self._computer
        computer.say("Hier läuft noch eine ältere Installation. Ihre Daten bleiben erhalten.")
        for unit in (_KIOSK, SERVICE):
            computer.succeeds("systemctl", "disable", "--now", unit)
        for place in _FROM_BEFORE:
            computer.remove(place)
        login = computer.read(_LOGIN_BEFORE)
        if login is not None:
            computer.write(_LOGIN, login)  # Niemand meldet sich mehr von selbst am Desktop an.
            computer.remove(_LOGIN_BEFORE)
        if computer.path(f"{PROGRAM}/.git").exists():
            computer.move(PROGRAM, _PROGRAM_BEFORE)
            computer.say(f"Ihr Programm liegt jetzt in {_PROGRAM_BEFORE} und kann weg.")
        computer.remove(f"{UNITS}/{SERVICE}")
        computer.run("systemctl", "daemon-reload")
