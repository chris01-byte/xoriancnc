"""Der Weg des Tastersignals im Echtzeitteil (ADR-0031), derselbe Baustein für jeden Generator."""

from __future__ import annotations

from typing import Final

from core.machine.release_chain import AND, JOG_STOP_PIN, NAND, OR

# SAFETY: Every contact bounces. By the second one LinuxCNC has ended its search, takes it for a
# crash and aborts. So a contact counts at once, but its end only after so long without another one.
RELEASED_AFTER_SECONDS: Final = 0.05
# LinuxCNC fragt in jedem Takt, ob der Jog enden soll.
_JOG_ENDS_WITHIN_SECONDS: Final = 0.01
# Kürzer als jeder Takt. So ist es genau einer.
_ONE_CYCLE_SECONDS: Final = 0.0005

IS_IN_THE_SPINDLE: Final = "xorian-probe-is-in"
"""Dieses Signal setzt der Maschinenprozess: LinuxCNC rechnet mit dem Taster."""
MAY_BE_IN_THE_SPINDLE: Final = "xorian-probe-may-be-in"
"""Und dieses: Es steht nicht fest, dass etwas anderes steckt."""
SPINDLE_CONDITION: Final = "xorian-probe-is-out"
"""Nur dann darf die Spindel drehen."""


class ProbeSignal:
    """Führt Taster und Messtaster zu LinuxCNC. ``probe`` und ``toolsetter`` sind ihre Signale,
    so wie sie von den Klemmen kommen, und dasselbe, wenn sich beide eine teilen."""

    def __init__(self, probe: str | None, toolsetter: str | None) -> None:
        self._probe, self._toolsetter = probe, toolsetter
        self._is_told_apart = probe is not None and probe != toolsetter

    @property
    def exists(self) -> bool:
        """Melde, ob es überhaupt einen Taster gibt. Sonst sind alle Listen leer."""
        return self._probe is not None or self._toolsetter is not None

    @property
    def jog_stop(self) -> str:
        """Nenne den Pin, an dem die Freigabekette Jogs bremst."""
        return "xorian-jog-stop.in-00" if self.exists else JOG_STOP_PIN

    @property
    def spindle_conditions(self) -> list[str]:
        """Nenne die Signale, ohne die die Spindel nicht dreht.

        SAFETY: She would tear off probe and cable. Checks before the start and in MDI say so in
        time, but they cannot see everything, a subprogram called in MDI for one.
        """
        return [SPINDLE_CONDITION] if self._probe is not None else []

    def gates(self) -> dict[str, int]:
        """Nenne die logischen Glieder, siehe ``release_chain.gates``."""
        if not self.exists:
            return {}
        sources = self._sources()
        both = {"xorian-both": AND | 2, "xorian-contact-again": AND | 2}
        return {
            **({"xorian-probe-out": NAND | 1} if self._probe is not None else {}),
            **({"xorian-probe-counts": AND | 2} if self._is_told_apart else {}),
            "xorian-contact": OR | len(sources),
            **(both if len(sources) > 1 else {}),
            "xorian-jog-stop": OR | 1 + len(sources),
        }

    def loads(self) -> list[str]:
        """Lade, was sonst niemand braucht."""
        names = ",".join(self._touches())
        return [f"loadrt timedelay names={names}"] if names else []

    def pulses(self) -> list[str]:
        """Nenne die Bausteine ``oneshot``. LinuxCNC lädt sie alle auf einmal."""
        names = [f"xorian-touched-{name}" for name in self._sources()]
        return [*names, "xorian-second"] if len(names) > 1 else names

    def functions(self) -> list[str]:
        """Rechne den Weg in jedem Takt, am besten kurz bevor LinuxCNC das Signal liest."""
        touches, sources = self._touches(), self._sources()
        order = (
            "xorian-probe-out",
            "xorian-probe-counts",
            *touches,
            *(f"xorian-touched-{name}" for name in sources),
            "xorian-contact",
            "xorian-both",
            "xorian-second",
            "xorian-contact-again",
            "xorian-jog-stop",
        )
        present = {*self.gates(), *self.pulses(), *touches}
        return [f"addf {name} servo-thread" for name in order if name in present]

    def wires(self) -> list[str]:
        """Verdrahte den Weg."""
        if not self.exists:
            return []
        lines = []
        if self._probe is not None:
            lines += [
                "# With the probe in it the spindle never turns.",
                f"newsig {IS_IN_THE_SPINDLE} bit",
                f"newsig {MAY_BE_IN_THE_SPINDLE} bit",
                f"net {IS_IN_THE_SPINDLE} => xorian-probe-out.in-00",
                f"net {SPINDLE_CONDITION} xorian-probe-out.nand",
            ]
        if self._is_told_apart:
            lines += [
                "# Unplugged in the cupboard a normally closed probe reports a contact all day.",
                f"net {self._probe} => xorian-probe-counts.in-00",
                f"net {MAY_BE_IN_THE_SPINDLE} => xorian-probe-counts.in-01",
                "net xorian-probe-contact xorian-probe-counts.and",
            ]
        sources = self._sources()
        lines += [
            "# A contact counts at once, its end only when it has stopped bouncing.",
            "# LinuxCNC itself would stop a jog without a ramp (NO_PROBE_JOG_ERROR in the INI).",
        ]
        for number, (name, signal) in enumerate(sources.items()):
            touch, touched = f"xorian-touch-{name}", f"xorian-touched-{name}"
            also = f" xorian-both.in-{number:02d}" if len(sources) > 1 else ""
            lines += [
                f"net {signal} => {touch}.in",
                f"setp {touch}.on-delay 0",
                f"setp {touch}.off-delay {RELEASED_AFTER_SECONDS}",
                f"net {touch} {touch}.out => xorian-contact.in-{number:02d} {touched}.in{also}",
                f"setp {touched}.width {_JOG_ENDS_WITHIN_SECONDS}",
                f"net {touched} {touched}.out => xorian-jog-stop.in-{number + 1:02d}",
            ]
        lines.append(f"net xorian-jog-stop xorian-jog-stop.or => {JOG_STOP_PIN}")
        if len(sources) == 1:
            return [*lines, "net xorian-contact xorian-contact.or => motion.probe-input"]
        return [
            *lines,
            # SAFETY: LinuxCNC aborts a move only where a contact begins. With the tool setter
            # tripped all day, for one by a broken wire, the probe went 36 mm into the part.
            "# While one of them is tripped, a contact of the other one has to begin anew.",
            "net xorian-both xorian-both.and => xorian-second.in",
            f"setp xorian-second.width {_ONE_CYCLE_SECONDS}",
            "net xorian-contact xorian-contact.or => xorian-contact-again.in-00",
            "net xorian-not-second xorian-second.out-not => xorian-contact-again.in-01",
            "net xorian-contact-again xorian-contact-again.and => motion.probe-input",
        ]

    def _touches(self) -> list[str]:
        return [f"xorian-touch-{name}" for name in self._sources()]

    def _sources(self) -> dict[str, str]:
        """Nenne, wer auslösen kann, und sein Signal. Teilen sie sich eines, ist es einer."""
        probe = "xorian-probe-contact" if self._is_told_apart else self._probe
        sources = {} if probe is None else {"probe": probe}
        if self._toolsetter is not None and self._toolsetter != self._probe:
            sources["toolsetter"] = self._toolsetter
        return sources
