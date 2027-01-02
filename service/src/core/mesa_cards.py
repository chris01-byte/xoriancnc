"""Wie LinuxCNC die Klemmen der Mesa-Karten nennt (ADR-0029).

Quellen: sserial(9), hostmot2(9), hm2_eth(9) und die Tabelle in pncconf, alles LinuxCNC 2.9.4. Eine
weitere Karte ist eine weitere Zeile hier und in ``config.cards``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from config.profile import InputSignal, Terminal


@dataclass(frozen=True)
class AnalogOutput:
    """Womit eine Karte die Spannung für die Drehzahl ausgibt."""

    settings: Mapping[str, float]
    """Pins und Parameter, die einmal gesetzt werden. ``nan`` steht für die größte Drehzahl."""
    speed: str
    """Hier kommt die Drehzahl in U/min hinein."""
    enable: str
    """Ohne diesen Pin gibt die Karte nichts aus."""


@dataclass(frozen=True)
class CardPins:
    """Namen einer Karte in HAL, alle ohne den Anfang ``hm2_….0.``."""

    prefix: str
    driver_options: str
    """Was der Treiber außer der Zahl der Schrittkanäle wissen muss."""
    input_name: Callable[[int], str]
    output_name: Callable[[int], str]
    invert_name: Callable[[int], str]
    named_outputs: Mapping[str, str]
    analog: AnalogOutput | None = None
    link_state: str | None = None
    """Zustand der seriellen Leitung zu den Klemmen, falls die Karte eine hat (sserial.c).

    SAFETY: Its other end needs the 24 V of the terminals. Without them the driver gives up after
    some 25 ms, and every input stays as it was: The E-stop closed, the limit switches free. The
    card itself goes on as if nothing had happened.
    """

    def input(self, signal: InputSignal, *, when_active: bool = True) -> str:
        """Nenne den Pin, der wahr ist, wenn der Kontakt betätigt ist, oder solange er es nicht ist.

        SAFETY: A normally closed contact is actuated when no current flows. So a torn wire counts
        as actuated, too.
        """
        needs_current = when_active != signal.is_normally_closed
        name = f"{self.prefix}.{self.input_name(signal.input)}"
        return name if needs_current else f"{name}-not"

    def output(self, terminal: Terminal) -> str:
        """Nenne den Pin, der diese Ausgangsklemme einschaltet."""
        name = (
            self.named_outputs[terminal]
            if isinstance(terminal, str)
            else self.output_name(terminal)
        )
        return f"{self.prefix}.{name}"

    def inverts(self, terminal: Terminal) -> str:
        """Nenne die Einstellung, mit der die Klemme umgekehrt arbeitet."""
        if isinstance(terminal, str):
            return f"{self.prefix}.{self.named_outputs[terminal]}-invert"
        return f"{self.prefix}.{self.invert_name(terminal)}"


_HIGHEST_SPEED: Final = float("nan")


def _of_the_7i96s(kind: str) -> Callable[[int], str]:
    """Die ersten vier Ausgänge sind Halbleiterrelais, die letzten beiden schnelle Ausgänge."""
    return lambda number: f"{'ssr' if number < 4 else 'outm'}.00.{kind}-{number:02d}"


CARD_PINS: Final[Mapping[str, CardPins]] = {
    "7i76e": CardPins(
        prefix="hm2_7i76e.0",
        # Nur der erste serielle Anschluss, dort sitzen die Klemmen. Ohne Analogeingänge.
        driver_options="num_encoders=0 num_pwmgens=0 sserial_port_0=00xxxx",
        input_name=lambda number: f"7i76.0.0.input-{number:02d}",
        output_name=lambda number: f"7i76.0.0.output-{number:02d}",
        invert_name=lambda number: f"7i76.0.0.output-{number:02d}-invert",
        named_outputs={"spinena": "7i76.0.0.spinena", "spindir": "7i76.0.0.spindir"},
        analog=AnalogOutput(
            settings={
                "7i76.0.0.spinout-scalemax": _HIGHEST_SPEED,
                "7i76.0.0.spinout-maxlim": _HIGHEST_SPEED,
                "7i76.0.0.spinout-minlim": 0.0,
            },
            speed="7i76.0.0.spinout",
            # Ohne sie bleibt die Spannung 0 (forum.linuxcnc.org, Thema 50856).
            enable="7i76.0.0.spinena",
        ),
        link_state="sserial.port-0.port_state",
    ),
    "7i95": CardPins(
        prefix="hm2_7i95.0",
        driver_options="num_encoders=0 num_pwmgens=0",
        input_name=lambda number: f"inmux.00.input-{number:02d}",
        output_name=lambda number: f"ssr.00.out-{number:02d}",
        invert_name=lambda number: f"ssr.00.invert-{number:02d}",
        named_outputs={},
    ),
    "7i96s": CardPins(
        prefix="hm2_7i96s.0",
        driver_options="num_encoders=0 num_pwmgens=1",
        input_name=lambda number: f"inm.00.input-{number:02d}",
        output_name=_of_the_7i96s("out"),
        invert_name=_of_the_7i96s("invert"),
        named_outputs={},
        analog=AnalogOutput(
            settings={
                "pwmgen.00.output-type": 1.0,
                "pwmgen.00.offset-mode": 0.0,
                "pwmgen.00.scale": _HIGHEST_SPEED,
            },
            speed="pwmgen.00.value",
            enable="pwmgen.00.enable",
        ),
    ),
}
