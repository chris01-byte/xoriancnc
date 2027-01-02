"""Umschalten zwischen Versionen, mit Probezeit und Rückweg."""

from __future__ import annotations

import tarfile
from collections.abc import Callable, Mapping
from contextlib import suppress
from typing import IO, Any, Final

from installer import builder, source
from installer.computer import Computer, Failure
from installer.host import SCREEN, SERVICE, SOCKET, Host
from installer.releases import PROGRAM, Release, Releases, Trial

DATA: Final = "/var/lib/xoriancnc"
BACKUPS: Final = "/var/backups/xoriancnc"
BACKUP_SUFFIX: Final = ".xoriancnc.tar.gz"
_FAILED_UPDATE: Final = f"{PROGRAM}/update-failed.txt"
"""Den Text darin zeigt der Service, bis ein Update gelingt."""
_SETTINGS: Final = "/etc/xoriancnc/service.env"
_HAL_LINES: Final = "/etc/xoriancnc/custom.hal"
_LARGEST_HAL_LINES: Final = 256 * 1024
_TRIAL_SECONDS: Final = 60.0
_ENDS_WITHIN_SECONDS: Final = 75.0
_REFUSES_WITHIN_SECONDS: Final = 4.0
_KEEPS_BACKUPS: Final = 10
_LINUXCNC: Final = "xorian-machine@*.service"
_RESTS: Final = frozenset({"off", "estop", "failed"})

_NOT_OFF: Final = (
    "Die Maschine ist nicht ausgeschaltet. Zuerst am Bildschirm „Stopp“ und dann „Maschine "
    "ausschalten“ drücken, danach noch einmal."
)


class Updates:
    """Was sich an der Version dieses Rechners ändern lässt."""

    def __init__(self, computer: Computer) -> None:
        self._computer = computer
        self.releases = Releases(computer)
        self.host = Host(computer)

    # ---- Installieren und aktualisieren --------------------------------------------------------

    def install(self, folder: str, arguments: str, *, has_realtime_kernel: bool) -> None:
        """Richte den Rechner ein und lass die Version aus ``folder`` gelten.

        ``arguments`` bekommt der Service zusätzlich. Leer bleibt es, wie es war.
        """
        self.host.check()
        self._begin()
        tree = source.here(self._computer, folder)
        self.host.prepare(f"{folder}/deploy/system", has_realtime_kernel=has_realtime_kernel)
        if self.host.is_from_before:
            self._end_the_old_one()
        release = self._ready(tree)
        if arguments:
            self._computer.write(_SETTINGS, f"XORIAN_ARGUMENTS={arguments}\n")
        self._switch_to(release)
        source.remember(self._computer, tree.source)
        self.host.apply_rules()

    def update(self) -> bool:
        """Hole die neueste Version und lass sie gelten. Melde, ob es eine neue gab."""
        current = self._require_current()
        self._begin()
        current = self._require_current()
        folder = f"{PROGRAM}/.fetched"
        self._computer.remove(folder)
        try:
            tree = source.fetch(self._computer, source.remembered(self._computer), folder)
            if tree.commit == current.commit:
                source.remember(self._computer, tree.source)
                return False
            self._computer.say(f"Neu ist Version {tree.version} aus {tree.source.branch}.")
            # Was die neue Version am Rechner braucht, weiß nur sie selbst.
            self._computer.run(
                *("python3", str(self._computer.path(f"{folder}/deploy/xoriancnc"))),
                *("prepare", str(self._computer.path(folder))),
                shows=True,
            )
            release = self._ready(tree)
        except Failure as failure:
            raise Failure(f"{failure}\n\nEs läuft weiter Version {current.name}.") from failure
        finally:
            self._computer.remove(folder)
        self._switch_to(release)
        source.remember(self._computer, tree.source)
        self.host.apply_rules()
        return True

    def roll_back(self, agrees: Callable[[str], bool]) -> Release:
        """Geh auf die Version davor zurück. ``agrees`` fragt, falls dabei Daten verloren gehen."""
        self._require_current()
        self._begin()
        current = self._require_current()
        target, data = self.releases.previous(), None
        if target is None or target.name == current.name:
            raise Failure("Auf diesem Rechner lief noch keine andere Version.")
        if target.data_format < current.data_format:
            data = self._backup_before(current)
            if data is None:
                raise Failure(
                    f"Version {target.name} versteht die Daten von heute nicht, und die Sicherung "
                    "von damals gibt es nicht mehr."
                )
            question = (
                f"Version {target.name} versteht die Daten von heute nicht. Dann gelten die aus "
                f"{data}, also Nullpunkte, Werkzeuge, Profile und Programme von damals. Zurück?"
            )
            if not agrees(question):
                raise Failure("Es bleibt alles, wie es ist.")
        self._switch_to(target, data=data)
        return target

    def start_anew(self) -> None:
        """Lass den Service neue Einstellungen lesen.

        SAFETY: Only with the machine off, like everywhere. What somebody has set here can wait.
        """
        try:
            self._end_the_service()
        except Failure as failure:
            raise Failure(
                "Es ist eingerichtet, gilt aber erst nach dem nächsten Start des Service, "
                f"spätestens nach dem Einschalten des Rechners. {failure}"
            ) from failure
        self._start()

    def _begin(self) -> None:
        """Lehne ab, solange die Maschine an ist, und räume einen abgebrochenen Versuch auf.

        SAFETY: Building a version keeps the computer busy. Nobody does that while it is milling.
        Whether the service may end, it decides itself later (``_end_the_service``).
        """
        self.refuse_unless_off()
        if self.releases.way_back() is not None:
            self._computer.say("Das letzte Update kam nicht bis zum Ende.")
            self._end_the_service()
            self.go_back("Es brach mittendrin ab.")
        self.releases.remove_unfinished()

    def _ready(self, tree: source.Tree) -> Release:
        """Nenne die fertige Version zu diesem Quelltext und baue sie, falls es sie nicht gibt."""
        known = [release for release in self.releases.all() if release.commit == tree.commit]
        release = known[0] if known else builder.build(self._computer, tree)
        if self._has_data:
            self._computer.say("Passt sie zu den gespeicherten Daten?")
            self._ask_the_service(release, "--check")
        return release

    def _require_current(self) -> Release:
        current = self.releases.current()
        if current is None:
            raise Failure("XorianCNC ist noch nicht installiert. Zuerst deploy/install.sh starten.")
        return current

    # ---- Umschalten ----------------------------------------------------------------------------

    def _switch_to(self, new: Release, *, data: str | None = None) -> None:
        """Lass ``new`` gelten, falls sie sich bewährt, sonst wieder die davor.

        ``data`` ist eine Sicherung, deren Daten dann ebenfalls gelten.
        """
        computer, old = self._computer, self.releases.current()
        before = computer.health()
        if old is not None:
            self.host.trust(old)  # Den Weg zurück nach einem Stromausfall muss es vorher geben.
        with computer.undisturbed():
            self._end_the_service()
            try:
                backup = self._save_data(old or new, f"vor-{new.name}")
                if old is not None and old.name != new.name:
                    self.releases.begin_trial(Trial(old.name, new.name, backup))
            except BaseException:
                self._start()
                raise
            try:
                if data is not None:
                    self._restore(new, data)
                self.releases.choose(new)  # Bis hierher gilt die alte, ab hier die neue.
                self.host.link_up()
                computer.run("systemctl", "daemon-reload")
                self._start()
                computer.say("Die neue Version hat jetzt eine Minute Zeit, sich zu bewähren.")
                problem = self._problem_of(new, before)
            except Failure as failure:
                problem = str(failure)
            if problem is not None:
                self._give_up(old, problem)
            self.releases.pass_trial()
            self.host.trust(new)
            computer.remove(_FAILED_UPDATE)
        self.releases.tidy_up()

    def _give_up(self, old: Release | None, problem: str) -> None:
        if old is None or self.releases.way_back() is None:
            raise Failure(f"{problem} Mehr steht in: journalctl -u {SERVICE} -n 50")
        self.go_back(problem)
        raise Failure(f"{problem} Es läuft wieder Version {old.name}.")

    def _problem_of(self, new: Release, before: Mapping[str, Any] | None) -> str | None:
        """Warte, bis die neue Version so bereit ist wie die alte, und sage sonst, was fehlt.

        War die Steuerung vorher schon ausgefallen, etwa weil die Karte keinen Strom hat, kann auch
        die neue nicht mehr.
        """
        before = before or {}
        end = self._computer.now() + _TRIAL_SECONDS
        while True:
            problem = self._problem_in(self._computer.health(), new, before)
            if problem is None or self._computer.now() > end:
                return problem
            self._computer.sleep(1.0)

    @staticmethod
    def _problem_in(
        health: Mapping[str, Any] | None, new: Release, before: Mapping[str, Any]
    ) -> str | None:
        if health is None:
            return "Die neue Version antwortet nicht."
        if health.get("release", new.name) != new.name:
            return f"Es antwortet noch Version {health['release']}."
        if health["activity"] not in _RESTS | {"starting"}:
            return None  # Jemand hat die Maschine schon eingeschaltet. Dann geht alles.
        if health["linuxcnc"] == "starting":
            return "Die Steuerung wird mit der neuen Version nicht fertig."
        if before.get("linuxcnc") == "connected" and health["linuxcnc"] != "connected":
            cause = health["cause"] or ""
            return f"Die Steuerung startet mit der neuen Version nicht. {cause}".strip()
        if before.get("has_screen") and not health["has_screen"]:
            # SAFETY: Without the window there is no „Stopp“ at the machine.
            return "Der Bildschirm der Maschine bleibt mit der neuen Version leer."
        return None

    def go_back(self, reason: str, *, starts: bool = True) -> None:
        """Lass wieder die Version von vor dem Versuch gelten. Läuft beliebig oft.

        SAFETY: The link to the way back goes last. If the power fails in between, the next start
        does all of this again.
        """
        computer, old, trial = self._computer, self.releases.way_back(), self.releases.trial()
        if old is None:
            return
        if starts:
            for unit in (SCREEN, SERVICE):
                with suppress(Failure):
                    computer.run("systemctl", "stop", unit)
            self._waits_for_linuxcnc()
        tried = next((r for r in self.releases.all() if trial and r.name == trial.new), None)
        if trial is not None and trial.backup and tried and tried.data_format != old.data_format:
            self._restore(old, trial.backup)
        self.releases.choose(old)
        self.host.link_up()
        computer.run("systemctl", "daemon-reload")
        computer.write(
            _FAILED_UPDATE,
            f"Der Wechsel zu Version {trial.new if trial else '?'} ist gescheitert. {reason} "
            f"Es läuft wieder Version {old.name}.\n",
        )
        self.releases.end_trial()
        if starts:
            self._start()

    # ---- Dienste -------------------------------------------------------------------------------

    def refuse_unless_off(self) -> None:
        """Lehne ab, solange die Maschine eingeschaltet ist."""
        health = self._computer.health()
        if health is not None and (health["activity"] or health["linuxcnc"]) not in _RESTS:
            raise Failure(_NOT_OFF)

    def _end_the_service(self) -> None:
        """Beende den Service, aber nur bei ausgeschalteter Maschine.

        SAFETY: The service decides that itself, in one step with no longer accepting anything.
        Whoever looks from outside always sees what was true a moment ago.
        """
        computer = self._computer
        if self._is_active(SERVICE) and self._linuxcnc_runs:
            computer.run("systemctl", "kill", "--signal=SIGUSR1", "--kill-whom=main", SERVICE)
            began = computer.now()
            while self._is_active(SERVICE):
                waited = computer.now() - began
                if waited > _REFUSES_WITHIN_SECONDS and computer.health() is not None:
                    raise Failure(_NOT_OFF)
                if waited > _ENDS_WITHIN_SECONDS:
                    raise Failure(
                        "Der Service antwortet nicht und endet nicht. Steht die Maschine wirklich "
                        f"und auch die Spindel, eingeben: sudo systemctl stop {SERVICE} und "
                        "danach noch einmal beginnen. Geändert ist nichts."
                    )
                computer.sleep(0.5)
        # Ohne LinuxCNC bewegt sich nichts. Auch eine kaputte Version lässt sich so ersetzen.
        if self._is_known(SERVICE):
            computer.run("systemctl", "stop", SERVICE)
        if not self._waits_for_linuxcnc():
            self._start()
            raise Failure("LinuxCNC endet nicht. Zuerst den Rechner neu starten.")

    def _end_the_old_one(self) -> None:
        """Beende eine Installation von vor LP-15 und stelle ihr Programm beiseite.

        Sie versteht die Bitte aus ``_end_the_service`` noch nicht.
        """
        if self._is_active(SERVICE) and self._computer.health() is None:
            raise Failure(_NOT_OFF)
        self.refuse_unless_off()
        self.host.leave_what_was_before()

    @property
    def _linuxcnc_runs(self) -> bool:
        states = "--state=active,activating,deactivating"
        listed = self._computer.run("systemctl", "list-units", "--no-legend", states, _LINUXCNC)
        return bool(listed.strip())

    def _waits_for_linuxcnc(self) -> bool:
        end = self._computer.now() + _ENDS_WITHIN_SECONDS
        while self._linuxcnc_runs:
            if self._computer.now() > end:
                return False
            self._computer.sleep(0.5)
        return True

    def _is_active(self, unit: str) -> bool:
        return self._computer.succeeds("systemctl", "is-active", "--quiet", unit)

    def _is_known(self, unit: str) -> bool:
        """Vor der ersten Installation gibt es nichts zu beenden. systemd hielte das für falsch."""
        show = ("systemctl", "show", "--property=LoadState", "--value", unit)
        return self._computer.run(*show).strip() != "not-found"

    def _start(self) -> None:
        """Starte alles neu. Was schon lief, liefe sonst mit der alten Version weiter."""
        self._computer.run("systemctl", "restart", SOCKET)
        self._computer.run("systemctl", "restart", "--no-block", SERVICE)
        if self.host.has_desktop:
            self.host.leave_the_desktop()  # Der Bildschirm gehört erst nach dem Neustart uns.
        else:
            self._computer.run("systemctl", "restart", "--no-block", SCREEN)

    # ---- Daten ---------------------------------------------------------------------------------

    @property
    def _has_data(self) -> bool:
        return self._computer.path(f"{DATA}/.xoriancnc/profiles").is_dir()

    def _ask_the_service(
        self,
        release: Release,
        *arguments: str,
        output: IO[bytes] | None = None,
        source: IO[bytes] | None = None,
    ) -> str:
        """Lass den Service dieser Version etwas mit den Daten tun, unter seinem eigenen Konto."""
        return self._computer.run(
            *("runuser", "-u", "xorian", "--", "env", f"HOME={DATA}"),
            *(release.python, "-m", "xoriand", *arguments),
            folder=release.folder,
            output=output,
            source=source,
        )

    def save_data(self) -> str | None:
        """Sichere alles nach ``/var/backups/xoriancnc`` und nenne die Datei."""
        return self._save_data(self._require_current(), "von-hand")

    def _save_data(self, release: Release, kind: str) -> str | None:
        if not self._has_data:
            return None
        computer = self._computer
        now = computer.date().strftime("%Y-%m-%d-%H%M%S")
        place = f"{BACKUPS}/{now}-{kind}{BACKUP_SUFFIX}"
        computer.make_folder(BACKUPS, 0o700)
        with computer.new_file(place, 0o600) as file:
            self._ask_the_service(release, "--backup", "-", output=file)
        computer.say(f"Alle Daten sind gesichert: {place}")
        for old in self.backups[:-_KEEPS_BACKUPS]:
            computer.remove(f"{BACKUPS}/{old}")
        return place

    @property
    def backups(self) -> list[str]:
        """Nenne alle Sicherungen auf diesem Rechner, die älteste zuerst."""
        folder = self._computer.path(BACKUPS)
        return sorted(path.name for path in folder.glob(f"*{BACKUP_SUFFIX}"))

    def _backup_before(self, release: Release) -> str | None:
        found = [
            name for name in self.backups if name.endswith(f"-vor-{release.name}{BACKUP_SUFFIX}")
        ]
        return f"{BACKUPS}/{found[-1]}" if found else None

    def _restore(self, release: Release, place: str) -> str:
        with self._computer.path(place).open("rb") as file:
            self._ask_the_service(release, "--restore-check", "-", source=file)
        return self._ask_the_service(release, "--restore-now")

    def restore(self, place: str, agrees: Callable[[str], bool]) -> str:
        """Spiele eine Sicherung zurück. Vorher sieht jemand, was sich ändert."""
        release = self._require_current()
        with self._computer.path(place).open("rb") as file:
            told = self._ask_the_service(release, "--restore-check", "-", source=file)
        self._computer.say(told.strip())
        if not agrees("Zurückspielen?"):
            raise Failure("Es bleibt alles, wie es ist.")
        lines = self._hal_lines_in(place)
        if lines in (None, self._computer.read(_HAL_LINES)) or not agrees(
            f"In der Sicherung stehen andere eigene HAL-Zeilen als auf diesem Rechner:\n\n{lines}\n"
            "Sie greifen direkt in die Steuerung ein. Auch diese zurückspielen?"
        ):
            lines = None
        with self._computer.undisturbed():
            self._end_the_service()
            try:
                # Noch einmal: Der Service kann beim Beenden zuletzt etwas geschrieben haben.
                said = self._restore(release, place).strip()
                if lines is not None:
                    self._computer.write(_HAL_LINES, lines)
                return said
            finally:
                self._start()

    def _hal_lines_in(self, place: str) -> str | None:
        """Lies die eigenen HAL-Zeilen aus einer Sicherung, die der Service schon geprüft hat.

        Er selbst darf sie nicht zurückspielen: Was darin steht, lädt LinuxCNC ohne Nachfrage.
        """
        try:
            with tarfile.open(self._computer.path(place), "r:gz") as archive:
                file = archive.extractfile("etc/custom.hal")
                return None if file is None else file.read(_LARGEST_HAL_LINES).decode("utf-8")
        except (KeyError, OSError, tarfile.TarError, UnicodeDecodeError):
            return None  # Es gibt keine.
