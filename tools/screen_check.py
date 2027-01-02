#!/usr/bin/env python3
"""Prüfe das Fenster am Bildschirm der Maschine in allem, was ihm zustoßen kann (ADR-0033).

SAFETY: Ohne dieses Fenster gibt es an der Maschine kein „Stopp“. Es läuft hier wirklich, unter
``cage`` und mit einem gedachten Bildschirm. Nachgebildet ist nur der Service mit seiner Seite.

Braucht ``cage``, ``grim`` und PySide6, so wie sie die Installation mitbringt.
"""

from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Final

REPOSITORY: Final = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "deploy"))

from screen.rules import is_empty  # noqa: E402

_PAGE: Final = """<!doctype html><meta charset="utf-8"><title>Seite</title>
<style>body{background:linear-gradient(90deg,#123,#def);font:40px sans-serif}</style>
<h1>Seite</h1><p id="p"></p><script>
p.textContent = navigator.userAgent;
fetch('/told/agent ' + encodeURIComponent(navigator.userAgent));
const next = async () => {
  const text = await (await fetch('/wish')).text();
  if (text) { new Function(text)(); fetch('/told/done'); }
  setTimeout(next, 50);
};
next();
</script>"""


class CheckError(Exception):
    """Das Fenster tut nicht, was es soll."""


class FakeService:
    """Liefert die Seite aus, sagt ihr, was sie tun soll, und merkt sich, was ankommt."""

    def __init__(self, port: int = 0) -> None:
        self.opened = 0
        self.told: list[str] = []
        self.wishes: queue.Queue[str] = queue.Queue()
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                text = ""
                if self.path == "/":
                    service.opened += 1
                    text = _PAGE
                elif self.path == "/wish":
                    with_wish = not service.wishes.empty()
                    text = service.wishes.get() if with_wish else ""
                elif self.path.startswith("/told/"):
                    service.told.append(self.path.removeprefix("/told/"))
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(text.encode())

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self._server.server_port
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def end(self) -> None:
        """Antworte niemandem mehr."""
        self._server.shutdown()
        self._server.server_close()


class Screen:
    """Das Fenster unter ``cage``, auf einem Bildschirm, den es nur im Speicher gibt."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        folder.chmod(0o700)
        self.log = folder / "fenster.txt"
        environment = os.environ | {
            "XDG_RUNTIME_DIR": str(folder),
            "STATE_DIRECTORY": str(folder),
            "HOME": str(folder),
            "XORIAN_START_PAGE": str(folder / "start.html"),
            "QT_QPA_PLATFORM": "wayland",
            "WLR_BACKENDS": "headless",
            "WLR_LIBINPUT_NO_DEVICES": "1",
            "WLR_RENDERER": "pixman",
            "LANG": "C.UTF-8",
        }
        command = ["cage", "-s", "--", "python3", "-u", str(REPOSITORY / "deploy/screen/window.py")]
        with self.log.open("wb") as log:
            self.process = subprocess.Popen(command, env=environment, stdout=log, stderr=log)

    def point_to(self, port: int) -> None:
        """Lege die Startseite so hin, wie es der Service tut."""
        address = f"http://127.0.0.1:{port}/#key=geheim"
        text = f'<meta http-equiv="refresh" content="0; url={address}">'
        (self._folder / "start.html").write_text(text, encoding="utf-8")

    def picture(self) -> bytes:
        """Fotografiere den Bildschirm."""
        return subprocess.run(
            ["grim", "-t", "ppm", "-s", "0.2", "-"],
            env=os.environ | {"XDG_RUNTIME_DIR": str(self._folder), "WAYLAND_DISPLAY": "wayland-0"},
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        ).stdout

    def shows_something(self) -> bool:
        """Melde, ob etwas zu sehen ist."""
        return is_empty(self.picture()) is False

    def said(self, text: str) -> int:
        """Zähle, wie oft das Fenster etwas gesagt hat."""
        return self.log.read_text("utf-8", errors="replace").count(text)

    def kill_the_page(self) -> None:
        """Lass den Prozess der Seite abstürzen, den jüngsten von Qt."""
        pattern = "[t]ype=(renderer|zygote)"
        subprocess.run(["pkill", "-9", "-n", "-f", pattern], check=True)


def _until(what: str, seconds: float, condition: Callable[[], object]) -> float:
    began = time.monotonic()
    while not condition():
        if time.monotonic() - began > seconds:
            raise CheckError(f"Nach {seconds:.0f} s gilt noch nicht: {what}")
        time.sleep(0.05)
    return time.monotonic() - began


def check(screen: Screen) -> None:
    """Spiele alles durch. Das erste, was nicht stimmt, beendet es."""

    def report(text: str, took: float | None = None) -> None:
        print(f"{text}{'' if took is None else f', nach {took:.1f} s'}", flush=True)

    took = _until("ohne Service sagt es das", 30.0, screen.shows_something)
    report("Ohne Service steht etwas da", took)

    service = FakeService()
    screen.point_to(service.port)
    took = _until("die Seite ist offen", 15.0, lambda: service.opened)
    _until("sie nennt sich", 10.0, lambda: any("XorianScreen" in told for told in service.told))
    _until("sie ist zu sehen", 20.0, screen.shows_something)
    # Ohne 3D-Karte beginnt es noch einmal, bis es weiß, wie es zeichnen soll.
    _until(
        "es zeichnet, wie es bleibt",
        60.0,
        lambda: re.search(
            r"Zeichnen \(\w+\): Seite True, 3D-Vorschau True", screen.log.read_text("utf-8")
        ),
    )
    report("Die Seite ist offen und zu sehen", took)

    def again(what: str, seconds: float, harm: Callable[[], object]) -> None:
        before = service.opened
        harm()
        took = _until(
            f"{what}, und die Seite kommt wieder", seconds, lambda: service.opened > before
        )
        _until("sie ist zu sehen", 15.0, screen.shows_something)
        report(what, took)

    again("Die Seite stürzt ab", 3.0, screen.kill_the_page)
    time.sleep(2.0)
    again("Die Seite friert ein", 20.0, lambda: service.wishes.put("for (;;) {}"))
    time.sleep(2.0)
    empty = "document.head.replaceChildren(); document.body.replaceChildren()"
    again("Die Seite ist leer", 45.0, lambda: service.wishes.put(empty))
    time.sleep(2.0)

    def does_nothing(what: str, script: str) -> None:
        before, opened = len(service.told), service.opened
        service.wishes.put(script)
        _until(f"{what}, und die Seite antwortet weiter", 5.0, lambda: len(service.told) > before)
        time.sleep(1.0)
        if service.opened != opened or not screen.shows_something():
            raise CheckError(f"{what}: Danach war die Seite nicht mehr dieselbe.")
        report(what)

    does_nothing(
        "Ein Hinweis des Browsers hält nichts auf", "alert('x'); confirm('y'); prompt('z')"
    )
    does_nothing("Ein zweites Fenster gibt es nicht", "window.open('/')")
    refused = screen.said("Abgewiesen")
    does_nothing("Eine fremde Adresse öffnet es nicht", "location.href = 'http://example.com/'")
    if screen.said("Abgewiesen") == refused:
        raise CheckError("Die fremde Adresse steht nicht im Protokoll.")

    service.end()
    screen.kill_the_page()
    time.sleep(2.0)
    _until("ohne Service sagt es das wieder", 10.0, screen.shows_something)
    service = FakeService(service.port)
    took = _until("der Service ist wieder da", 10.0, lambda: service.opened)
    report("Nach einem Ausfall des Service ist sie von selbst wieder da", took)

    screen.process.terminate()
    took = _until("es endet, wenn es soll", 5.0, lambda: screen.process.poll() is not None)
    report("Es endet, wenn es soll", took)


def main() -> int:
    """Starte das Fenster und prüfe es."""
    with tempfile.TemporaryDirectory() as folder:
        screen = Screen(Path(folder))
        try:
            check(screen)
        except (CheckError, subprocess.SubprocessError) as error:
            print(f"\n{error}\n\n{screen.log.read_text('utf-8', errors='replace')[-4000:]}")
            return 1
        finally:
            screen.process.kill()
            screen.process.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
