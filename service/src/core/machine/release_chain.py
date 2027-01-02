"""Freigabekette im Echtzeitteil (ADR-0024), derselbe Baustein für jeden Generator."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

# SAFETY: Zuerst geregelt bremsen, dann abschalten. Zwischen zwei Lebenszeichen lagen unter Volllast
# höchstens 87 ms.
BRAKE_AFTER_SECONDS: Final = 0.15
_SHORTEST_BRAKING_SECONDS: Final = 0.15

CARD_SILENT: Final = (
    "Die Mesa-Karte antwortet nicht mehr. Das Netzwerkkabel und ihren Strom prüfen."
)
"""Damit endet die Steuerung, sobald keine Antwort mehr kommt. Die Inbetriebnahme erkennt daran,
dass jemand das Kabel abgezogen hat."""
CARD_FAILED: Final = (
    "Die Mesa-Karte hat sich abgeschaltet, oder ihren Klemmen fehlt der Strom. Bei der 7i76E die "
    "24 V an den Klemmen prüfen. Haben sie Strom, kam der Rechner mit dem Takt nicht nach."
)
"""Und damit, solange sie noch antwortet."""

# Diese HAL-Pins prüft der Selbsttest bei jedem Start auf ihre wirkliche Wirkung.
# ``feed-inhibit`` und ``feed-hold`` halten nur Programme an, Jogs hält ``jog-stop`` an. Die
# Referenzfahrt kennt keine Vorstufe, sie endet ohne Rampe.
# SAFETY: Two pins for programs. LinuxCNC heeds the first one and ``jog-stop`` only while the
# override of the spindle is enabled, so M49 or „M51 P0“ switches them off (B-198). The second one
# depends on M53 instead, and „M53 P0“ is locked. For the jog see ``Driver.jog``.
JOG_STOP_PIN: Final = "motion.jog-stop"
BRAKE_PINS = ("motion.feed-inhibit", "motion.feed-hold", JOG_STOP_PIN)
RELEASE_PIN = "motion.enable"

# Siehe ``man logic``: die Art der Verknüpfung, dazu zählt die Zahl der Eingänge.
AND, OR, NAND, NOR = 0x100, 0x200, 0x800, 0x1000


@dataclass(frozen=True)
class Timing:
    """Wann die Kette ohne Lebenszeichen was tut, in Sekunden."""

    release_ends_after: float
    """Dann verlieren Achsen und Spindel ihre Freigabe. Bis dahin bremsen sie geregelt."""

    @classmethod
    def for_braking(cls, stopping_seconds: Iterable[float], longest: float) -> Timing:
        """Lass jeder Achse Zeit, bis sie steht, aber nicht länger als ``longest``.

        SAFETY: Without this time a heavy axis loses her release in full motion and with it her
        steps (B-94). With more of it she would travel further without anybody watching.
        """
        braking = min(max(_SHORTEST_BRAKING_SECONDS, *stopping_seconds), longest)
        return cls(BRAKE_AFTER_SECONDS + braking)

    @classmethod
    def from_ini(cls, value: Callable[[str], float]) -> Timing:
        """Lies es aus dem Abschnitt ``XORIAN`` der INI."""
        return cls(value("RELEASE_ENDS_AFTER"))

    def ini_lines(self) -> list[str]:
        """Schreibe es dorthin."""
        return [f"RELEASE_ENDS_AFTER = {self.release_ends_after:.3f}"]

    @property
    def silent_after(self) -> float:
        """Schweigt der Maschinenprozess so lange, ist er ausgefallen.

        SAFETY: Not before the chain has switched off. Ending LinuxCNC earlier would take the
        realtime part away from axes that are still braking.
        """
        return self.release_ends_after + 0.2


def gates(conditions: Sequence[str] = (), spindle_conditions: Sequence[str] = ()) -> dict[str, int]:
    """Nenne die logischen Glieder der Kette. LinuxCNC lädt ``logic`` nur einmal, deshalb lädt sie
    der Generator zusammen mit seinen eigenen."""
    return {
        "xorian-gate": AND | (2 + len(conditions)),
        "xorian-spindle": AND | (3 + len(spindle_conditions)),
        "xorian-echo": AND | 1,
    }


def logic_line(names: Mapping[str, int]) -> str:
    """Lade alle logischen Glieder auf einmal."""
    kinds = ",".join(f"{personality:#x}" for personality in names.values())
    return f"loadrt logic names={','.join(names)} personality={kinds}"


def part_lines(*parts: Mapping[str, Sequence[str]]) -> list[str]:
    """Lade Bausteine, nach ihrer Art zusammengefasst: Ein zweites Mal lädt LinuxCNC keine."""
    names = defaultdict[str, list[str]](list)
    for one in parts:
        for kind, some in one.items():
            names[kind] += some
    return [f"loadrt {kind} names={','.join(some)}" for kind, some in names.items()]


def load_lines(pulses: Sequence[str] = ()) -> list[str]:
    """Lade die Bausteine der Kette, außer ihren logischen Gliedern. ``oneshot`` gibt es nur einmal,
    deshalb auch gleich ``pulses``, die der Generator für etwas anderes braucht."""
    return [
        "# Release chain (ADR-0024): without the heartbeat brake first, then switch off.",
        f"loadrt oneshot names={','.join(['xorian-pulse', *pulses])}",
        "loadrt watchdog num_inputs=1",
    ]


def function_lines() -> list[str]:
    """Rechne die Kette in jedem Takt der Achsregelung, die Spindel zuletzt."""
    return [
        "addf xorian-pulse servo-thread",
        "addf watchdog.set-timeouts servo-thread",
        "addf watchdog.process servo-thread",
        "addf xorian-gate servo-thread",
        "addf xorian-spindle servo-thread",
        "addf xorian-echo servo-thread",
    ]


def wiring_lines(
    axes_enabled: str,
    timing: Timing,
    *,
    conditions: Sequence[str] = (),
    spindle_conditions: Sequence[str] = (),
    jog_stop: str = JOG_STOP_PIN,
) -> list[str]:
    """Verdrahte die Kette. ``axes_enabled`` ist das Signal hinter ``motion.motion-enabled``.

    ``conditions`` sind Signale, die für die Freigabe wahr sein müssen, etwa die der Karte.
    ``spindle_conditions`` müssen es nur für die der Spindel sein. ``jog_stop`` ist der Pin, der
    einen Jog bremst, falls noch etwas davor liegt. Der Maschinenprozess verbindet
    seine Pins später mit ``xorian-heartbeat``, ``xorian-arm``, ``xorian-heartbeat-ok`` und
    ``xorian-heartbeat-echo``.
    """
    return [
        f"setp xorian-pulse.width {BRAKE_AFTER_SECONDS}",
        "setp xorian-pulse.falling true",
        f"setp watchdog.timeout-0 {timing.release_ends_after:.3f}",
        "newsig xorian-heartbeat bit",
        "newsig xorian-arm bit",
        "net xorian-heartbeat => watchdog.input-0 xorian-pulse.in xorian-echo.in-00",
        "# The echo proves that the servo thread is running at all.",
        "net xorian-heartbeat-echo xorian-echo.and",
        "# While disarmed the watchdog keeps its output and watches nothing, hence the gate.",
        "net xorian-arm => watchdog.enable-in xorian-gate.in-00",
        "net xorian-watchdog-ok watchdog.ok-out => xorian-gate.in-01",
        *(
            f"net {signal} => xorian-gate.in-{number:02d}"
            for number, signal in enumerate(conditions, start=2)
        ),
        "net xorian-heartbeat-ok xorian-pulse.out",
        f"net xorian-brake xorian-pulse.out-not => {' '.join([*BRAKE_PINS[:-1], jog_stop])}",
        f"net xorian-release xorian-gate.and => {RELEASE_PIN} xorian-spindle.in-00",
        "# A dead milltask leaves the spindle command set, so the output needs the chain, too.",
        f"net {axes_enabled} => xorian-spindle.in-01",
        "net xorian-spindle-on spindle.0.on => xorian-spindle.in-02",
        *(
            f"net {signal} => xorian-spindle.in-{number:02d}"
            for number, signal in enumerate(spindle_conditions, start=3)
        ),
        "net xorian-spindle-enable xorian-spindle.and",
    ]
