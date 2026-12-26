"""Verhalten der Deployment-Skripte ohne Zielsystem-Mutation."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import distribution
from pathlib import Path
from typing import get_args

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from api.status_stream import LOCAL_URL
from core.state_machine import Activity

_RESTING = {"idle", "off", "estop"}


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
    home = _settings(repository_root, "xoriand.service")["Environment"][0].partition("=")[2]
    assert Path(page) == Path(home) / ".xoriancnc" / "access" / "start.html"

    rules = json.loads((repository_root / "deploy/chromium/xoriancnc.json").read_text("utf-8"))
    assert rules["URLBlocklist"] == ["*"]
    # Ohne „blob:“ verwirft Chromium jede Datei aus „Protokoll speichern“, ohne es zu sagen.
    assert rules["URLAllowlist"] == [LOCAL_URL, f"file://{page}", "blob:*"]


@pytest.mark.parametrize("exists", [True, False])
def test_the_kiosk_waits_for_its_start_page(
    repository_root: Path, tmp_path: Path, exists: bool
) -> None:
    """Ohne sie zeigte Chromium eine Fehlerseite, von der es nicht mehr wegkommt."""
    page, seen = tmp_path / "start.html", tmp_path / "arguments"
    if exists:
        page.write_text("", encoding="utf-8")
    browser = tmp_path / "chromium"
    browser.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {seen}\n', encoding="utf-8")
    browser.chmod(0o755)
    script = (repository_root / "deploy/kiosk-session.sh").read_text("utf-8")
    quick = tmp_path / "kiosk-session.sh"
    quick.write_text(script.replace("attempt < 100", "attempt < 3"), encoding="utf-8")
    environment = os.environ | {"XORIAN_CHROMIUM": str(browser), "XORIAN_START_PAGE": str(page)}

    result = subprocess.run(["bash", str(quick)], check=False, env=environment, capture_output=True)

    assert (result.returncode == 0, seen.exists()) == (exists, exists)
    if exists:
        assert f"--app=file://{page}" in seen.read_text("utf-8").splitlines()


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
        '"hostmot2":"sim","modbus":"sim"},"activity":"' + activity + '"}'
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


def _health(activity: str | None, linuxcnc: str = "connected") -> str:
    link = {"service": "connected", "linuxcnc": linuxcnc, "hostmot2": "sim", "modbus": "sim"}
    return json.dumps({"v": 1, "linuxcnc": linuxcnc, "link": link, "activity": activity})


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
        (_health("failed", "failed"), "systemctl stop xoriand.service"),
        (_health(None, "failed"), "systemctl stop xoriand.service"),
        (_health("starting", "starting"), "gleich noch einmal"),
        (_health(None), "nicht zu lesen"),
        ('{"v": 1, "service": "ready"}', "nennt nicht, was die Maschine tut"),
        ("<html>", "nennt nicht, was die Maschine tut"),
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


def test_an_update_swaps_nothing_before_it_has_asked_again(repository_root: Path) -> None:
    """# SAFETY: Das Bauen dauert Minuten. Bis dahin kann jemand wieder ein Programm starten.

    Gefragt wird unmittelbar vor dem Anhalten. Bis dahin bleibt „Stopp" am Bildschirm der Maschine.
    """
    assert _commands(repository_root, "update.sh") == [
        "ask",
        "build",
        "check",
        "ask",
        "stop service",
        "swap",
        "start service",
        "restart kiosk",
    ]


def test_an_installation_over_a_running_machine_asks_twice(repository_root: Path) -> None:
    """# SAFETY: Mitten im Bauen fuhr eine Achse los, und am Ende startete der Dienst neu.

    Alte Daten zieht es erst um, wenn niemand mehr einen Nullpunkt setzen kann.
    """
    assert _commands(repository_root, "install.sh") == [
        "ask",
        "build",
        "check",
        "ask",
        "stop service",
        "copy data",
        "swap",
        "restart service",
        "restart kiosk",
    ]


@pytest.mark.parametrize("script", ["install.sh", "update.sh"])
def test_a_failure_in_between_brings_the_service_back(repository_root: Path, script: str) -> None:
    lines = (repository_root / "deploy" / script).read_text("utf-8").splitlines()
    guard = next(i for i, line in enumerate(lines) if "trap 'systemctl start xoriand" in line)
    halt = next(i for i, line in enumerate(lines) if "systemctl stop xoriand" in line)
    assert guard < halt < lines.index("trap - EXIT")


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


def _commands(repository_root: Path, script: str) -> list[str]:
    """Nenne die Schritte eines Skripts, die über die laufende Maschine entscheiden."""
    known = {
        r"trap '": "",
        r"require-rest\.sh": "ask",
        r"build\.sh\" --check": "check",
        r"build\.sh\" --swap": "swap",
        r"build\.sh\"": "build",
        r"cp -a": "copy data",
        r"systemctl (stop|start|restart) xoriand": r"\1 service",
        r"systemctl (stop|start|restart) xorian-kiosk": r"\1 kiosk",
    }
    steps = []
    for line in (repository_root / "deploy" / script).read_text("utf-8").splitlines():
        if not line.lstrip().startswith("#"):
            matches = ((re.search(pattern, line), name) for pattern, name in known.items())
            steps += [match.expand(name) for match, name in matches if match][:1]
    return [step for step in steps if step]
