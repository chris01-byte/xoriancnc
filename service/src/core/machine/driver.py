"""Liest und bedient LinuxCNC im Takt des Maschinenprozesses (ADR-0023, ADR-0025).

Hier und nirgends sonst gehen Kommandos an LinuxCNC. ``wait_complete()`` ist verboten, ebenso
jedes andere Warten außer ``yield``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Generator, Sequence
from types import ModuleType
from typing import Any

from core.linuxcnc_messages import with_original
from core.machine import readings
from core.machine.activity import QUIET_TICKS, Observation
from core.state_machine import RejectionReason

# Ein Programm kann Hunderte Meldungen auf einmal ausgeben.
_MESSAGES_UNTIL_SECONDS = 0.01

# SAFETY: LinuxCNC seldom brakes with all of the acceleration. For a move that is to be blended with
# the next one it takes half, on an arc half of that again, in the worst case 0.225. Whatever does
# not reach half of this does not brake.
_WEAKEST_BRAKING = 0.1

_FALSE_ALARMS = (
    # Bei jedem Einschalten mit einer Achse am Ende ihres Verfahrwegs. Externe Versätze benutzt
    # XorianCNC nicht.
    "Note: Motion enabled after reaching a coordinate soft limit",
    # Bei der ersten Fahrt nach einem Ausschalten, während eine auf die Spindel gewartet hat. Die
    # gibt es nicht mehr, und ob die neue warten muss, sieht LinuxCNC danach wie immer nach.
    "Was waiting for atspeed on motion id",
    "Was waiting for index on motion id",
)
"""Damit meldet LinuxCNC nichts, was jemanden angeht."""

Steps = Generator[None, None, None]
"""Die Schritte eines Vorgangs, je Takt einer."""


class ControlFailedError(Exception):
    """Die Steuerung ist ausgefallen oder gar nicht erst bereit. Der Text nennt die Ursache."""


class OperationError(Exception):
    """Ein Vorgang ist gescheitert. Der Text geht an den Bediener.

    ``original`` ist der Wortlaut von LinuxCNC, falls es den Grund genannt hat.
    """

    def __init__(
        self,
        message: str,
        reason: RejectionReason = "not_executed",
        *,
        original: str | None = None,
    ) -> None:
        super().__init__(message)
        self.reason: RejectionReason = reason
        self.original = original


class UnsafeStateError(OperationError):
    """Ein Vorgang ist gescheitert, und die Maschine darf danach nicht eingeschaltet bleiben."""


def seconds_text(seconds: float, digits: int = 2) -> str:
    """Schreibe eine Dauer mit Dezimalkomma."""
    return f"{seconds:.{digits}f} s".replace(".", ",")


class Driver:
    """Der Stand dieses Taktes und die Handgriffe, aus denen Vorgänge bestehen."""

    def __init__(
        self,
        linuxcnc: ModuleType,
        stat: Any,
        command: Any,
        accelerations: Sequence[float],
        clock: Callable[[], float],
    ) -> None:
        self.linuxcnc = linuxcnc
        self.stat = stat
        self.clock = clock
        self._command = command
        self._error_channel = linuxcnc.error_channel()
        self._accelerations = tuple(accelerations)
        self._now: Observation | None = None
        self._speeds: tuple[float, ...] = ()
        self.path_speed = 0.0
        """Geschwindigkeit auf der Bahn in diesem Takt, in mm/s."""
        self.weakest_braking = _WEAKEST_BRAKING * min(self._accelerations)
        """Was schwächer verzögert, bremst nicht, in mm/s²."""
        self._step_from: tuple[int, int] | None = None
        self._messages: list[tuple[bool, str]] = []
        self.ticks_without_message = 0
        """So viele Takte hat LinuxCNC schon nichts mehr gemeldet."""
        self.waited_seconds = 0.0
        """So lange haben Kommandos seit dem letzten Lebenszeichen auf LinuxCNC gewartet."""
        self.quiet_ticks = 0
        """So viele Takte ist seit dem letzten Kommando schon alles ruhig."""
        self.held_ticks = 0
        """So viele Takte wartet das Programm seit dem letzten Kommando schon auf „Weiter“."""
        self.errors: list[str] = []
        """Fehlermeldungen von LinuxCNC, die noch niemand ausgewertet hat."""

    @property
    def now(self) -> Observation:
        """Was LinuxCNC in diesem Takt über sich sagt."""
        if self._now is None:
            raise ControlFailedError("LinuxCNC wurde noch nicht gelesen.")
        return self._now

    @property
    def powered(self) -> bool:
        """Melde, ob die Maschine eingeschaltet ist."""
        return self.now.power == "on"

    @property
    def settled(self) -> bool:
        """Melde, ob lange genug alles ruhig ist, um als fertig zu gelten."""
        return self.quiet_ticks >= QUIET_TICKS

    def observe(self, *, tool_change: bool) -> list[str]:
        """Nimm den frisch gelesenen Status auf. Zurück kommen Hinweistexte von LinuxCNC."""
        self._now = readings.observe(
            self.linuxcnc, self.stat, tool_change=tool_change, step_from=self._step_from
        )
        self._speeds = readings.speeds(self.stat)
        self.path_speed = readings.path_speed(self.stat)
        self.quiet_ticks = self.quiet_ticks + 1 if self._now.quiet else 0
        self.held_ticks = self.held_ticks + 1 if self._now.held else 0
        messages, self._messages = self._messages, []
        self.errors.extend(text for is_error, text in messages if is_error)
        return [text for is_error, text in messages if not is_error]

    def collect_messages(self) -> None:
        """Hole ab, was LinuxCNC meldet. Kommt in jedem Takt vor jedem Kommando.

        SAFETY: Once the buffer is full milltask stops until somebody reads. A command sent
        meanwhile would wait for milltask, and nobody would read any more. The buffer holds
        thousands of messages for that reason (``core.configuration``).
        """
        linuxcnc, until = self.linuxcnc, self.clock() + _MESSAGES_UNTIL_SECONDS
        self.ticks_without_message += 1
        while self.clock() < until and (message := self._next_message()) is not None:
            self.ticks_without_message = 0
            kind, text = message[0], message[1].strip()
            is_error = kind in (linuxcnc.NML_ERROR, linuxcnc.OPERATOR_ERROR)
            if is_error and not text:
                # Ein Programm kann sich ohne ein Wort selbst abbrechen: „(ABORT,)“.
                text = "Abbruch ohne Angabe eines Grundes."
            if text and not text.startswith(_FALSE_ALARMS):
                self._messages.append((is_error, text))

    def _next_message(self) -> tuple[int, str] | None:
        """Hole die nächste Meldung ab.

        SAFETY: LinuxCNC cuts messages after 254 bytes, also in the middle of an umlaut. Its Python
        module then returns a broken tuple, and touching it kills this process. Called through
        ``iter``, Python checks the result first and raises an error instead (B-84).
        """
        try:
            message = next(iter(self._error_channel.poll, None), None)
        except SystemError as error:
            cause = error.__cause__
            if not isinstance(cause, UnicodeDecodeError):
                raise
            # Welche Art es war, ist verloren. Ein Lauf darf dann nicht als gelungen gelten.
            return self.linuxcnc.OPERATOR_ERROR, cause.object.decode("utf-8", errors="ignore")
        return None if message is None else (message[0], str(message[1]))

    def stands(self, joint: int) -> bool:
        """Melde, ob dieses Gelenk steht."""
        return self._speeds[joint] <= readings.STANDSTILL_MM_PER_SECOND

    def braking_seconds(self, joint: int) -> float:
        """Sage, wie lange ein Gelenk aus seiner jetzigen Geschwindigkeit bremst, wenn es joggt."""
        return self._speeds[joint] / self._accelerations[joint]

    # ---- Kommandos ---------------------------------------------------------------------------

    def send(self, name: str, *arguments: object) -> None:
        """Gib LinuxCNC ein Kommando.

        Das dauert 20 bis 50 ms, in einem Vorgang folgt deshalb auf jedes ein ``yield``. Was
        vorher ruhig war, sagt danach nichts mehr aus.
        """
        self.quiet_ticks = self.held_ticks = 0
        self.adjust(name, *arguments)

    def adjust(self, name: str, *arguments: object) -> None:
        """Verstelle etwas, das selbst nichts bewegt, etwa einen Override."""
        began_at = self.clock()
        try:
            getattr(self._command, name)(*arguments)
        except (TypeError, ValueError, OverflowError) as error:
            # Das Python-Modul konnte die Werte nicht umwandeln und hat nichts abgeschickt.
            raise OperationError(f"LinuxCNC versteht das Kommando nicht: {error}") from error
        finally:
            self.waited_seconds += self.clock() - began_at

    def jog(self, kind: int, *arguments: object) -> None:
        """Beginne einen Jog.

        SAFETY: LinuxCNC heeds ``jog-stop``, the first stage of the release chain, only while the
        override of the spindle is enabled. After „M51 P0“ in MDI it is not. Without a heartbeat the
        axis would then lose her release at full speed (B-198).
        """
        if not self.stat.spindle[0]["override_enabled"]:
            self.adjust("set_spindle_override", 1, 0)
        self.send("jog", kind, *arguments)

    def run_program(self, how: int, *arguments: int) -> None:
        """Lass das Programm laufen, anhalten oder einen einzelnen Satz fahren."""
        stepping = how == self.linuxcnc.AUTO_STEP
        self._step_from = readings.place(self.stat) if stepping else None
        self.send("auto", how, *arguments)

    @property
    def spindle_or_coolant_on(self) -> bool:
        """Melde, ob Spindel oder Kühlmittel eingeschaltet sind."""
        return readings.spindle_or_coolant_on(self.stat)

    # ---- Schritte, aus denen Vorgänge bestehen --------------------------------------------------

    def switch_mode(self, mode: str) -> Steps:
        """Wechsle die Betriebsart, falls sie eine andere ist."""
        if self.now.mode == mode:
            return
        self.send("mode", getattr(self.linuxcnc, f"MODE_{mode.upper()}"))
        yield from self.wait_for(
            lambda: self.now.mode == mode, 1.0, "LinuxCNC wechselt die Betriebsart nicht."
        )

    def wait_for(
        self,
        condition: Callable[[], bool],
        seconds: float,
        fault: str,
        reason: RejectionReason = "not_executed",
    ) -> Steps:
        """Warte über Takte hinweg auf ``condition`` oder scheitere mit ``fault``."""
        yield from self.wait_at_most(condition, seconds)
        if not condition():
            self.raise_on_error()
            raise OperationError(fault, reason)

    def wait_at_most(self, condition: Callable[[], bool], seconds: float) -> Steps:
        """Warte mindestens einen Takt und höchstens ``seconds`` auf ``condition``."""
        deadline = self.clock() + seconds
        yield
        while not condition() and self.clock() < deadline:
            yield

    def wait_while_braking(self, condition: Callable[[], bool], margin: float) -> Steps:
        """Warte auf ``condition``. Wird die Maschine ``margin`` lang nicht langsamer, gib auf."""
        braking = Braking(self)
        yield
        while not condition() and braking.seconds_since_slower() < margin:
            yield

    def until_settled(self, *, tolerant: bool = False) -> Steps:
        """Warte ohne Frist, bis alles steht. Eine lange Fahrt ist kein Fehler, Stopp geht immer.

        Meldet LinuxCNC dabei einen Fehler, scheitert der Vorgang, außer mit ``tolerant``.
        """
        while not self.settled:
            if not tolerant:
                self.raise_on_error()
            yield
        if not tolerant:
            self.raise_on_error()

    def raise_on_error(self) -> None:
        """Scheitere mit dem ersten Fehler, den LinuxCNC gemeldet hat. Er nennt die Ursache."""
        if self.errors:
            errors, self.errors = self.errors, []
            print("LinuxCNC meldet:", *errors, sep="\n  ", file=sys.stderr, flush=True)
            raise OperationError(with_original(errors[0]), original=errors[0])


class Braking:
    """Achtet darauf, ob die Maschine noch bremst.

    SAFETY: How long braking takes cannot be told beforehand, because how hard LinuxCNC brakes
    depends on the move. But it does so steadily. What does not become slower does not brake, and
    nobody waits for it any longer.
    """

    def __init__(self, driver: Driver) -> None:
        self._driver = driver
        # SAFETY: Not the speed of now. Until the command arrives LinuxCNC goes on accelerating, and
        # when it then brakes weakly on an arc, it takes too long to get below the old speed again.
        self._speed, self._since = float("inf"), driver.clock()

    def seconds_since_slower(self) -> float:
        """Sage, wie lange die Maschine schon nicht mehr langsamer geworden ist."""
        driver, now = self._driver, self._driver.clock()
        if driver.path_speed <= self._speed - driver.weakest_braking * (now - self._since):
            self._speed, self._since = driver.path_speed, now
        return now - self._since
