"""Die Z-Sperre des Probelaufs im Echtzeitteil (ADR-0032), derselbe Baustein für jeden Generator.

Im Probelauf steht Z ganz oben und bleibt dort, was auch immer im Programm steht. LinuxCNC merkt
davon nichts: Es rechnet weiter und bekommt zurück, was es verlangt hat.
"""

from __future__ import annotations

from typing import Final

from core.machine.release_chain import AND, NAND, OR

HOLD_Z: Final = "xorian-z-hold"
"""Dieses Signal setzt der Maschinenprozess: Z soll festgehalten werden."""
Z_IS_HELD: Final = "xorian-z-held"
"""Und daran sieht er, ob es so ist."""
WHILE_Z_IS_FREE: Final = "xorian-z-free"
"""Nur dann drehen Spindel und Pumpen."""

# SAFETY: The way the axis may jump when it is let go. Far less than anybody could measure, and more
# than any rounding.
_SAME_PLACE_MM: Final = 0.002

_TO_DRIVE: Final = "xorian-z-to-drive"
_TO_LINUXCNC: Final = "xorian-z-to-linuxcnc"


class ZLock:
    """Hält Z fest und gibt es erst wieder frei, wenn nichts mehr passieren kann.

    SAFETY: What ends it stands here and not in the service: The position LinuxCNC believes in has
    to be the real one again, and its spindle command has to be off. Otherwise the axis would jump
    down to where the program believes it to be, and the spindle would start (B-01, B-22).

    Ist die Maschine aus, sieht LinuxCNC wieder die wirkliche Lage und übernimmt sie. So endet die
    Sperre auch nach einem Not-Aus mitten im Lauf von selbst.

    ``commanded`` ist das Signal hinter ``motor-pos-cmd``, ``measured`` das vom Antrieb, und
    ``axes_enabled`` das hinter ``motion.motion-enabled``.
    """

    def __init__(self, joint: int, commanded: str, measured: str, axes_enabled: str) -> None:
        self.joint: Final = joint
        self._commanded = commanded
        self.measured: Final = measured
        """Hier liest auch der Maschinenprozess, wo Z wirklich steht."""
        self._axes_enabled = axes_enabled

    @property
    def gates(self) -> dict[str, int]:
        """Nenne die logischen Glieder, siehe ``release_chain.gates``."""
        return {
            "xorian-z-busy": NAND | 2,
            "xorian-z-stays": AND | 2,
            "xorian-z-lock": OR | 2,
            "xorian-z-unlocked": NAND | 1,
            "xorian-z-imagined": AND | 2,
        }

    @property
    def parts(self) -> dict[str, list[str]]:
        """Nenne die übrigen Bausteine. LinuxCNC lädt jede Art nur einmal, deshalb lädt sie der
        Generator zusammen mit seinen eigenen."""
        return {
            "mux4": [_TO_DRIVE, _TO_LINUXCNC],
            "sum2": ["xorian-z-way"],
            "wcomp": ["xorian-z-together"],
        }

    @property
    def decides(self) -> list[str]:
        """Rechne das, nachdem LinuxCNC die Achsen geführt hat und ``xorian-not-on`` feststeht."""
        return ["xorian-z-way", "xorian-z-together", *self.gates]

    @property
    def to_drive(self) -> str:
        """Rechne das danach, aber noch vor dem Antrieb."""
        return _TO_DRIVE

    @property
    def to_linuxcnc(self) -> str:
        """Und das, bevor LinuxCNC die Lage der Achse wieder liest."""
        return _TO_LINUXCNC

    def wires(self, drive: str) -> list[str]:
        """Verdrahte die Sperre. ``drive`` ist der Pin, der dem Antrieb den Sollwert gibt."""
        return [
            "# The dry run holds Z. LinuxCNC goes on calculating and gets back what it asked for.",
            f"newsig {HOLD_Z} bit",
            f"net {self._commanded} => {_TO_DRIVE}.in0 {_TO_LINUXCNC}.in1 xorian-z-way.in0",
            f"net xorian-z-place {_TO_DRIVE}.out => {_TO_DRIVE}.in1 xorian-z-way.in1 {drive}",
            f"net {self.measured} => {_TO_LINUXCNC}.in0",
            f"net xorian-z-told {_TO_LINUXCNC}.out => joint.{self.joint}.motor-pos-fb",
            "# It ends only when both places are the same again and the spindle command is off.",
            "setp xorian-z-way.gain1 -1",
            "net xorian-z-way xorian-z-way.out => xorian-z-together.in",
            f"setp xorian-z-together.min {-_SAME_PLACE_MM}",
            f"setp xorian-z-together.max {_SAME_PLACE_MM}",
            "net xorian-z-together xorian-z-together.out => xorian-z-busy.in-00",
            "net xorian-spindle-not-on => xorian-z-busy.in-01",
            "net xorian-z-busy xorian-z-busy.nand => xorian-z-stays.in-00",
            f"net {HOLD_Z} => xorian-z-lock.in-00",
            "net xorian-z-stays xorian-z-stays.and => xorian-z-lock.in-01",
            f"net {Z_IS_HELD} xorian-z-lock.or => xorian-z-stays.in-01 xorian-z-unlocked.in-00 "
            f"xorian-z-imagined.in-00 {_TO_DRIVE}.sel0",
            f"net {WHILE_Z_IS_FREE} xorian-z-unlocked.nand",
            "# Switched off LinuxCNC sees the real place and takes it over.",
            f"net {self._axes_enabled} => xorian-z-imagined.in-01",
            f"net xorian-z-imagined xorian-z-imagined.and => {_TO_LINUXCNC}.sel0",
        ]
