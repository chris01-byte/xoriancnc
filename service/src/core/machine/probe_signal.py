"""Der Weg des Tastersignals im Echtzeitteil (ADR-0031), derselbe Baustein für jeden Generator."""

from __future__ import annotations

from typing import Final

from core.machine.release_chain import AND, JOG_STOP_PIN, NAND, OR

# SAFETY: Every contact bounces. By the second one LinuxCNC has ended its search, takes it for a
# crash and aborts. So a contact counts at once, but its end only after so long without another one.
RELEASED_AFTER_SECONDS: Final = 0.05
# LinuxCNC fragt in jedem Takt, ob der Jog enden soll.
_JOG_ENDS_WITHIN_SECONDS: Final = 0.01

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
        return {
            **({"xorian-probe-out": NAND | 1} if self._probe is not None else {}),
            **({"xorian-probe-counts": AND | 2} if self._is_told_apart else {}),
            "xorian-contact": OR | len(sources),
            "xorian-jog-stop": OR | 2,
        }

    def loads(self) -> list[str]:
        """Lade, was sonst niemand braucht."""
        return ["loadrt timedelay names=xorian-touch"] if self.exists else []

    def pulses(self) -> list[str]:
        """Nenne die Bausteine ``oneshot``. LinuxCNC lädt sie alle auf einmal."""
        return ["xorian-touched"] if self.exists else []

    def functions(self) -> list[str]:
        """Rechne den Weg in jedem Takt, am besten kurz bevor LinuxCNC das Signal liest."""
        *before, last = self.gates() or [""]
        names = [*before, "xorian-touch", "xorian-touched", last] if last else []
        return [f"addf {name} servo-thread" for name in names]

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
        return [
            *lines,
            *(
                f"net {signal} => xorian-contact.in-{number:02d}"
                for number, signal in enumerate(self._sources())
            ),
            "# A contact counts at once, its end only when it has stopped bouncing.",
            "net xorian-any-contact xorian-contact.or => xorian-touch.in",
            "setp xorian-touch.on-delay 0",
            f"setp xorian-touch.off-delay {RELEASED_AFTER_SECONDS}",
            "net xorian-touch xorian-touch.out => motion.probe-input xorian-touched.in",
            "# LinuxCNC itself would stop a jog without a ramp (NO_PROBE_JOG_ERROR in the INI).",
            f"setp xorian-touched.width {_JOG_ENDS_WITHIN_SECONDS}",
            "net xorian-touched xorian-touched.out => xorian-jog-stop.in-01",
            f"net xorian-jog-stop xorian-jog-stop.or => {JOG_STOP_PIN}",
        ]

    def _sources(self) -> list[str]:
        probe = "xorian-probe-contact" if self._is_told_apart else self._probe
        return [*dict.fromkeys(name for name in (probe, self._toolsetter) if name is not None)]
