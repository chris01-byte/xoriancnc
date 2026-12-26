#!/usr/bin/env python3
"""Lass andere Geräte im Netz zusehen (ADR-0028).

    sudo deploy/configure-lan-access.py

Fragt nach den Namen des Rechners und einem Kennwort und schreibt ``lan-access.toml`` und
``lan-access.pem`` nach ``/etc/xoriancnc``. Bedienen kann von dort niemand. Wer die Freigabe
zurücknehmen will, löscht beide Dateien. Beides gilt ab dem nächsten Start des Service.

SAFETY: Runs as root, so it uses nothing but Python itself and the code of this repository.
"""

from __future__ import annotations

import argparse
import getpass
import grp
import hashlib
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service" / "src"))

from api.network_access import (  # noqa: E402
    DEFAULT_CONFIGURATION,
    NetworkAccessError,
    make_password_hash,
)

# Länger nehmen Geräte von Apple kein Zertifikat an.
VALID_DAYS = 825
# Läuft es bald ab, entsteht mit dem nächsten Kennwort ein neues.
RENEW_BEFORE_DAYS = 90
_HOST_NAME = re.compile(
    r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,62})(\.[a-z0-9]([a-z0-9-]{0,62}))*"
)


def main(argv: Sequence[str] | None = None) -> int:
    """Frage alles ab. Das Kennwort steht danach nirgends, nur sein Hash."""
    parser = argparse.ArgumentParser(description=str(__doc__).partition("\n")[0])
    parser.add_argument("--file", type=Path, default=DEFAULT_CONFIGURATION)
    parser.add_argument(
        "--address",
        default="0.0.0.0",
        help="IPv4-Adresse dieses Rechners, unter der er wartet, sonst alle",
    )
    parser.add_argument("--group", default="xorian", help="darf die Dateien lesen")
    arguments = parser.parse_args(argv)
    suggested = suggested_names()
    print("Unter welchen Namen oder Adressen rufen andere Geräte diesen Rechner auf?")
    answer = (
        input(f"Mit Leerzeichen getrennt [{' '.join(suggested)}]: ").lower().split()
    )
    password = getpass.getpass("Kennwort zum Zusehen (mindestens 8 Zeichen): ")
    if password != getpass.getpass("Noch einmal: "):
        print("Die Eingaben stimmen nicht überein.", file=sys.stderr)
        return 2
    try:
        names = checked_names(answer or suggested)
        is_new = write_release(
            arguments.file, arguments.address, names, password, arguments.group
        )
    except (NetworkAccessError, OSError, subprocess.SubprocessError) as error:
        print(f"Nichts geändert: {error}", file=sys.stderr)
        return 2
    print(f"\nAb dem nächsten Start des Service: https://{names[0]}:8443")
    print(
        "Das Zertifikat ist neu. Offene Seiten auf anderen Geräten bitte neu laden."
        if is_new
        else "Das Zertifikat ist dasselbe wie bisher."
    )
    print(
        "Beim ersten Öffnen warnt der Browser. Dann diesen Fingerabdruck vergleichen (SHA-256):"
    )
    print(fingerprint(arguments.file.with_suffix(".pem")))
    return 0


def suggested_names() -> list[str]:
    """Schlage den Namen im lokalen Netz und die jetzigen Adressen vor."""
    name = socket.gethostname().partition(".")[0].lower()
    found = subprocess.run(
        ["hostname", "-I"], check=False, capture_output=True, text=True
    ).stdout
    addresses = [part for part in found.split() if ":" not in part]
    return [f"{name}.local", *addresses]


def checked_names(names: Sequence[str]) -> list[str]:
    """Lass nur zu, was in Zertifikat und Freigabe als Name taugt."""
    for name in names:
        if name.replace(".", "").isdigit():
            _checked_address(name)
        elif not _HOST_NAME.fullmatch(name):
            raise NetworkAccessError(f"„{name}“ ist kein Name eines Rechners.")
    return list(dict.fromkeys(names))


def _checked_address(address: str) -> None:
    try:
        ipaddress.IPv4Address(address)
    except ValueError as error:
        raise NetworkAccessError(
            f"„{address}“ ist keine IPv4-Adresse wie 192.168.1.20."
        ) from error


def write_release(
    file: Path, address: str, names: Sequence[str], password: str, group: str | None
) -> bool:
    """Schreibe Zertifikat und Freigabe. Erst wenn beide fertig sind, gelten sie.

    Zurück kommt, ob das Zertifikat neu ist. Nur für ein neues Kennwort lohnt es nicht: Jedes Gerät
    müsste es erst wieder annehmen, und eine offene Seite verbände sich nie wieder.
    """
    _checked_address(address)
    settings = {"address": address, "names": list(names)}
    settings["password_hash"] = make_password_hash(password)
    lines = [
        "[lan_access]",
        *(f"{key} = {json.dumps(value)}" for key, value in settings.items()),
    ]
    certificate = file.with_suffix(".pem")
    file.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    is_new = not _still_fits(certificate, names)
    with tempfile.TemporaryDirectory(dir=file.parent) as directory:
        new_certificate, new_file = Path(directory, "pem"), Path(directory, "toml")
        new_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _restrict(new_file, group)
        if is_new:
            create_certificate(new_certificate, names)
            _restrict(new_certificate, group)
            os.replace(new_certificate, certificate)
        os.replace(new_file, file)
    return is_new


def _still_fits(certificate: Path, names: Sequence[str]) -> bool:
    """Ob das Zertifikat für genau diese Namen gilt und nicht bald abläuft."""
    seconds = str(RENEW_BEFORE_DAYS * 24 * 60 * 60)
    stated = subprocess.run(
        [
            *("openssl", "x509", "-in", str(certificate), "-noout"),
            *("-ext", "subjectAltName", "-checkend", seconds),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    found = re.findall(r"(?:DNS|IP Address):([^\s,]+)", stated.stdout)
    return stated.returncode == 0 and set(found) == set(names)


def _restrict(path: Path, group: str | None) -> None:
    """Als root: Ändern darf nur root, lesen auch der Service. Sonst nur man selbst."""
    if os.geteuid() != 0 or group is None:
        path.chmod(0o600)
        return
    try:
        os.chown(path, 0, grp.getgrnam(group).gr_gid)
    except KeyError as error:
        raise NetworkAccessError(
            f"Die Gruppe {group} gibt es nicht. Zuerst deploy/install.sh ausführen."
        ) from error
    path.chmod(0o640)


def create_certificate(path: Path, names: Sequence[str]) -> None:
    """Stelle ein Zertifikat für diese Namen aus, mit dem privaten Schlüssel in derselben Datei."""
    others = ",".join(
        f"{'IP' if name.replace('.', '').isdigit() else 'DNS'}:{name}" for name in names
    )
    # Mit eigener Vorlage hängt das Ergebnis nicht davon ab, was der Rechner mitbringt.
    template = path.with_suffix(".cnf")
    template.write_text(
        "[req]\nprompt = no\ndistinguished_name = name\nx509_extensions = extensions\n"
        f"[name]\nCN = {names[0]}\n[extensions]\nsubjectAltName = {others}\n"
        "basicConstraints = critical,CA:FALSE\nkeyUsage = critical,digitalSignature\n"
        "extendedKeyUsage = serverAuth\n",
        encoding="ascii",
    )
    command = (
        "openssl req -x509 -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes"
    )
    subprocess.run(
        [
            *command.split(),
            *("-sha256", "-days", str(VALID_DAYS), "-config", str(template)),
            *("-keyout", str(path), "-out", str(path.with_suffix(".crt"))),
        ],
        check=True,
        capture_output=True,
    )
    with path.open("a", encoding="ascii") as file:
        file.write(path.with_suffix(".crt").read_text(encoding="ascii"))


def fingerprint(certificate: Path) -> str:
    """Nenne den Fingerabdruck so, wie Browser ihn anzeigen."""
    text = certificate.read_text(encoding="ascii")
    encoded = ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERTIFICATE") :])
    return hashlib.sha256(encoded).digest().hex(":").upper()


if __name__ == "__main__":
    raise SystemExit(main())
