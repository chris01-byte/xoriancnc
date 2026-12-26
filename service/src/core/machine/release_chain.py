"""Freigabekette im Echtzeitteil (ADR-0024), derselbe Baustein für jeden Generator."""

from __future__ import annotations

from collections.abc import Mapping

# SAFETY: Zuerst geregelt bremsen, dann abschalten. Beide Zeiten sind mit P02 am echten
# LinuxCNC erprobt. Zwischen zwei Lebenszeichen lagen unter Volllast höchstens 87 ms.
BRAKE_AFTER_SECONDS = 0.15
RELEASE_ENDS_AFTER_SECONDS = 0.3

# Diese HAL-Pins prüft der Selbsttest bei jedem Start auf ihre wirkliche Wirkung.
# ``feed-inhibit`` hält nur Programme an, Jogs hält ``jog-stop`` an. Die Referenzfahrt kennt keine
# Vorstufe, sie endet ohne Rampe.
BRAKE_PINS = ("motion.feed-inhibit", "motion.jog-stop")
RELEASE_PIN = "motion.enable"

# Und-Glieder mit zwei, drei und einem Eingang, siehe ``man logic``. LinuxCNC lädt ``logic`` nur
# einmal, deshalb lädt sie der Generator zusammen mit seinen eigenen.
GATES: Mapping[str, int] = {"xorian-gate": 0x102, "xorian-spindle": 0x103, "xorian-echo": 0x101}


def load_lines() -> list[str]:
    """Lade die Bausteine der Kette, außer ihren logischen Gliedern."""
    return [
        "# Release chain (ADR-0024): without the heartbeat brake first, then switch off.",
        "loadrt oneshot names=xorian-pulse",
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


def wiring_lines(axes_enabled: str) -> list[str]:
    """Verdrahte die Kette. ``axes_enabled`` ist das Signal hinter ``motion.motion-enabled``.

    Der Maschinenprozess verbindet seine Pins später mit ``xorian-heartbeat``,
    ``xorian-arm``, ``xorian-heartbeat-ok`` und ``xorian-heartbeat-echo``.
    """
    return [
        f"setp xorian-pulse.width {BRAKE_AFTER_SECONDS}",
        "setp xorian-pulse.falling true",
        f"setp watchdog.timeout-0 {RELEASE_ENDS_AFTER_SECONDS}",
        "newsig xorian-heartbeat bit",
        "newsig xorian-arm bit",
        "net xorian-heartbeat => watchdog.input-0 xorian-pulse.in xorian-echo.in-00",
        "# The echo proves that the servo thread is running at all.",
        "net xorian-heartbeat-echo xorian-echo.and",
        "# While disarmed the watchdog keeps its output and watches nothing, hence the gate.",
        "net xorian-arm => watchdog.enable-in xorian-gate.in-00",
        "net xorian-watchdog-ok watchdog.ok-out => xorian-gate.in-01",
        "net xorian-heartbeat-ok xorian-pulse.out",
        f"net xorian-brake xorian-pulse.out-not => {' '.join(BRAKE_PINS)}",
        f"net xorian-release xorian-gate.and => {RELEASE_PIN} xorian-spindle.in-00",
        "# A dead milltask leaves the spindle command set, so the output needs the chain, too.",
        f"net {axes_enabled} => xorian-spindle.in-01",
        "net xorian-spindle-command spindle.0.on => xorian-spindle.in-02",
        "net xorian-spindle-enable xorian-spindle.and",
    ]
