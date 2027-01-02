#!/usr/bin/env python3
"""Spiele an einem frischen Ubuntu durch, was ein Betreiber mit dem Rechner seiner Maschine tut.

Installieren, neu starten, ansehen, aktualisieren, zurückgehen, sichern, und dazu alles, was dabei
schiefgehen kann: eine eingeschaltete Maschine, eine kaputte Version, ein Stromausfall mittendrin.
Der Rechner ist eine virtuelle Maschine, sonst ist nichts nachgebildet (ADR-0033).

Aufruf: ``installation_check.py ABBILD ORDNER``. Das Abbild ist das Cloud-Abbild von Ubuntu Server
26.04, im Ordner entsteht alles andere. Braucht KVM, ``qemu-system-x86``, ``qemu-utils``,
``genisoimage`` und ``ssh``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Final, Protocol

REPOSITORY: Final = Path(__file__).resolve().parents[1]
_SSH_PORT: Final = 2222
_PROGRAMS: Final = "/var/lib/xoriancnc/.xoriancnc/programs"
_PROGRAM: Final = f"{_PROGRAMS}/werkstueck.ngc"
_CARD_PORT: Final = "192.168.1.1/24"
_CLONE: Final = "xoriancnc"
_SOURCE: Final = "/srv/xoriancnc"
_TOOL: Final = "sudo xoriancnc"


class CheckError(Exception):
    """Etwas ist nicht so, wie es sein soll."""


class Machine(Protocol):
    """Der Rechner, an dem alles geschieht."""

    def start(self) -> None:
        """Schalte ihn ein und warte, bis er antwortet."""

    def cut_power(self) -> None:
        """Zieh den Stecker."""

    def run(self, command: str, *, fails: bool = False, within_seconds: float = 600.0) -> str:
        """Gib etwas ein und nenne die Ausgabe. ``fails``: Es muss scheitern."""

    def picture(self) -> bytes | None:
        """Fotografiere den Bildschirm (PPM), ``None``, wenn es keinen gibt."""

    def keep_picture(self, name: str) -> None:
        """Hebe ein Foto für Menschen auf."""

    def plug_in(self, stick: Path) -> None:
        """Steck einen USB-Stick hinein."""

    def pull_out(self) -> None:
        """Zieh ihn wieder heraus."""


class VirtualMachine:
    """Ein Ubuntu in QEMU, mit Bildschirm und USB-Anschluss."""

    def __init__(self, image: Path, folder: Path) -> None:
        self._folder = folder
        self._disk, self._seed = folder / "platte.qcow2", folder / "seed.iso"
        self._key, self._monitor = folder / "schluessel", folder / "monitor"
        self._process: subprocess.Popen[bytes] | None = None
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():
            old.unlink()
        _call("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self._key))
        backing = ["-F", "qcow2", "-b", str(image.resolve())]
        _call("qemu-img", "create", "-q", "-f", "qcow2", *backing, str(self._disk), "24G")
        public = self._key.with_suffix(".pub").read_text("utf-8").strip()
        (folder / "user-data").write_text(
            f"#cloud-config\nusers:\n  - name: betreiber\n    shell: /bin/bash\n"
            f"    sudo: ALL=(ALL) NOPASSWD:ALL\n    ssh_authorized_keys: [{public}]\n",
            encoding="utf-8",
        )
        (folder / "meta-data").write_text("instance-id: maschine\n", encoding="utf-8")
        data = [str(folder / name) for name in ("user-data", "meta-data")]
        _call(
            *("genisoimage", "-quiet", "-output", str(self._seed)),
            *("-volid", "cidata", "-joliet", "-rock", *data),
        )

    def start(self) -> None:
        self._monitor.unlink(missing_ok=True)
        with (self._folder / "seriell.txt").open("ab") as serial:
            self._process = subprocess.Popen(
                [
                    *("qemu-system-x86_64", "-machine", "q35,accel=kvm", "-cpu", "host"),
                    *("-m", "4096", "-smp", str(min(4, os.cpu_count() or 1))),
                    *("-drive", f"file={self._disk},if=virtio,cache=writeback"),
                    *("-drive", f"file={self._seed},if=virtio,media=cdrom,readonly=on"),
                    *("-nic", f"user,model=virtio,hostfwd=tcp:127.0.0.1:{_SSH_PORT}-:22"),
                    # Der zweite Anschluss ist für die Karte. Es hängt keine daran.
                    *("-nic", "user,model=virtio,restrict=on"),
                    *("-vga", "none", "-device", "virtio-vga,xres=1280,yres=800"),
                    *("-device", "qemu-xhci", "-display", "none", "-serial", "stdio"),
                    *("-monitor", f"unix:{self._monitor},server,nowait"),
                ],
                stdin=subprocess.DEVNULL,
                stdout=serial,
                stderr=serial,
            )
        _until("der Rechner antwortet", 300.0, lambda: self._answers())

    def _answers(self) -> bool:
        assert self._process is not None
        if self._process.poll() is not None:
            raise CheckError("QEMU hat sich beendet.")
        return self._ssh("true", 10.0).returncode == 0

    def cut_power(self) -> None:
        assert self._process is not None
        self._process.kill()
        self._process.wait()

    def run(self, command: str, *, fails: bool = False, within_seconds: float = 600.0) -> str:
        result = self._ssh(command, within_seconds)
        said = result.stdout.decode("utf-8", "replace")
        if bool(result.returncode) is not fails:
            wanted = "sollte scheitern" if fails else f"scheitert mit {result.returncode}"
            raise CheckError(f"„{command}“ {wanted}:\n{said[-3000:]}")
        return said

    def feed(self, command: str, source: IO[bytes]) -> None:
        """Gib einem Befehl diese Datei als Eingabe."""
        result = self._ssh(command, 300.0, source)
        if result.returncode:
            raise CheckError(f"„{command}“ scheitert:\n{result.stdout.decode(errors='replace')}")

    def _ssh(
        self, command: str, seconds: float, source: IO[bytes] | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        options = ["-i", str(self._key), "-p", str(_SSH_PORT), "-o", "LogLevel=ERROR"]
        for option in (
            *("StrictHostKeyChecking=no", "UserKnownHostsFile=/dev/null", "ConnectTimeout=5"),
            *("ServerAliveInterval=5", "BatchMode=yes"),
        ):
            options += ["-o", option]
        try:
            return subprocess.run(
                ["ssh", *options, "betreiber@127.0.0.1", command],
                stdin=source or subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise CheckError(f"„{command}“ kommt in {seconds:.0f} s zu keinem Ende.") from error

    def _tell_monitor(self, *lines: str) -> None:
        with socket.socket(socket.AF_UNIX) as monitor:
            monitor.connect(str(self._monitor))
            monitor.settimeout(10.0)
            for line in lines:
                _read_until_prompt(monitor)
                monitor.sendall(f"{line}\n".encode())
            _read_until_prompt(monitor)

    def picture(self) -> bytes:
        place = self._folder / "bildschirm.ppm"
        place.unlink(missing_ok=True)
        self._tell_monitor(f"screendump {place}")
        return place.read_bytes()

    def keep_picture(self, name: str) -> None:
        self._tell_monitor(f"screendump {self._folder / name}.png -f png")

    def plug_in(self, stick: Path) -> None:
        self._tell_monitor(
            f"drive_add 0 if=none,id=stick,format=raw,file={stick}",
            "device_add usb-storage,drive=stick,id=usb,removable=on",
        )

    def pull_out(self) -> None:
        self._tell_monitor("device_del usb")


def _read_until_prompt(monitor: socket.socket) -> None:
    said = b""
    while not said.endswith(b"(qemu) "):
        part = monitor.recv(4096)
        if not part:
            raise CheckError("QEMU hat sich beendet.")
        said += part


def _call(*command: str) -> None:
    subprocess.run(command, check=True)


def _until(what: str, seconds: float, condition: Callable[[], object]) -> float:
    """Warte, bis etwas zutrifft, und nenne, wie lange es gedauert hat."""
    began = time.monotonic()
    while not condition():
        if time.monotonic() - began > seconds:
            raise CheckError(f"Nach {seconds:.0f} s gilt noch nicht: {what}.")
        time.sleep(0.5)
    return time.monotonic() - began


# ---- Die Versionen -------------------------------------------------------------------------------

_CHANGES: Final[Mapping[str, tuple[str, str, str]]] = {
    "gut": ("", "", ""),
    # Der Service startet, aber niemand hört mehr zu.
    "stumm": (
        "service/src/xoriand/app.py",
        "^async def run_service(.*",
        "async def run_service(*_, **__):\\n    raise RuntimeError\\n\\n\\nasync def _never(",
    ),
    "ohne-steuerung": (
        "service/src/core/machine/__main__.py",
        "^def main(",
        "raise RuntimeError\\n\\n\\ndef main(",
    ),
    "leerer-bildschirm": (
        "ui/src/main.tsx",
        "^restoreTheme();",
        "if (rootElement.id) throw new Error();\\nrestoreTheme();",
    ),
}
"""Womit eine Version kaputtgeht: Datei, Stelle und was stattdessen dort steht."""


@dataclass
class Check:
    """Der Ablauf und was sich dabei gemerkt werden muss."""

    machine: Machine
    has_screen: bool = True
    is_computer: bool = True
    """Ein ganzer Rechner mit eigenem Kernel, nicht nur ein Container."""
    began: float = 0.0

    # ---- Helfer ------------------------------------------------------------------------------

    def _say(self, text: str) -> None:
        print(f"[{time.monotonic() - self.began:6.0f} s] {text}", flush=True)

    def _sudo(self, command: str) -> str:
        return self.machine.run(f"sudo bash -c {shlex.quote(command)}")

    def health(self) -> dict[str, Any] | None:
        """Frage den Service."""
        said = self.machine.run("curl -s --max-time 3 http://127.0.0.1:8400/api/v1/health || true")
        with contextlib.suppress(ValueError):
            return dict(json.loads(said))
        return None

    def publish(self, number: str, kind: str = "gut") -> str:
        """Lege im Repository eine neue Version ab und nenne ihren Namen."""
        file, old, new = _CHANGES[kind]
        edit = f"sed -i {shlex.quote(f's/{old}/{new}/')} {file} && git diff --quiet -- {file} &&"
        edit += " exit 1;" if file else ""
        self._sudo(
            f"set -e; cd {_SOURCE}; git checkout -q gut -- .;"
            f" {edit if file else ''} sed -i 's/^__version__ = .*/__version__ = \"{number}\"/'"
            f" service/src/xoriand/__init__.py; git commit -qam '{number} {kind}'"
        )
        commit = self._sudo(f"git -C {_SOURCE} rev-parse HEAD").strip()
        return f"{number}-{commit[:8]}"

    def until_it_runs(self, release: str, seconds: float = 180.0) -> None:
        """Warte, bis diese Version bereit ist, samt Steuerung und Bildschirm."""

        def is_ready() -> bool:
            health = self.health() or {}
            return (
                health.get("release") == release
                and health.get("linuxcnc") == "connected"
                and bool(health.get("has_screen")) is self.has_screen
            )

        try:
            took = _until(f"Version {release} läuft", seconds, is_ready)
        except CheckError as error:
            journal = self._sudo("journalctl -b -n 60 --no-pager -u 'xorian*'")
            raise CheckError(f"{error}\nHealth: {self.health()}\n{journal}") from error
        self._say(f"  {release} ist bereit, nach {took:.0f} s")

    def link(self, name: str) -> str:
        """Nenne, wohin ein Verweis zeigt."""
        return self.machine.run(f"readlink /opt/xoriancnc/{name} || true").strip()

    def command(self, *words: str) -> None:
        """Bediene die Maschine so wie ihr Bildschirm."""
        current = "/opt/xoriancnc/current"
        self._sudo(
            f"cd / && runuser -u xorian -- env HOME=/var/lib/xoriancnc {current}/.venv/bin/python"
            f" {current}/tools/send_command.py {shlex.join(words)}"
        )

    def expect(self, holds: object, what: str) -> None:
        """Verlange etwas."""
        if not holds:
            raise CheckError(f"Es gilt nicht: {what}")

    # ---- Der Ablauf ----------------------------------------------------------------------------

    def run(self) -> None:
        """Tue alles der Reihe nach. Das erste, was nicht stimmt, beendet es."""
        self.began = time.monotonic()
        first = self.install()
        self.look_at_the_screen()
        self.lose_the_window()
        self.try_the_window()
        if self.is_computer:
            self.set_up_the_card_port()
        second = self.update(first)
        self.meet_bad_versions(second)
        self.lose_power_in_the_trial(second)
        self.go_back(first, second)
        self.save_and_restore()
        if self.is_computer:
            self.expect(_CARD_PORT in self._addresses(), "Der Anschluss der Karte ist noch da")
            self.use_a_stick()
            self.update_ubuntu()
        self._say("Alles hat geklappt.")

    def install(self) -> str:
        """Installiere nach der Anleitung."""
        self._say("Installieren")
        name = self.publish("0.90.0")
        self.machine.run(f"rm -rf {_CLONE}; git clone -q {_SOURCE} {_CLONE}")
        options = "" if self.is_computer else " --without-realtime-kernel"
        said = self.machine.run(f"sudo {_CLONE}/deploy/install.sh{options}", within_seconds=2400.0)
        self.expect(f"Version {name}" in said, f"install.sh nennt {name}:\n{said[-1500:]}")
        if self.is_computer:
            self.expect("sudo reboot" in said, "install.sh verlangt einen Neustart")
            self._say("Neu starten")
            self.machine.run("sudo systemctl --no-block reboot || true")
            time.sleep(10.0)
            _until("der Rechner antwortet wieder", 300.0, self._is_up)
        self.until_it_runs(name)
        self._look_behind_the_scenes()
        self._sudo(f"install -d -o xorian -g xorian -m 700 {_PROGRAMS}")
        self._sudo(f"printf 'G21\\nG0 X1\\nM2\\n' > {_PROGRAM}; chown xorian: {_PROGRAM}")
        return name

    def _is_up(self) -> bool:
        with contextlib.suppress(CheckError):
            return "ja" in self.machine.run("echo ja", within_seconds=10.0)
        return False

    def _look_behind_the_scenes(self) -> None:
        """Service und LinuxCNC laufen getrennt, und der Echtzeitteil ist wirklich einer."""
        accounts = self._sudo("ps -eo user:20,args")
        for account, program in (
            ("xorian", "-m xoriand"),
            ("xorian-machine", "milltask"),
            *([("xorian-screen", "window.py")] if self.has_screen else []),
        ):
            found = re.search(rf"^{account} +.*{re.escape(program)}", accounts, re.MULTILINE)
            self.expect(found, f"{program} läuft unter {account}")
        pid = self._sudo("systemctl show -P MainPID xoriand").strip()
        rights = self._sudo(f"grep NoNewPrivs /proc/{pid}/status")
        self.expect(rights.split()[1] == "1", "Der Service kann sich keine Rechte verschaffen")
        if self.is_computer:
            kernel = self.machine.run("uname -r").strip()
            self.expect(kernel.endswith("-realtime"), f"Der Echtzeitkernel läuft, nicht {kernel}")
            said = self._sudo("journalctl -b -u xoriand --no-pager -o cat")
            self.expect("Using POSIX realtime" in said, "LinuxCNC läuft in Echtzeit")
        self._say("  drei Konten, keine Rechte für den Service, Echtzeit")

    def look_at_the_screen(self) -> None:
        """SAFETY: Verbunden zu sein genügt nicht. „Stopp“ muss wirklich zu sehen sein."""
        if not self.has_screen:
            return
        took = _until("Auf dem Bildschirm steht „Stopp“", 60.0, self._shows_stop)
        self._say(f"Auf dem Bildschirm steht „Stopp“, nach {took:.0f} s")
        self.machine.keep_picture("bildschirm")

    def _shows_stop(self) -> bool:
        picture = self.machine.picture()
        return picture is None or shows_stop(picture)

    def lose_the_window(self) -> None:
        """SAFETY: Seite und Fenster kommen von allein wieder."""
        if not self.has_screen:
            return
        # Mit den Klammern findet sich der Befehl nicht selbst. Der jüngste „zygote“ ist die Seite.
        for what, kill in (
            ("Die Seite stürzt ab", "pkill -9 -n -f '[t]ype=(renderer|zygote)'"),
            ("Das Fenster stürzt ab", "pkill -9 -f 'deploy/screen/[w]indow.py'"),
        ):
            self._sudo(kill)
            time.sleep(1.0)
            took = _until("das Fenster ist wieder da", 30.0, self._has_window)
            _until("Auf dem Bildschirm steht „Stopp“", 60.0, self._shows_stop)
            self._say(f"{what}: wieder da nach {took + 1:.0f} s")

    def try_the_window(self) -> None:
        """Was dem Fenster sonst noch zustoßen kann, prüft ``screen_check.py`` daneben."""
        if not self.is_computer:
            return
        check = "/opt/xoriancnc/current/tools/screen_check.py"
        said = self.machine.run(f"cd / && python3 {check}", within_seconds=300.0)
        self._say("Das Fenster hält alles aus:")
        for line in said.splitlines():
            self._say(f"  {line}")

    def _has_window(self) -> bool:
        return bool((self.health() or {}).get("has_screen"))

    def set_up_the_card_port(self) -> None:
        """Gib dem zweiten Netzwerkanschluss die Adresse neben der Karte."""
        ask = f"script -qec '{_TOOL} card-port' /dev/null"
        offered = self.machine.run(f"echo | {ask}", fails=True)
        free = re.search(r"^ +(\d+)  \S+ \([^)]*\), (?:Kabel steckt|kein Kabel)\s*$", offered, re.M)
        if free is None:
            raise CheckError(f"Kein freier Anschluss steht zur Wahl:\n{offered}")
        said = self.machine.run(f"echo {free[1]} | {ask}")
        self.expect("ist eingerichtet" in said, f"Der Anschluss ist eingerichtet:\n{said}")
        self.expect(_CARD_PORT in self._addresses(), f"Er hat {_CARD_PORT}")
        self._say("Der Anschluss für die Karte ist eingerichtet")

    def _addresses(self) -> str:
        return self.machine.run("ip -4 address")

    def update(self, first: str) -> str:
        """Aktualisiere, aber nur mit ausgeschalteter Maschine."""
        second = self.publish("0.90.1")
        self.command("machine.enable")
        said = self.machine.run(f"{_TOOL} update", fails=True)
        self.expect("nicht ausgeschaltet" in said, f"Das Update lehnt ab:\n{said}")
        self.expect(self.link("current") == first, "An der Version ist nichts geändert")
        self.expect((self.health() or {}).get("activity") == "idle", "Die Maschine ist noch an")
        self._say("Mit eingeschalteter Maschine lehnt das Update ab")
        self.command("machine.disable")
        self.machine.run(f"{_TOOL} update", within_seconds=1200.0)
        self.until_it_runs(second)
        self.look_at_the_screen()
        self.expect(self.link("previous") == first, "Die Version davor ist noch da")
        self._keeps_the_data()
        self.expect("nichts Neues" in self.machine.run(f"{_TOOL} update"), "Jetzt ist es aktuell")
        self._say("Update gelungen")
        return second

    def _keeps_the_data(self) -> None:
        self.expect("G0 X1" in self._sudo(f"cat {_PROGRAM}"), "Das Programm ist noch da")

    def meet_bad_versions(self, good: str) -> None:
        """SAFETY: Was nicht taugt, geht von selbst wieder, und alles ist wie vorher."""
        for number, (kind, says) in enumerate(
            {
                "stumm": "antwortet nicht",
                "ohne-steuerung": "Die Steuerung startet mit der neuen Version nicht",
                **(
                    {"leerer-bildschirm": "bleibt mit der neuen Version leer"}
                    if self.has_screen
                    else {}
                ),
            }.items()
        ):
            self.publish(f"0.90.{number + 2}", kind)
            said = self.machine.run(f"{_TOOL} update", fails=True, within_seconds=1200.0)
            self.expect(says in said, f"Das Update sagt „{says}“:\n{said[-1500:]}")
            self.expect(f"läuft wieder Version {good}" in said, "und was jetzt läuft")
            self.until_it_runs(good)
            self._keeps_the_data()
            self._say(f"Eine Version „{kind}“ geht von selbst wieder")

    def lose_power_in_the_trial(self, good: str) -> None:
        """SAFETY: Was sich nicht bewährt hat, startet nach einem Stromausfall nie."""
        bad = self.publish("0.90.6", "ohne-steuerung")
        self._sudo("systemd-run --quiet --unit=probeupdate xoriancnc update")

        def is_on_trial() -> bool:
            if self._sudo("systemctl is-active probeupdate || true").strip() != "active":
                said = self._sudo("journalctl -u probeupdate --no-pager -o cat")
                raise CheckError(f"Das Update kommt nicht bis zur Probezeit:\n{said}")
            return bool(self.link("way-back")) and self.link("current") == bad

        _until("die Probezeit läuft", 900.0, is_on_trial)
        time.sleep(5.0)
        self.machine.cut_power()
        self._say("Stromausfall in der Probezeit")
        self.machine.start()
        self.until_it_runs(good)
        self.expect(self.link("way-back") == "", "Der Weg zurück ist aufgeräumt")
        self._keeps_the_data()
        told = self._sudo("cat /opt/xoriancnc/update-failed.txt")
        self.expect("Der Rechner ging dabei aus" in told, "Der Grund steht da")

    def go_back(self, first: str, second: str) -> None:
        """Geh zur Version davor zurück und wieder vor."""
        for release in (first, second):
            self.machine.run(f"{_TOOL} rollback")
            self.until_it_runs(release)
            self._keeps_the_data()
        self._say("Zurück und wieder vor")

    def save_and_restore(self) -> None:
        """Sichere alles, ändere etwas und hole es zurück."""
        place = self.machine.run(f"mkdir -p sicherung; {_TOOL} backup sicherung; ls sicherung/*.gz")
        file = place.split()[-1]
        self._sudo(f"sed -i 's/X1/X99/' {_PROGRAM}")
        said = self.machine.run(f"echo j | script -qec '{_TOOL} restore {file}' /dev/null")
        self.expect("anders werkstueck.ngc" in said, f"Das Werkzeug sagt, was sich ändert:\n{said}")
        self.until_it_runs(self.link("current"))
        self._keeps_the_data()
        self._say("Gesichert und zurückgespielt")

    def use_a_stick(self) -> None:
        """Ein USB-Stick erscheint von selbst und lässt sich nicht ausführen."""
        stick = Path(os.environ.get("TMPDIR", "/tmp")) / "stick.img"
        with stick.open("wb") as file:
            file.truncate(64 * 1024 * 1024)
        _call("mkfs.vfat", "-n", "WERKSTATT", str(stick))
        self.machine.plug_in(stick)
        place = "/run/xoriancnc-usb"
        _until("der Stick ist da", 30.0, lambda: self._sudo(f"ls {place}/*.label || true").strip())
        label = self._sudo(f"cat {place}/*.label").strip()
        self.expect(label == "WERKSTATT", f"Er heißt WERKSTATT, nicht {label}")
        options = self._sudo(f"findmnt -rno OPTIONS,TARGET | grep {place}")
        for option in ("noexec", "nosuid", "nodev"):
            self.expect(option in options, f"Er ist mit {option} eingehängt")
        unit = self._sudo(f"findmnt -rno TARGET | grep {place}").strip()
        self._sudo(f"runuser -u xorian -- touch {unit}/geschrieben.ngc")
        self.machine.pull_out()
        _until("der Stick ist weg", 30.0, lambda: not self._sudo(f"ls {place}").strip())
        self._say("USB-Stick eingesteckt, beschrieben und herausgezogen")

    def update_ubuntu(self) -> None:
        """SAFETY: Ein Update von Ubuntu startet nichts davon neu."""
        ask = "systemctl show -P MainPID xoriand xorian-screen"
        before = self._sudo(ask)
        self._sudo("DEBIAN_FRONTEND=noninteractive apt-get install -qy --reinstall libc6 openssl")
        self.expect(self._sudo(ask) == before, "Service und Fenster laufen unverändert weiter")
        timers = self._sudo("apt-config dump APT::Periodic::Unattended-Upgrade")
        self.expect('"0"' in timers, "Von selbst kommen keine Updates")
        self._say("Ein Update von Ubuntu stört nichts")


def shows_stop(picture: bytes) -> bool:
    """Melde, ob oben rechts ein großes rotes Feld zu sehen ist (PPM)."""
    head = re.match(rb"P6\s(\d+)\s(\d+)\s255\s", picture)
    if head is None:
        return False
    width, height = int(head[1]), int(head[2])
    places = [
        head.end() + 3 * (row * width + column)
        for row in range(4, height // 9, 4)
        for column in range(width * 87 // 100, width - 8, 4)
    ]
    red = [
        place
        for place in places
        if picture[place] > 150 and picture[place + 1] < 70 and picture[place + 2] < 90
    ]
    return len(red) > len(places) // 2


def main() -> int:
    """Bereite den Rechner vor und spiele alles durch."""
    parser = argparse.ArgumentParser(description="Install XorianCNC on a fresh Ubuntu, for real.")
    parser.add_argument("image", type=Path, help="Cloud image of Ubuntu Server 26.04")
    parser.add_argument("folder", type=Path, help="For disk, pictures and logs. Is emptied first.")
    options = parser.parse_args()
    machine = VirtualMachine(options.image, options.folder)
    try:
        machine.start()
        machine.run("sudo cloud-init status --wait > /dev/null || true")
        bring_the_source(machine, options.folder)
        Check(machine).run()
    except CheckError as error:
        print(f"\n{error}", file=sys.stderr)
        with contextlib.suppress(Exception):
            machine.keep_picture("fehler")
        return 1
    finally:
        with contextlib.suppress(Exception):
            machine.cut_power()
    return 0


def bring_the_source(machine: VirtualMachine, folder: Path) -> None:
    """Lege den heutigen Stand als Repository in den Rechner, so als läge es auf GitHub."""
    machine.run(
        "command -v git || (sudo apt-get update -q && sudo apt-get install -qy git)",
        within_seconds=900.0,
    )
    archive = folder / "quelle.tar"
    _call("git", "-C", str(REPOSITORY), "archive", "--output", str(archive), "HEAD")
    with archive.open("rb") as file:
        machine.feed(f"sudo mkdir -p {_SOURCE} && sudo tar x -C {_SOURCE}", file)
    machine.run(
        f"cd {_SOURCE} && sudo git init -q -b main && sudo git config user.name Test"
        " && sudo git config user.email test@example.invalid && sudo git add -A"
        " && sudo git commit -qm Anfang && sudo git tag gut"
        " && sudo git config --global --add safe.directory '*'"
        " && git config --global --add safe.directory '*'"
    )


if __name__ == "__main__":
    sys.exit(main())
