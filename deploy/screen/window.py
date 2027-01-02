#!/usr/bin/python3
"""Das Fenster am Rechner der Maschine (ADR-0033). ``cage`` zeigt es und sonst nichts.

Es kennt genau eine Adresse, die des Service. Den Zugangsschlüssel liest es aus der Startseite, die
er ablegt. Stürzt die Seite ab, friert sie ein oder ist nichts von ihr zu sehen, behebt es das
selbst. Hängt das Fenster, startet systemd es neu.
"""

from __future__ import annotations

import os
import platform
import signal
import socket
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Final

sys.path[0] = str(Path(__file__).resolve().parents[1])

from screen.rules import (  # noqa: E402
    WAYS_TO_DRAW,
    DrawingMemory,
    Patience,
    belongs_to,
    is_empty,
    target_in,
    waiting_page,
)

START_PAGE: Final = Path(os.environ.get("XORIAN_START_PAGE", "/run/xoriancnc/start.html"))
STATE: Final = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/xorian-screen"))
_ANSWERS_WITHIN_SECONDS: Final = 5.0
_LOADS_WITHIN_SECONDS: Final = 20.0
_IS_LONG_SECONDS: Final = 120.0
_LOOKS_EVERY_SECONDS: Final = 10.0
_LOOK_TAKES_AT_MOST_MS: Final = 15_000
_ASKS_EVERY_MS: Final = 1000
_SETTLES_WITHIN_MS: Final = 3000
_BLANK_LOOKS: Final = 3
"""Erst wenn so oft hintereinander nichts zu sehen war, liegt es an der Art zu zeichnen. Ein
langsamer Rechner braucht nach dem Laden noch eine Weile."""
_HAS_PREVIEW: Final = "!!document.createElement('canvas').getContext('webgl2')"


def _computer() -> str:
    """Kennzeichne alles, wovon abhängt, was zu sehen ist.

    Dazu gehört die Version: Ist ihre Seite leer, liegt es nicht an der Art zu zeichnen. Nach dem
    Zurückgehen gilt deshalb nicht, was mit ihr war.
    """
    from PySide6.QtCore import qVersion

    cards = []
    for device in sorted(Path("/sys/class/drm").glob("card?/device/uevent")):
        with suppress(OSError):
            cards.append(device.read_text(encoding="ascii", errors="replace"))
    version = Path(__file__).resolve().parents[2].name
    return f"{version} {qVersion()} {platform.release()} {''.join(cards)}"


def main() -> int:
    """Zeige die Oberfläche, bis jemand das Fenster beendet."""
    memory = DrawingMemory.read(STATE / "drawing.json", _computer())
    way = memory.best
    # Der Browser liest das nur einmal, beim ersten Mal, dass ihn jemand lädt.
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(
        # Ohne Vergrößern und Zurückwischen, sonst wäre „Stopp“ nicht mehr dort, wo er hingehört.
        [WAYS_TO_DRAW[way], "--disable-pinch", "--overscroll-history-navigation=0", "--lang=de"]
    )
    # SAFETY: Otherwise Qt takes the window for hidden if the compositor needs more than 100 ms for
    # one picture, and then it draws no more. On a slow or busy computer the first picture stayed
    # for ever, with old positions on it, while everything else went on (B-471).
    os.environ["QT_WAYLAND_FRAME_CALLBACK_TIMEOUT"] = "-1"
    from PySide6.QtWidgets import QApplication

    application = QApplication(sys.argv[:1])
    window = _window_class()(memory, way)
    window.show()  # Nie showFullScreen(): cage 0.2.1 stürzt ab, wenn ein Programm das verlangt.
    for number in (signal.SIGTERM, signal.SIGINT):
        # Nicht quit(): Das fragt zuerst das Fenster, und das lässt sich nicht schließen.
        signal.signal(number, lambda *_: application.exit(0))
    return application.exec()


def _say(text: str) -> None:
    print(text, flush=True)


def _tell_systemd(text: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET", "")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    with suppress(OSError), socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd:
        systemd.sendto(text.encode(), address)


def _window_class() -> type:
    """Baue die Klasse erst hier: Beim Laden von Qt steht die Art zu zeichnen schon fest."""
    from PySide6.QtCore import QEvent, QObject, QProcess, Qt, QTimer, QUrl
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView

    class Page(QWebEnginePage):
        """Eine Seite, die nirgendwo anders hingeht."""

        target = ""

        def acceptNavigationRequest(self, url: QUrl, *_: object) -> bool:  # noqa: N802
            address = url.toString()
            if address.startswith("data:text/html") or belongs_to(address, self.target):
                return True
            _say(f"Abgewiesen: {url.host()}")
            return False

        def createWindow(self, *_: object) -> None:  # noqa: N802
            """Es gibt nur dieses eine Fenster."""

        def chooseFiles(self, *_: object) -> list[str]:  # noqa: N802
            """SAFETY: A file dialog would lie over „Stopp“. The page has a list of its own."""
            return []

        def javaScriptAlert(self, *_: object) -> None:  # noqa: N802
            """SAFETY: Such a box would lie over „Stopp“ as well."""

        def javaScriptConfirm(self, *_: object) -> bool:  # noqa: N802
            return True

        def javaScriptPrompt(self, *_: object) -> tuple[bool, str]:  # noqa: N802
            return False, ""

    class Window(QWebEngineView):
        """Das Fenster und seine Aufsicht über die Seite."""

        def __init__(self, memory: DrawingMemory, way: str) -> None:
            super().__init__()
            self._memory, self._way = memory, way
            # Ohne Namen behält es nichts auf der Platte, auch den Zugangsschlüssel nicht.
            profile = QWebEngineProfile(self)
            profile.setHttpUserAgent(f"{profile.httpUserAgent()} XorianScreen")
            profile.setHttpAcceptLanguage("de")
            profile.downloadRequested.connect(lambda download: download.cancel())
            settings = profile.settings()
            for attribute, value in (
                (QWebEngineSettings.WebAttribute.PdfViewerEnabled, False),
                (QWebEngineSettings.WebAttribute.PluginsEnabled, False),
                (QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, False),
                (QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False),
                (QWebEngineSettings.WebAttribute.ShowScrollBars, True),
            ):
                settings.setAttribute(attribute, value)
            self._page = Page(profile, self)
            self._page.permissionRequested.connect(lambda permission: permission.deny())
            self._page.loadFinished.connect(self._has_loaded)
            self._page.renderProcessTerminated.connect(self._has_crashed)
            self.setPage(self._page)
            self.setWindowTitle("XorianCNC")
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            self._is_shown = False
            self._is_loading = False
            self._waits_since = time.monotonic()
            self._told_how_long = False
            self._empty_looks = 0
            self._looked_at = 0.0
            self._loading_since = 0.0
            self._why_it_ends = ""
            self._can_look = True
            self._camera: QProcess | None = None
            self._patience = Patience(_ANSWERS_WITHIN_SECONDS)
            self._watch = QTimer(self)
            self._watch.timeout.connect(self._look_after_the_page)
            self._watch.start(_ASKS_EVERY_MS)
            _say(f"Das Fenster ist da und zeichnet so: {way}.")
            self._show_waiting_page()
            self._try_to_open()

        # ---- Öffnen --------------------------------------------------------------------------

        def _try_to_open(self) -> bool:
            """Öffne die Oberfläche, wenn der Service antwortet. Melde, ob er das tut."""
            target = None
            with suppress(OSError):
                target = target_in(START_PAGE.read_text(encoding="utf-8"))
            if target is None or not _answers(target):
                return False
            self._page.target = target
            self._is_loading = True
            self._loading_since = time.monotonic()
            self._page.load(QUrl(target))
            return True

        def _show_waiting_page(self) -> None:
            self._told_how_long = is_long = self._waits_for_long
            self._page.setHtml(waiting_page(is_long=is_long))

        @property
        def _waits_for_long(self) -> bool:
            return time.monotonic() - self._waits_since > _IS_LONG_SECONDS

        def _has_loaded(self, succeeded: bool) -> None:
            if not self._is_loading:
                return  # Das war nur die Seite zum Warten.
            self._is_loading = False
            if not succeeded:
                _say("Die Oberfläche ließ sich nicht laden. Gleich noch einmal.")
                self._lose_the_page()
                return
            self._is_shown, self._empty_looks = True, 0
            self._patience.begin(time.monotonic())
            QTimer.singleShot(_SETTLES_WITHIN_MS, self._judge_the_drawing)

        def _lose_the_page(self) -> None:
            self._is_shown = self._is_loading = False
            self._waits_since = time.monotonic()
            self._show_waiting_page()

        # ---- Aufsicht ------------------------------------------------------------------------

        def _look_after_the_page(self) -> None:
            """Sieh jede Sekunde nach, ob die Seite noch lebt."""
            now = time.monotonic()
            _tell_systemd("WATCHDOG=1")
            if not self._is_shown:
                if self._is_loading and now - self._loading_since < _LOADS_WITHIN_SECONDS:
                    return
                if not self._try_to_open() and self._waits_for_long and not self._told_how_long:
                    self._show_waiting_page()
                return
            self._page.runJavaScript("1", 0, lambda _one: self._patience.heard(time.monotonic()))
            if self._patience.is_over(now):
                self._end_the_page("Die Seite antwortet nicht mehr.")
            elif now - self._looked_at > _LOOKS_EVERY_SECONDS:
                self._looked_at = now
                self._look_at_the_screen(self._count_empty_looks)

        def _end_the_page(self, why: str) -> None:
            """Beende den Prozess der Seite. Danach lädt sie sich von selbst neu."""
            self._why_it_ends = why
            process = self._page.renderProcessPid()
            if process > 0:
                with suppress(ProcessLookupError, PermissionError):
                    os.kill(process, signal.SIGKILL)
                    return
            self._lose_the_page()

        def _has_crashed(self, *_: object) -> None:
            _say(f"{self._why_it_ends or 'Die Seite ist abgestürzt.'} Sie wird neu geladen.")
            self._why_it_ends = ""
            self._is_shown = self._is_loading = False

            def open_again() -> None:
                if not self._try_to_open():
                    self._lose_the_page()

            # Nicht in diesem Aufruf: Der Browser räumt gerade erst auf.
            QTimer.singleShot(0, open_again)

        # ---- Zeichnen ------------------------------------------------------------------------

        def _look_at_the_screen(self, tell: Callable[[bool], None]) -> None:
            """Sieh nach, was wirklich auf dem Bildschirm steht, und sage, ob er leer ist.

            SAFETY: Not with ``grab()``. That asks the window what it would draw, and it answered
            with the whole page while nothing of it was to be seen.
            """
            if self._camera is not None:
                QTimer.singleShot(_ASKS_EVERY_MS, lambda: self._look_at_the_screen(tell))
                return
            self._camera = camera = QProcess(self)

            def develop(*_: object) -> None:
                if self._camera is not camera:
                    return  # „finished“ und „errorOccurred“ kommen auch beide.
                self._camera = None
                picture = camera.readAllStandardOutput().data()
                why = camera.errorString()
                camera.deleteLater()
                is_blank = is_empty(picture)
                if is_blank is not None:
                    tell(is_blank)
                elif self._can_look:
                    self._can_look = False  # Einmal genügt. Alles andere geht trotzdem.
                    _say(f"Der Bildschirm lässt sich nicht ansehen: {why}")

            camera.finished.connect(develop)
            camera.errorOccurred.connect(develop)
            patience = QTimer(camera)
            patience.setSingleShot(True)
            patience.timeout.connect(camera.kill)
            patience.start(_LOOK_TAKES_AT_MOST_MS)
            camera.start("grim", ["-t", "ppm", "-s", "0.2", "-"])

        def _count_empty_looks(self, is_blank: bool) -> None:
            self._empty_looks = self._empty_looks + 1 if is_blank else 0
            if self._is_shown and self._empty_looks >= 2:
                self._empty_looks = 0
                self._end_the_page("Von der Seite ist nichts mehr zu sehen.")

        def _judge_the_drawing(self, blank_looks: int = 0) -> None:
            """Sieh nach, ob die Seite wirklich zu sehen ist, und wechsle sonst die Art zu zeichnen.

            SAFETY: In the trial the page said „loaded“, and the screen stayed empty.
            """
            if not self._is_shown or self._way in self._memory.seen:
                return

            def judge(is_blank: bool) -> None:
                if is_blank and blank_looks + 1 < _BLANK_LOOKS:
                    again = partial(self._judge_the_drawing, blank_looks + 1)
                    QTimer.singleShot(_SETTLES_WITHIN_MS, again)
                    return
                if is_blank:
                    self._draw_differently(page=False, preview=False)
                    return
                self._page.runJavaScript(
                    _HAS_PREVIEW,
                    0,
                    lambda has: self._draw_differently(page=True, preview=bool(has)),
                )

            self._look_at_the_screen(judge)

        def _draw_differently(self, *, page: bool, preview: bool) -> None:
            self._memory.note(self._way, page=page, preview=preview)
            _say(f"Zeichnen ({self._way}): Seite {page}, 3D-Vorschau {preview}.")
            if not any(shows for shows, _ in self._memory.seen.values()) and len(
                self._memory.seen
            ) == len(WAYS_TO_DRAW):
                self._memory.forget()
            if self._memory.best != self._way:
                _say(f"Das Fenster zeichnet ab jetzt so: {self._memory.best}.")
                # Derselbe Prozess, also bleibt auch cage. Anders ist es im Browser nicht zu ändern.
                os.execv(sys.executable, [sys.executable, *sys.argv])

        # ---- Was es hier nicht gibt ------------------------------------------------------------

        def event(self, event: QEvent) -> bool:
            if event.type() == QEvent.Type.ChildAdded:
                event.child().installEventFilter(self)  # type: ignore[attr-defined]
            return super().event(event)

        def eventFilter(self, _watched: QObject, event: QEvent) -> bool:  # noqa: N802
            """Strg und Mausrad vergrößern hier nichts."""
            return isinstance(event, QWheelEvent) and bool(
                event.modifiers() & Qt.KeyboardModifier.ControlModifier
            )

        def closeEvent(self, event: QEvent) -> None:  # noqa: N802
            event.ignore()

    return Window


def _answers(target: str) -> bool:
    """Melde, ob hinter dieser Adresse jemand zuhört."""
    port = int(target.partition("//")[2].partition("/")[0].rpartition(":")[2])
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


if __name__ == "__main__":
    sys.exit(main())
