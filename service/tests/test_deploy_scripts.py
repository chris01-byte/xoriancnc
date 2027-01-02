"""Verhalten der Deployment-Skripte ohne Zielsystem-Mutation."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import distribution
from pathlib import Path
from typing import get_args

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from api import access_key
from api.status_stream import LOCAL_URL
from core.state_machine import Activity
from xoriand import app
from xoriand.lifesign import HANGS_AFTER_SECONDS

_RESTING = {"idle", "off", "estop"}
_WAY_OUT = "systemctl stop xorian-kiosk.service xoriand.service"


@pytest.fixture
def degraded_service() -> Iterator[str]:
    """Ein Service, der läuft, dessen Steuerung aber ausgefallen ist: Health liefert 503."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(503)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/api/v1/health"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(("goal", "expected"), [("ready", 1), ("reachable", 0), ("fertig", 2)])
def test_kiosk_starts_without_a_control_but_an_update_does_not_count_as_done(
    repository_root: Path, degraded_service: str, goal: str, expected: int
) -> None:
    """Der Kiosk muss zeigen, warum die Steuerung fehlt. Ein Update verlangt mehr."""
    assert _wait_for_health(repository_root, degraded_service, goal) == expected


def test_nobody_waits_for_a_missing_service_forever(repository_root: Path) -> None:
    """Ohne Service ist auch die Oberfläche nicht erreichbar."""
    assert _wait_for_health(repository_root, "http://127.0.0.1:1/", "reachable") == 1


def test_only_the_kiosk_is_content_with_a_reachable_service(repository_root: Path) -> None:
    """Die beiden Aufrufer benutzen das richtige Ziel."""
    (kiosk,) = (repository_root / "deploy" / "systemd").glob("*kiosk*")
    update = (repository_root / "deploy" / "update.sh").read_text(encoding="utf-8")
    assert "/api/v1/health 60 reachable" in kiosk.read_text(encoding="utf-8")
    assert "reachable" not in update


def _wait_for_health(repository_root: Path, url: str, goal: str) -> int:
    return subprocess.run(
        ["bash", "deploy/wait-for-health.sh", url, "1", goal],
        cwd=repository_root,
        check=False,
        capture_output=True,
        env={key: value for key, value in os.environ.items() if "proxy" not in key.lower()},
    ).returncode


def test_systemd_never_kills_the_realtime_part_with_the_service(repository_root: Path) -> None:
    """# SAFETY: Nach einem Absturz des Service braucht der Maschinenprozess Zeit zum Bremsen.

    Mit ``KillMode=mixed`` tötet systemd sofort alles. Am echten LinuxCNC endete die Achse dann
    ohne Rampe, und Freigabe und Spindelausgang blieben im HAL auf „an" stehen.
    """
    unit = (repository_root / "deploy/systemd/xoriand.service").read_text("utf-8").splitlines()

    assert [line for line in unit if line.startswith("KillMode=")] == ["KillMode=process"]


def test_a_program_too_large_for_the_memory_does_not_end_the_machine(repository_root: Path) -> None:
    """# SAFETY: Trifft es die Vorschau, beendet systemd sonst den ganzen Dienst und LinuxCNC."""
    assert _settings(repository_root, "xoriand.service")["OOMPolicy"] == ["continue"]


def test_systemd_ends_a_service_that_hangs(repository_root: Path) -> None:
    """# SAFETY: Sonst fährt ein Programm weiter, und niemand hört mehr auf „Stopp“."""
    unit = _settings(repository_root, "xoriand.service")
    # Beim Start gibt es noch kein Lebenszeichen. Danach verkürzt der Service die Frist selbst.
    assert int(unit["WatchdogSec"][0]) >= 6 * HANGS_AFTER_SECONDS
    # So lange darf er seinen Stand ins Journal schreiben. Danach endet er ohne Rückfrage.
    assert int(unit["TimeoutAbortSec"][0]) <= 5
    assert unit["Restart"] == ["on-failure"]


def _settings(repository_root: Path, unit: str) -> dict[str, list[str]]:
    lines = (repository_root / "deploy/systemd" / unit).read_text("utf-8").splitlines()
    settings: dict[str, list[str]] = {}
    for line in lines:
        name, separator, value = line.partition("=")
        if separator and not line.startswith("#"):
            settings.setdefault(name, []).append(value)
    return settings


def test_the_service_writes_only_into_its_own_folder(repository_root: Path) -> None:
    """# SAFETY: Wer ihn übernimmt, ändert sonst das Programm, das root beim Update startet."""
    unit = _settings(repository_root, "xoriand.service")

    assert unit["ProtectSystem"] == ["strict"]
    assert unit["ProtectHome"] == ["yes"]
    assert unit["ReadWritePaths"] == ["/var/lib/xoriancnc"]
    assert unit["Environment"] == ["HOME=/var/lib/xoriancnc"]
    assert unit["UMask"] == ["0077"]


def test_the_realtime_part_keeps_its_rights(repository_root: Path) -> None:
    """# SAFETY: rtapi_app ist ein Setuid-Programm. Ohne Systemrechte liefe LinuxCNC ohne Echtzeit.

    Laut systemd.exec(5) schaltet jede dieser Zeilen ``NoNewPrivileges`` mit ein.
    """
    unit = _settings(repository_root, "xoriand.service")
    implied = {
        *("NoNewPrivileges", "SystemCallFilter", "SystemCallArchitectures", "SystemCallLog"),
        *("RestrictAddressFamilies", "RestrictNamespaces", "RestrictRealtime", "RestrictSUIDSGID"),
        *("PrivateDevices", "ProtectKernelTunables", "ProtectKernelModules", "ProtectKernelLogs"),
        *("ProtectClock", "ProtectHostname", "MemoryDenyWriteExecute", "LockPersonality"),
        *("DynamicUser", "CapabilityBoundingSet", "PrivateUsers"),
    }
    assert not implied & set(unit)


def test_the_kiosk_opens_the_page_with_the_key_and_nothing_else(repository_root: Path) -> None:
    """Der Schlüssel steht so auf keiner Kommandozeile, und fremde Seiten öffnet Chromium nicht."""
    unit = _settings(repository_root, "xorian-kiosk.service")
    (page,) = [
        value.partition("=")[2]
        for value in unit["Environment"]
        if value.startswith("XORIAN_START_PAGE=")
    ]
    # SAFETY: Der Schlüssel liegt im Speicher. Auf voller Platte gab es nach einem Absturz keinen.
    unit = _settings(repository_root, "xoriand.service")
    assert page == f"/run/{unit['RuntimeDirectory'][0]}/start.html"
    assert Path(page).parent == access_key._IN_MEMORY
    assert unit["RuntimeDirectoryMode"] == ["0700"]
    # Sonst nähme systemd den Schlüssel bei jedem Neustart mit, und der Bildschirm fragte danach.
    assert unit["RuntimeDirectoryPreserve"] == ["yes"]

    rules = json.loads((repository_root / "deploy/chromium/xoriancnc.json").read_text("utf-8"))
    assert rules["URLBlocklist"] == ["*"]
    # Ohne „blob:“ verwirft Chromium jede Datei aus „Protokoll speichern“, ohne es zu sagen.
    assert rules["URLAllowlist"] == [LOCAL_URL, f"file://{page}", "blob:*"]


@dataclass
class _Kiosk:
    """Die Sitzung des Kiosks mit einem Chromium, das nur mitschreibt, und einem Service daneben."""

    folder: Path
    environment: dict[str, str]
    process: subprocess.Popen[bytes] | None = None

    def says(self, health: str | None) -> None:
        """Lege fest, was der Service antwortet. Ohne Text gibt es ihn nicht."""
        health_file = self.folder / "health"
        if health is None:
            health_file.unlink(missing_ok=True)
        else:
            health_file.write_text(health, encoding="utf-8")

    def open(self) -> None:
        self.process = subprocess.Popen(
            # Läuft der Test im Hintergrund, erbt er sonst taube Ohren für manche Signale.
            ["env", "--default-signal", "bash", str(self.folder / "kiosk-session.sh")],
            env=self.environment,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )

    def opened(self) -> list[str]:
        """Warte auf Chromium und nenne, womit es gestartet ist."""
        seen = self.folder / "arguments"
        for _ in range(500):
            if seen.exists() and (lines := seen.read_text("utf-8").splitlines()):
                return lines
            time.sleep(0.01)
        pytest.fail("Chromium ist nicht gestartet.")

    def ends_within(self, seconds: float) -> bool:
        assert self.process is not None
        with suppress(subprocess.TimeoutExpired):
            self.process.wait(seconds)
        return self.process.returncode is not None


@pytest.fixture
def kiosk(repository_root: Path, tmp_path: Path) -> Iterator[_Kiosk]:
    """Eine Sitzung, in der die Wache hundertmal so schnell läuft."""
    scripts = {
        "chromium": 'echo $$ > "$FOLDER/browser"\n'
        'printf "%s\\n" "$@" > "$FOLDER/arguments"\nexec sleep 60',
        "curl": 'cat "$FOLDER/health" 2>/dev/null || exit 7',
    }
    for name, body in scripts.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (tmp_path / name).chmod(0o755)
    text = (repository_root / "deploy/kiosk-session.sh").read_text("utf-8")
    for pace, quick in {"sleep 5;": "sleep 0.05;", "sleep 0.1\n": "sleep 0.01\n"}.items():
        assert text.count(pace) == 1
        text = text.replace(pace, quick)
    assert text.count("=/var/lib/xoriancnc/chromium\n") == 1
    text = text.replace("/var/lib/xoriancnc/chromium", str(tmp_path / "profile"))
    (tmp_path / "profile").mkdir()
    (tmp_path / "kiosk-session.sh").write_text(text, encoding="utf-8")
    environment = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "FOLDER": str(tmp_path),
        "HOME": str(tmp_path / "home"),
        "XORIAN_CHROMIUM": str(tmp_path / "chromium"),
        "XORIAN_START_PAGE": str(tmp_path / "start.html"),
    }
    (tmp_path / "start.html").touch()
    session = _Kiosk(tmp_path, environment)
    yield session
    if session.process is not None:
        with suppress(ProcessLookupError):
            os.killpg(session.process.pid, signal.SIGKILL)
        session.process.communicate()


def test_the_kiosk_waits_for_its_start_page(kiosk: _Kiosk) -> None:
    """Ohne sie zeigte Chromium eine Fehlerseite, von der es nicht mehr wegkommt."""
    page = kiosk.folder / "start.html"
    page.unlink()
    kiosk.open()
    time.sleep(0.3)
    assert not (kiosk.folder / "arguments").exists()

    page.touch()

    assert f"--app=file://{page}" in kiosk.opened()


def test_a_computer_with_a_new_name_still_shows_its_window(kiosk: _Kiosk) -> None:
    """Chromium hielt sein eigenes Profil dann für belegt, von einem fremden Rechner, und zeigte für
    immer nur einen Hinweis darauf."""
    lock = kiosk.folder / "profile/SingletonLock"
    lock.symlink_to("alter-name-4711")
    (kiosk.folder / "profile/Default").mkdir()
    kiosk.open()
    assert f"--user-data-dir={kiosk.folder}/profile" in kiosk.opened()
    assert not lock.is_symlink()
    assert (kiosk.folder / "profile/Default").exists()


def test_a_kiosk_from_before_shows_the_version_from_before(kiosk: _Kiosk) -> None:
    """Nach ``git pull`` gilt schon das neue Skript, aber bis install.sh noch die alte Einrichtung.

    Sie nennt keine Startseite, und die alte Fassung hat keine. Der Bildschirm blieb schwarz.
    """
    del kiosk.environment["XORIAN_START_PAGE"]
    kiosk.open()
    assert "--app=http://127.0.0.1:8400/" in kiosk.opened()


def test_a_new_version_in_an_old_installation_gets_its_key(kiosk: _Kiosk) -> None:
    page = kiosk.folder / "home/.xoriancnc/access/start.html"
    page.parent.mkdir(parents=True)
    page.touch()
    del kiosk.environment["XORIAN_START_PAGE"]
    kiosk.open()
    assert f"--app=file://{page}" in kiosk.opened()


def test_a_window_without_connection_opens_again(kiosk: _Kiosk) -> None:
    """# SAFETY: Eine abgestürzte Seite und eine Fehlerseite des Browsers haben kein „Stopp“.

    Ohne Netzwerkkarte lud Chromium eine Fehlerseite nie von selbst neu.
    """
    kiosk.says('{"operators": 1}')
    kiosk.open()
    kiosk.opened()
    assert not kiosk.ends_within(0.5)

    kiosk.says('{"v": 1, "operators": 0}')

    assert kiosk.ends_within(3)  # systemd öffnet es dann neu.
    assert kiosk.process is not None and kiosk.process.returncode != 0


@pytest.mark.parametrize(
    "health", [None, '{"activity": "idle"}'], ids=["no service", "old service"]
)
def test_a_window_stays_while_the_service_does_not_count_it(
    kiosk: _Kiosk, health: str | None
) -> None:
    """Ohne Service versucht es die Seite selbst. Ein neues Fenster brächte nichts."""
    kiosk.says('{"operators": 2}')
    kiosk.open()
    kiosk.opened()
    time.sleep(0.2)
    kiosk.says(health)
    assert not kiosk.ends_within(1.0)


def test_a_slow_computer_gets_time_for_the_first_window(kiosk: _Kiosk) -> None:
    """Sonst schlösse es sich dort jedes Mal, bevor es fertig ist, und bliebe für immer schwarz."""
    text = (kiosk.folder / "kiosk-session.sh").read_text("utf-8")
    first = re.search(r"local .*patience=(\d+)", text)
    assert first is not None and int(first[1]) * 5 >= 60

    kiosk.says('{"operators": 0}')
    kiosk.open()
    kiosk.opened()
    assert not kiosk.ends_within(0.4)
    assert kiosk.ends_within(3)


@pytest.mark.parametrize("name", ["TERM", "HUP"])
def test_the_window_closes_with_its_session(kiosk: _Kiosk, name: str) -> None:
    """Zwei Chromium mit demselben Ordner gibt es nicht: Das zweite beendete sich sofort wieder."""
    kiosk.open()
    kiosk.opened()
    browser = int((kiosk.folder / "browser").read_text("utf-8"))
    assert kiosk.process is not None and _runs(browser)
    kiosk.process.send_signal(getattr(signal, f"SIG{name}"))
    assert kiosk.ends_within(3)
    deadline = time.monotonic() + 3
    while _runs(browser) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not _runs(browser)


def _runs(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text("utf-8").split()[2] != "Z"
    except OSError:  # Verschwindet er beim Lesen, heißt der Fehler ProcessLookupError.
        return False


def test_root_runs_nothing_that_came_from_others(repository_root: Path) -> None:
    """# SAFETY: Gebaut wird unter einem Konto, das nichts besitzt, und das Ergebnis gehört root."""
    build = (repository_root / "deploy/build.sh").read_text("utf-8")
    for command in ("pip wheel", "npm --prefix"):
        lines = [line for line in build.splitlines() if command in line]
        assert lines and all(line.startswith("as_builder ") for line in lines), command
    assert "--no-index" in build
    for script in ("install.sh", "update.sh"):
        text = (repository_root / "deploy" / script).read_text("utf-8")
        assert "build.sh" in text
        assert not [word for word in ("pip ", "npm ci", "npm run") if word in text]
        assert 'chown -R "$service_user' not in text


def test_the_release_for_the_network_needs_no_foreign_package(repository_root: Path) -> None:
    """# SAFETY: Das Werkzeug läuft als root. Pakete aus dem Netz sollen dabei nichts ausführen."""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "deploy/configure-lan-access.py", "--help"],
        cwd=repository_root,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_install_dry_run_lists_prerequisites_and_actions(repository_root: Path) -> None:
    """Der Pflicht-Trockenlauf bleibt auch ohne LinuxCNC erfolgreich und schreibfrei."""
    result = subprocess.run(
        ["bash", "deploy/install.sh", "--dry-run"],
        cwd=repository_root,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "Trockenlauf" in result.stdout
    assert "CHECK linuxcnc:" in result.stdout
    assert "systemctl restart xoriand.service" in result.stdout
    assert "configure GDM autologin" in result.stdout


@pytest.mark.parametrize(
    "activity", [*sorted(set(get_args(Activity)) - _RESTING - {"starting", "failed"}), "Neues"]
)
def test_update_refuses_a_busy_machine_before_any_system_mutation(
    repository_root: Path, tmp_path: Path, activity: str
) -> None:
    """# SAFETY: Auch eine Pause, ein Jog oder etwas Unbekanntes verhindert das Update."""
    fake_curl = tmp_path / "curl"
    health_document = (
        '{"v":1,"service":"ready","linuxcnc":"connected",'
        '"link":{"service":"connected","linuxcnc":"connected",'
        '"hostmot2":"sim","modbus":"sim"},"activity":"' + activity + '","spindle_turns":false}'
    )
    fake_curl.write_text(
        "#!/usr/bin/env bash\nprintf '%s' '" + health_document + "'\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)
    environment = os.environ | {"CURL_BIN": str(fake_curl), "PYTHON_BIN": sys.executable}

    result = subprocess.run(
        ["bash", "deploy/update.sh"],
        cwd=repository_root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert f"Die Maschine ist beschäftigt ({activity})" in result.stderr
    assert result.stdout == ""


def _health(
    activity: str | None, linuxcnc: str = "connected", *, spindle_turns: bool = False
) -> str:
    link = {"service": "connected", "linuxcnc": linuxcnc, "hostmot2": "sim", "modbus": "sim"}
    document = {"v": 1, "linuxcnc": linuxcnc, "link": link, "activity": activity}
    return json.dumps(document | {"spindle_turns": spindle_turns})


def _asks_for_rest(
    repository_root: Path, directory: Path, curl: str, systemctl: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Frage, ob die Maschine ruht. ``curl`` und ``systemctl`` sind kleine Skripte."""
    scripts = {"CURL_BIN": curl, "SYSTEMCTL_BIN": systemctl or "exit 127"}
    environment = os.environ | {"PYTHON_BIN": sys.executable}
    for name, body in scripts.items():
        path = directory / name
        path.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
        path.chmod(0o755)
        environment[name] = str(path)
    return subprocess.run(
        ["bash", "deploy/require-rest.sh"],
        cwd=repository_root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("health", "said"),
    [
        (_health("idle"), None),
        (_health("off"), None),
        (_health("estop"), None),
        # SAFETY: Nach „M3“ in MDI ruht die Maschine, aber die Spindel nicht.
        (_health("idle", spindle_turns=True), "Die Spindel dreht sich"),
        (_health("estop", spindle_turns=True), "Die Spindel dreht sich"),
        (_health("failed", "failed"), _WAY_OUT),
        (_health(None, "failed"), _WAY_OUT),
        (_health("starting", "starting"), "gleich noch einmal"),
        (_health(None), "nicht zu lesen"),
        # So antwortet eine ältere Fassung.
        ('{"v": 1, "service": "ready", "program_state": "idle"}', _WAY_OUT),
        ('{"v": 1, "linuxcnc": "connected", "activity": "idle"}', _WAY_OUT),
        ("<html>", _WAY_OUT),
    ],
)
def test_who_is_refused_learns_what_to_do(
    repository_root: Path, tmp_path: Path, health: str, said: str | None
) -> None:
    """Startet LinuxCNC nicht, half sonst auch keine berichtigte Fassung: Niemand kam weiter."""
    result = _asks_for_rest(repository_root, tmp_path, f"printf '%s' '{health}'")

    assert (result.returncode == 0) == (said is None), result.stderr
    assert said is None or said in result.stderr


@pytest.mark.parametrize(
    ("state", "rests"),
    [
        ("echo inactive", True),
        ("echo failed", True),
        ("echo active", False),
        ("echo activating", False),
        ("echo deactivating", False),
        ("exit 1", False),
    ],
)
def test_without_an_answer_only_a_stopped_service_counts_as_rest(
    repository_root: Path, tmp_path: Path, state: str, rests: bool
) -> None:
    """# SAFETY: Ein Service, der hängt, antwortet auch nicht. Dann kann die Maschine fahren."""
    result = _asks_for_rest(repository_root, tmp_path, "exit 7", state)
    assert (result.returncode == 0) == rests, result.stderr

    busy = _asks_for_rest(
        repository_root, tmp_path, f"echo '{_health('program')}'", "echo inactive"
    )
    assert "beschäftigt (program)" in busy.stderr


def test_nobody_waits_forever_for_a_service_that_hangs(
    repository_root: Path, tmp_path: Path
) -> None:
    """Er nimmt die Verbindung noch an, antwortet aber nicht. Ohne Grenze stand das Update still."""
    systemctl = tmp_path / "systemctl"
    systemctl.write_text("#!/bin/sh\necho active\n", encoding="utf-8")
    systemctl.chmod(0o755)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        address = f"http://127.0.0.1:{silent.getsockname()[1]}/"
        result = subprocess.run(
            ["bash", "deploy/require-rest.sh", address],
            cwd=repository_root,
            env=os.environ | {"SYSTEMCTL_BIN": str(systemctl)},
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    assert result.returncode != 0
    assert "antwortet nicht" in result.stderr


def test_the_service_knows_the_name_of_its_unit(repository_root: Path) -> None:
    """Hieße sie anders, fragte die Maschine bei jedem Einschalten, welches Profil gilt. An einem
    echten systemd prüft das ``tools/check_service_unit.sh``."""
    assert (repository_root / "deploy/systemd" / app._OWN_UNIT).is_file()


@pytest.mark.parametrize("unit", ["xoriand.service", "xorian-kiosk.service"])
def test_systemd_never_gives_up_the_screen(repository_root: Path, unit: str) -> None:
    """# SAFETY: Nach fünf Versuchen blieb der Bildschirm schwarz, auch als die Platte wieder frei
    war."""
    settings = _settings(repository_root, unit)
    assert settings["StartLimitIntervalSec"] == ["0"]
    assert settings["Restart"][0] in {"on-failure", "always"}


def test_nobody_asks_a_proxy_for_the_machine(repository_root: Path, degraded_service: str) -> None:
    """In einem Firmennetz ist oft einer eingetragen. Dann hieß es „nicht bereit"."""
    proxy = {name: "http://127.0.0.1:1" for name in ("http_proxy", "HTTP_PROXY", "all_proxy")}
    result = subprocess.run(
        ["bash", "deploy/wait-for-health.sh", degraded_service, "1", "reachable"],
        cwd=repository_root,
        check=False,
        env=os.environ | proxy | {"no_proxy": ""},
    )
    assert result.returncode == 0
    ask = (repository_root / "deploy" / "require-rest.sh").read_text("utf-8")
    assert """"$curl_binary" --noproxy '*'""" in ask


def test_what_comes_onto_the_machine_has_a_fixed_version(repository_root: Path) -> None:
    """Sonst träfe eine unverträgliche neue Fassung zuerst die Maschine und nicht den Test."""
    text = (repository_root / "service" / "constraints.txt").read_text("utf-8")
    pins = [Requirement(line) for line in text.splitlines() if line and not line.startswith("#")]
    fixed = {canonicalize_name(pin.name): pin for pin in pins if not pin.marker or _holds(pin)}
    needed, waiting = set[str](), ["xoriand"]
    while waiting:
        for line in distribution(waiting.pop()).requires or ():
            requirement = Requirement(line)
            name = canonicalize_name(requirement.name)
            if _holds(requirement) and name not in needed:
                needed.add(name)
                waiting.append(name)
                (version,) = fixed[name].specifier
                assert version.operator == "=="
                assert requirement.specifier.contains(version.version), line
    assert needed <= set(fixed)
    build = (repository_root / "deploy" / "build.sh").read_text("utf-8")
    assert '--constraint "$work/source/service/constraints.txt"' in build


def _holds(requirement: Requirement) -> bool:
    return requirement.marker is None or requirement.marker.evaluate({"extra": ""})
