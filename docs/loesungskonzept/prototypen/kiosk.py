#!/usr/bin/env python3
"""Prototyp des Kioskfensters: zeigt nur die eigene Oberfläche, alles andere ist nicht erreichbar."""
import os, sys
from PySide6.QtCore import QUrl, Qt, QTimer
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication

ZIEL = QUrl(os.environ.get("XORIAN_URL", "http://127.0.0.1:8400/"))


class Seite(QWebEnginePage):
    abgewiesen = False                                        # unterscheidet „fremde Adresse" von „Service weg"
    def acceptNavigationRequest(self, url, art, hauptrahmen):
        erlaubt = (url.scheme(), url.host(), url.port()) == (ZIEL.scheme(), ZIEL.host(), ZIEL.port())
        if not erlaubt: self.abgewiesen = True; print("abgewiesen:", url.toString(), flush=True)
        return erlaubt
    def createWindow(self, art): return None                  # keine neuen Fenster


app = QApplication(sys.argv); app.setOverrideCursor(Qt.BlankCursor) if os.environ.get("XORIAN_OHNE_MAUS") else None
v = QWebEngineView(); s = Seite(QWebEngineProfile("xorian", v), v); v.setPage(s); v.setContextMenuPolicy(Qt.NoContextMenu); v.setWindowFlag(Qt.FramelessWindowHint)
def geladen(ok):
    if not ok and s.abgewiesen: s.abgewiesen = False; return    # die Oberfläche bleibt einfach stehen
    print("geladen" if ok else "Service nicht erreichbar, neuer Versuch", flush=True)
    if not ok: QTimer.singleShot(1000, lambda: v.load(ZIEL))
    elif os.environ.pop("XORIAN_TEST", None): s.runJavaScript("location.href='http://example.com/'"); s.runJavaScript("window.open('http://example.com/')")
# show() statt showFullScreen(): cage zieht das Fenster selbst auf volle Größe und stürzt sonst ab (0.2.1, wlroots-Assertion)
s.loadFinished.connect(geladen); v.load(ZIEL); v.show(); sys.exit(app.exec())
