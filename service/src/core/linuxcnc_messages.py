"""Häufige Meldungen von LinuxCNC auf Deutsch.

LinuxCNC spricht Englisch und nennt Gelenknummern statt Achsen. Übersetzt ist nur, was hier steht.
Der Wortlaut bleibt immer dabei: Nach ihm lässt sich suchen, und in einer neuen Fassung kann er
anders heißen. Nichts im Service wertet diese Texte aus.

Dazu kommt, was hinter der Ausgabe eines gescheiterten Starts steckt (:func:`why_no_start`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Sequence

from core.custom_hal import CUSTOM_HAL_FILE
from core.state_machine import AXES

_LOGGER = logging.getLogger("xoriand.messages")

_SIDES = {"positive": "plus", "max": "plus", "negative": "minus", "min": "minus"}
_MOVES = {"Linear": "Die Gerade", "Circular": "Der Kreisbogen", "Probe": "Die Antastfahrt"}
# Kommt nie allein. Warum LinuxCNC die Fahrt nicht annimmt, steht in der Meldung davor.
_NAMES_NO_REASON = "invalid params in linear command"
# Darin fährt eine Achse vom ausgelösten Referenzschalter weg (home_state_t in homing.c).
_LEAVING_THE_SWITCH = {"5", "10", "14"}

# Der Wortlaut in der Schreibweise von printf, genau wie im Quelltext. Ein Test am echten LinuxCNC
# sucht jeden davon in den installierten Dateien.
KNOWN_MESSAGES: dict[str, str] = {
    # Bewegung und Antriebe
    "joint %d following error": (
        "Schleppfehler: Achse {0:axis} ist der Vorgabe nicht schnell genug gefolgt."
    ),
    "joint %d on limit switch error": "Endschalter an Achse {0:axis} ausgelöst.",
    "joint %d amplifier fault": "Der Antrieb der Achse {0:axis} meldet eine Störung.",
    "spindle %d amplifier fault": "Der Antrieb der Spindel meldet eine Störung.",
    "motion stopped by enable input": "Die Freigabe für die Achsen ist weggefallen.",
    "can't enable motion, enable input is false": (
        "Einschalten nicht möglich: Die Freigabe für die Achsen fehlt."
    ),
    "Exceeded NEGATIVE soft limit (%.5f) on joint %d": (
        "Achse {1:axis} steht hinter ihrer Grenze bei {0:mm} mm, Richtung minus."
    ),
    "Exceeded POSITIVE soft limit (%.5f) on joint %d": (
        "Achse {1:axis} steht hinter ihrer Grenze bei {0:mm} mm, Richtung plus."
    ),
    "%s move on line %d would exceed %c's %s limit": (
        "{1:line}: {0:move} führte über die Grenze der Achse {2} hinaus, Richtung {3:side}."
    ),
    "%s move on line %d would exceed joint %d's positive limit": (
        "{1:line}: {0:move} führte über die Grenze der Achse {2:axis} hinaus, Richtung plus."
    ),
    "%s move on line %d would exceed joint %d's negative limit": (
        "{1:line}: {0:move} führte über die Grenze der Achse {2:axis} hinaus, Richtung minus."
    ),
    "invalid params in linear command": "LinuxCNC nimmt die Gerade nicht an.",
    "Can't jog joint %d further past max soft limit.": (
        "Achse {0:axis} steht schon an ihrer Grenze, Richtung plus."
    ),
    "Can't jog joint %d further past min soft limit.": (
        "Achse {0:axis} steht schon an ihrer Grenze, Richtung minus."
    ),
    "Can't jog joint %d further past max hard limit.": (
        "Achse {0:axis} steht schon auf ihrem Endschalter, Richtung plus."
    ),
    "Can't jog joint %d further past min hard limit.": (
        "Achse {0:axis} steht schon auf ihrem Endschalter, Richtung minus."
    ),
    "Can't jog joint when not enabled.": "Joggen geht nur mit eingeschalteter Maschine.",
    (
        "Unexpected realtime delay on task %d with period %ld\n"
        "This Message will only display once per session.\n"
        "Run the Latency Test and resolve before continuing."
    ): (
        "Der Echtzeitteil kam zu spät an die Reihe. An einer echten Maschine erst den Rechner "
        "prüfen (latency-histogram), dann weiterarbeiten. Das steht nur einmal je Start hier."
    ),
    "Can't run a program when not homed": (
        "Das Programm startet nicht: Nicht alle Achsen sind referenziert."
    ),
    "Can't issue MDI command when not homed": (
        "Die MDI-Zeile läuft nicht: Nicht alle Achsen sind referenziert."
    ),
    # Referenzfahrt
    "hit limit in home state j=%d": (
        "Referenzfahrt der Achse {0:axis} abgebrochen: Sie hat einen Endschalter erreicht."
    ),
    "j%d hit limit in home state %d": (
        "Referenzfahrt der Achse {0:axis} abgebrochen: Sie hat einen Endschalter erreicht."
    ),
    "j%d end of move in home state %d": (
        "Referenzfahrt der Achse {0:axis} abgebrochen: Der Referenzschalter {1:switch}."
    ),
    "Cannot home while shared home switch is closed j=%d": (
        "Referenzfahrt der Achse {0:axis} nicht möglich: Ein gemeinsamer Referenzschalter ist "
        "schon ausgelöst."
    ),
    "Cannot unhome while homing, joint %d": (
        "Achse {0:axis} war beim Ausschalten noch in der Referenzfahrt. Sie hat keine Referenz."
    ),
    "Home switch active before start of latch move j=%d": (
        "Referenzfahrt der Achse {0:axis} abgebrochen: Der Referenzschalter war zu früh ausgelöst."
    ),
    "Home switch inactive before start of backoff move j=%d": (
        # SAFETY: Whoever simply starts again sends her on into her end stop.
        "Referenzfahrt der Achse {0:axis} abgebrochen: Der Referenzschalter war schon wieder frei. "
        "Die Achse steht wahrscheinlich dahinter. Erst von Hand zurückstellen, dann neu beginnen. "
        "Sie sucht zu schnell, oder ihr Nocken ist zu kurz."
    ),
    # Taster
    "G38.2 move finished without making contact.": (
        "Antasten beendet, der Taster hat nichts berührt."
    ),
    "Probe is already tripped when starting G38.2 or G38.3 move": (
        "Antasten nicht möglich: Der Taster ist schon ausgelöst."
    ),
    "Probe tripped during non-probe move.": (
        "Der Taster hat während einer Fahrt ausgelöst, die kein Antasten war."
    ),
    "Probe tripped during homing motion.": "Der Taster hat während der Referenzfahrt ausgelöst.",
    "Probe tripped during a joint jog.": "Der Taster hat beim Joggen ausgelöst.",
    "Probe tripped during a coordinate jog.": "Der Taster hat beim Joggen ausgelöst.",
    "Jog aborted by jog-stop": (
        "Der Jog ist angehalten: Taster oder Messtaster hat ausgelöst, oder die Steuerung war kurz "
        "überlastet."
    ),
    # G-Code
    "Bad character '%c' used": "Unzulässiges Zeichen „{0}“.",
    "Bad character '\\%03o' used": "Umlaute und Sonderzeichen gehen nur in Kommentaren.",
    "Unknown g code used": "Diesen G-Befehl gibt es nicht.",
    "Unknown m code used: M%d": "Den Befehl M{0} gibt es nicht.",
    "Cannot do g1 with zero feed rate": "Zu G1 fehlt der Vorschub F.",
    "Cannot make arc with zero feed rate": "Zu G2 oder G3 fehlt der Vorschub F.",
    "Cannot probe with zero feed rate": "Zum Antasten fehlt der Vorschub F.",
    "Requested tool %d not found in the tool table": (
        "Werkzeug T{0} steht nicht in der Werkzeugtabelle."
    ),
    "Need tool prepared -Txx- for toolchange": "Zu M6 fehlt die Werkzeugnummer T.",
    "Two g codes used from same modal group": (
        "Zwei G-Befehle in einem Satz, die sich gegenseitig ausschließen."
    ),
    "Two m codes used from same modal group": (
        "Zwei M-Befehle in einem Satz, die sich gegenseitig ausschließen."
    ),
    "Cannot use axis values without a g code that uses them": (
        "Ein Weg ohne Befehl: Vor X, Y oder Z fehlt etwa G0 oder G1."
    ),
    "Unclosed comment found": "Ein Kommentar ist nicht geschlossen, es fehlt „)“.",
    "R i j k words all missing for arc": "Zum Kreisbogen fehlen R oder I, J und K.",
    "Mixed radius ijk format for arc": (
        "Ein Kreisbogen hat entweder R oder I, J und K, nicht beides."
    ),
    "Named parameter #<%s> not defined": "Der Parameter #<{0}> hat keinen Wert.",
}

_PLACEHOLDERS = {
    "d": r"(-?\d+)",
    "ld": r"(-?\d+)",
    "c": "(.)",
    "s": "(.+?)",
    "03o": r"(\d{3})",
    ".5f": r"(-?\d+\.\d+)",
}


class _Part(str):
    """Ein Teil einer Meldung, der sich etwa als Achse, Zeile, Richtung oder Länge schreibt."""

    def __format__(self, kind: str) -> str:
        if kind == "axis":
            number = int(self)
            # SAFETY: -1 would be the last axis for Python.
            is_known = 0 <= number < len(AXES)
            return AXES[number].upper() if is_known else f"mit der Nummer {number}"
        if kind == "line":
            return "MDI-Zeile" if self == "0" else f"Zeile {self}"
        if kind == "side":
            return _SIDES.get(self, str(self))
        if kind == "switch":
            return "ging nicht aus" if self in _LEAVING_THE_SWITCH else "kam nicht"
        if kind == "mm":
            return f"{float(self):g}".replace(".", ",")
        if kind == "move":
            return _MOVES.get(self, "Die Bewegung")
        return str(self)


def _pattern(wording: str) -> re.Pattern[str]:
    pieces = re.split(r"%(\.5f|ld|03o|[dcs])", wording)
    return re.compile(
        "".join(
            _PLACEHOLDERS[piece] if index % 2 else re.escape(piece)
            for index, piece in enumerate(pieces)
        )
    )


_KNOWN = [(_pattern(wording), german) for wording, german in KNOWN_MESSAGES.items()]


def in_german(text: str) -> str | None:
    """Übersetze eine Meldung von LinuxCNC, ``None``, wenn sie hier nicht steht."""
    try:
        for pattern, german in _KNOWN:
            found = pattern.fullmatch(text.strip())
            if found is not None:
                return german.format(*map(_Part, found.groups()))
    except Exception:
        # SAFETY: The message itself matters. The machine process calls this as well, and an error
        # there ends the whole control.
        _LOGGER.exception("Meldung nicht übersetzt: %s", text)
    return None


def says_nothing_new(text: str, told: Collection[str]) -> bool:
    """Ob eine Fehlermeldung nur wiederholt, was der Bediener schon weiß.

    Eine Fahrt über eine Grenze meldet LinuxCNC dreimal: für die Achse, für ihr Gelenk und danach
    noch einmal ohne Grund. Auf Deutsch lauten die ersten beiden gleich.
    """
    if text == _NAMES_NO_REASON:
        return bool(told)
    german = in_german(text)
    return german is not None and german in map(in_german, told)


def with_original(text: str) -> str:
    """Nenne eine Meldung auf Deutsch und dahinter im Wortlaut, für Texte aus einem Stück."""
    german = in_german(text)
    return f"LinuxCNC meldet: {text}" if german is None else f"{german} (LinuxCNC: {text})"


# Die eigenen Zeilen der Maschine liest LinuxCNC aus einer Kopie mit demselben Namen.
_OWN_LINE = re.compile(rf"(?:^|/){re.escape(CUSTOM_HAL_FILE.name)}:(\d+): (?!Warning)(.+)")
# So klingt der Treiber hm2_eth, aufgezeichnet mit einer nachgebildeten Karte.
_NO_ANSWER = re.compile(r"hm2_eth: ERROR: Could not retrieve hardware address \(MAC\) of ([\d.]+)")
_NO_NETWORK = re.compile(r"hm2_eth: ERROR: can't connect")
_DISCOVERED = re.compile(r"hm2_eth: discovered (\S+)")
_UNKNOWN_CARD = re.compile(r"function 'hm2_[^']+\.read' not found")
_UNKNOWN_PIN = re.compile(r"[Pp]in 'hm2_\w+\.0\.(\w+)[^']*' (?:does not exist|not found)")
_BEHIND_THE_SERIAL_LINE = {"sserial", "7i76"}
_NOISE = re.compile(
    # Der Treiber zählt jeden einzelnen Pin der Karte auf, das Startskript nennt nur Dateien.
    r"IO Pin \d+ \(|^LinuxCNC terminated with an error|^and$|linuxcnc_(?:debug|print)\.txt$"
    r"|^as well as in the output of the shell|^libnml/cms/"
)


def says_nothing(line: str) -> bool:
    """Melde, ob diese Zeile der Ausgabe beim Start nur den Platz für die wichtigen nimmt."""
    return _NOISE.search(line) is not None


def why_no_start(output: Sequence[str]) -> str | None:
    """Sage, was hinter einem gescheiterten Start steckt, ``None``, wenn es hier niemand weiß."""

    def found(pattern: re.Pattern[str]) -> str | None:
        match = next(filter(None, map(pattern.search, output)), None)
        return None if match is None else match[match.lastindex or 0]

    # Zuerst: Auch darin stehen Pins der Karte, und mit ihr ist alles in Ordnung.
    own = next(filter(None, map(_OWN_LINE.search, output)), None)
    if own is not None:
        return f"Zeile {own[1]} in {CUSTOM_HAL_FILE} stimmt nicht: {own[2].rstrip('.')}."
    if address := found(_NO_ANSWER):
        return (
            f"Unter {address} antwortet keine Karte. Hat sie Strom, steckt das Netzwerkkabel, und "
            "passen die Adressen im Profil und am Netzwerkanschluss dieses Rechners zusammen?"
        )
    if found(_NO_NETWORK):
        return "Dieser Rechner hat keine Verbindung in das Netz der Karte."
    if found(_UNKNOWN_CARD) and (name := found(_DISCOVERED)):
        return f"Es antwortet eine {name}. Das Profil nennt eine andere Karte."
    part = found(_UNKNOWN_PIN)
    if part in _BEHIND_THE_SERIAL_LINE:
        return (
            "Die Karte antwortet, ihre Klemmen aber nicht. Haben sie ihre eigenen 24 V? Wenn ja, "
            "passt vielleicht die Firmware der Karte nicht."
        )
    if part is not None:
        return "Die Firmware der Karte kennt Klemmen nicht, die das Profil braucht."
    return None
