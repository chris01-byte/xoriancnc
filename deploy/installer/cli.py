"""Die Befehle von ``xoriancnc``."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from installer import card_port
from installer.computer import Computer, Failure
from installer.host import SERVICE
from installer.updates import BACKUPS, DATA, Updates

_STATES: Final = {"connected": "bereit", "starting": "startet", "failed": "ausgefallen"}


def main(arguments: Sequence[str] | None = None, computer: Computer | None = None) -> int:
    """Führe einen Befehl aus. Ein Fehler kostet nie mehr als eine verständliche Zeile."""
    options = _parser().parse_args(arguments)
    computer = computer or Computer()
    if os.geteuid() != 0:
        print("Das braucht Rechte am System: sudo xoriancnc …", file=sys.stderr)
        return 1
    try:
        return _carry_out(options, computer)
    except Failure as failure:
        print(f"xoriancnc: {failure}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAbgebrochen. Noch einmal beginnen geht jederzeit.", file=sys.stderr)
        return 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xoriancnc", description="XorianCNC auf diesem Rechner einrichten und pflegen."
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="BEFEHL")
    commands.add_parser("status", help="Was läuft hier, und wie geht es ihm?")
    commands.add_parser("update", help="Auf die neueste Version umschalten.")
    commands.add_parser("rollback", help="Auf die Version davor zurückgehen.")
    backup = commands.add_parser("backup", help="Alle Daten sichern.")
    backup.add_argument("file", nargs="?", type=_absolute, help=f"sonst nach {BACKUPS}")
    restore = commands.add_parser("restore", help="Eine Sicherung zurückspielen.")
    restore.add_argument("file", type=_absolute)
    port = commands.add_parser(
        "card-port", help="Den Netzwerkanschluss für die Mesa-Karte einrichten."
    )
    port.add_argument("--card", default=card_port.USUAL_CARD, help="Adresse der Karte")
    commands.add_parser("lan-access", help="Anderen Geräten im Netz das Zusehen erlauben.")
    commands.add_parser("show-link", help="Adresse für ein zweites Fenster an diesem Rechner.")
    install = commands.add_parser("install", help="Aus diesem Ordner einrichten.")
    install.add_argument("--profile", type=_absolute, help="Maschinenprofil für den ersten Start")
    install.add_argument(
        "--without-realtime-kernel",
        action="store_true",
        help="Nur zum Ausprobieren mit dem Simulator.",
    )
    # Diese beiden ruft das Werkzeug selbst auf.
    prepare = commands.add_parser("prepare")
    prepare.add_argument("folder")
    commands.add_parser("go-back")
    return parser


def _absolute(place: str) -> Path:
    """Nenne den Ort so, dass er von überall aus stimmt."""
    return Path(place).resolve()


def _carry_out(options: argparse.Namespace, computer: Computer) -> int:
    updates = Updates(computer)
    match options.command:
        case "status":
            _tell_status(updates, computer)
        case "show-link":
            _hand_over(updates, computer)
        case "lan-access":
            current = updates.releases.current()
            folder = current.folder if current else str(Path(__file__).resolve().parents[2])
            computer.run("python3", f"{folder}/deploy/configure-lan-access.py", shows=True)
            if current is not None:
                updates.start_anew()
        case "card-port":
            updates.refuse_unless_off()

            def choose(ports: list[card_port.Port]) -> card_port.Port:
                port = _choose_port(ports)
                # SAFETY: netplan sets the ports up anew. In the middle of a move the card would
                # fall silent, and somebody may have switched the machine on in the meantime.
                updates.refuse_unless_off()
                return port

            computer.say(card_port.set_up(computer, options.card, choose))
        case "prepare":
            files = f"{options.folder}/deploy/system"
            updates.host.prepare(files, has_realtime_kernel=updates.host.runs_realtime_kernel)
        case "go-back":
            # Ruft systemd beim Einschalten auf, bevor etwas davon startet.
            updates.go_back("Der Rechner ging dabei aus.", starts=False)
        case _:
            with computer.alone():
                _change(options, updates, computer)
    return 0


def _change(options: argparse.Namespace, updates: Updates, computer: Computer) -> None:
    match options.command:
        case "install":
            _install(options, updates, computer)
        case "update":
            if updates.update():
                current = updates.releases.current()
                computer.say(f"Jetzt läuft Version {current.name if current else '?'}.")
            else:
                computer.say("Es gibt nichts Neues.")
        case "rollback":
            release = updates.roll_back(computer.asks)
            computer.say(f"Jetzt läuft wieder Version {release.name}.")
        case "backup":
            place = updates.save_data()
            if place is None:
                raise Failure("Es gibt noch nichts zu sichern.")
            if options.file is not None:
                target = options.file / Path(place).name if options.file.is_dir() else options.file
                computer.run("cp", str(computer.path(place)), str(target))
                computer.sync()
                computer.say(f"Und dort: {target}")
        case "restore":
            computer.say(updates.restore(str(options.file), computer.asks))


def _install(options: argparse.Namespace, updates: Updates, computer: Computer) -> None:
    arguments = ""
    if options.profile is not None:
        profile = options.profile
        if not profile.is_file():
            raise Failure(f"{profile} gibt es nicht.")
        # Der Service darf in kein Benutzerverzeichnis sehen.
        place = f"/etc/xoriancnc/{profile.name}"
        computer.write(place, profile.read_text(encoding="utf-8"))
        arguments = f"--profile {place}"
    folder = str(Path(__file__).resolve().parents[2])
    has_kernel = not options.without_realtime_kernel
    updates.install(folder, arguments, has_realtime_kernel=has_kernel)
    current = updates.releases.current()
    computer.say(f"\nXorianCNC ist eingerichtet, Version {current.name if current else '?'}.")
    if (has_kernel and not updates.host.runs_realtime_kernel) or updates.host.has_desktop:
        computer.say("Jetzt den Rechner neu starten: sudo reboot")
        computer.say("Danach zeigt der Bildschirm die Steuerung.")
    computer.say("Zur Textanzeige kommt man mit Strg+Alt+F2. Alle Befehle nennt: xoriancnc --help")


def _tell_status(updates: Updates, computer: Computer) -> None:
    current = updates.releases.current()
    if current is None:
        raise Failure("XorianCNC ist noch nicht installiert.")
    previous = updates.releases.previous()
    computer.say(f"Version:       {current.name}")
    computer.say(f"Davor:         {previous.name if previous else 'keine'}")
    health = computer.health()
    if health is None:
        computer.say(f"Service:       antwortet nicht, siehe journalctl -u {SERVICE} -n 50")
    else:
        computer.say("Service:       läuft")
        computer.say(f"Steuerung:     {_STATES[health['linuxcnc']]}")
        if health["cause"]:
            computer.say(f"               {health['cause']}")
        connected = "verbunden" if health["has_screen"] else "nicht verbunden"
        computer.say(f"Bildschirm:    {connected}")
    kernel = "ja" if updates.host.runs_realtime_kernel else "nein, eine echte Karte braucht ihn"
    computer.say(f"Echtzeitkernel: {kernel}")
    computer.say(f"Letzte Sicherung: {(updates.backups or ['keine'])[-1]}")


def _hand_over(updates: Updates, computer: Computer) -> None:
    current = updates.releases.current()
    if current is None:
        raise Failure("XorianCNC ist noch nicht installiert.")
    computer.run(
        *("runuser", "-u", "xorian", "--", "env", f"HOME={DATA}"),
        *(current.python, "-m", "xoriand", "--show-link"),
        folder=current.folder,
        shows=True,
    )


def _choose_port(ports: list[card_port.Port]) -> card_port.Port:
    print("An welchem Anschluss steckt die Karte?")
    for number, port in enumerate(ports, start=1):
        print(f"  {number}  {port.told}")
    answer = input("Nummer: ").strip() if sys.stdin.isatty() else ""
    if not answer.isdigit() or not 1 <= int(answer) <= len(ports):
        raise Failure("Eingerichtet ist nichts.")
    return ports[int(answer) - 1]
