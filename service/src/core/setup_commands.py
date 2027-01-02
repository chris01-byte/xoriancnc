"""Kommandos zum Einrichten einer Maschine: Einrichtbetrieb, Parken, Spindelprobe, Inbetriebnahme.

An einer Karte hängt an den Nachweisen, was überhaupt geht (ADR-0041 bis ADR-0043).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict
from typing import Any, Final, Protocol, cast

from config.profile import MachineProfile
from core.commissioning.record import BEFORE_POWER, BEFORE_SETUP, Commissioning
from core.commissioning.watch import View
from core.errors import CommandRejectedError
from core.machine.control import ControlFailure
from core.machine.release_chain import CARD_SILENT
from core.machine_notes import MachineNotes
from core.program_runner import MachineBasis
from core.state_machine import AxisName, ControlState, MachineState, RejectionReason, check_control
from core.texts import decimal_text

ACTIONS: Final = frozenset(
    {
        "machine.enable",
        "machine.park_and_disable",
        "axis.leave_limit",
        "setup.enter",
        "setup.step",
        "spindle.try",
    }
)
"""Diese Kommandos führt dieses Modul aus, dazu alle unter ``commissioning.``."""
# SAFETY: There may be a support under the spindle.
_PARKS_WITH_MM_MIN: Final = 600.0
_TRIES_THE_SPINDLE_FOR_SECONDS: Final = 5.0
"""So lange läuft sie zur Probe, nachdem sie ihre Drehzahl haben kann."""


class Machine(Protocol):
    """Die Steuerung, so wie dieses Modul sie braucht."""

    @property
    def control_state(self) -> ControlState: ...

    @property
    def control_failure(self) -> ControlFailure | None: ...

    @property
    def notes(self) -> MachineNotes: ...

    def read_state(self) -> MachineState: ...

    def basis(self) -> MachineBasis: ...

    def snapshot(self) -> dict[str, object]: ...


Send = Callable[[str, Mapping[str, object], float | None], Awaitable[object]]
LimitReason = Callable[[AxisName, str, float, float], RejectionReason | None]


class SetupCommands:
    """Führt sie aus und hält die Inbetriebnahme dieser Maschine auf dem Laufenden."""

    def __init__(
        self, control: Machine, profile: MachineProfile, send: Send, limit_reason: LimitReason
    ) -> None:
        """``limit_reason`` prüft einen Weg gegen den Verfahrweg des Profils."""
        self._control = control
        self._profile = profile
        self._send = send
        self._limit_reason = limit_reason
        self._in_setup: set[str] = set()
        """Wer den Einrichtbetrieb eingeschaltet hat oder gerade einschaltet."""
        self._switching_on = 0
        """So viele Kommandos zum Einschalten sind gerade unterwegs."""
        self.proofs = Commissioning(profile, lambda: control.notes.now, control.notes.change)

    async def execute(
        self, action: str, params: Mapping[str, object], client_id: str, sent_at: float | None
    ) -> None:
        """Führe eines der ``ACTIONS`` aus."""
        order: Mapping[str, object] = params
        match action:
            case "machine.enable":
                await self._switch_on(action, params, sent_at, "Einschalten")
                return
            case "axis.leave_limit":
                self.proofs.require_a_way_off(cast(AxisName, params["axis"]))
                # SAFETY: Nobody knows yet which way she really goes, or at which end the switch is.
                # Then it is 1 mm at a time.
                is_proven = params["axis"] not in self.proofs.unproven_axes
                order = {**params, "is_proven": is_proven}
                await self._switch_on(action, order, sent_at, "Vom Endschalter wegfahren")
                return
            case "setup.enter":
                self.proofs.require(BEFORE_SETUP, "Der Einrichtbetrieb")
                order = {"owner": client_id}
                self._in_setup.add(client_id)
            case "setup.step":
                self._stay_within_the_travel(params)
                order = {**params, "owner": client_id}
            case "machine.park_and_disable":
                order = self._way_to_the_parking_place()
            case _:
                order = self._run_of_the_spindle(params)
        await self._send(action, order, sent_at)

    async def _switch_on(
        self, action: str, order: Mapping[str, object], sent_at: float | None, what: str
    ) -> None:
        """Schalte ein, wenn die Schalter nachgewiesen sind und niemand in der Maschine steht."""
        self.proofs.require_nobody_inside(what)
        self.proofs.require(BEFORE_POWER, what)
        self._switching_on += 1
        try:
            await self._send(action, order, sent_at)
        finally:
            self._switching_on -= 1

    def forget(self, client_id: str) -> bool:
        """Dieses Gerät ist weg. Melde, ob es den Einrichtbetrieb eingeschaltet haben kann."""
        self.proofs.client_disconnected(client_id)
        was_in_setup = client_id in self._in_setup
        self._in_setup.discard(client_id)
        return was_in_setup

    def _stay_within_the_travel(self, params: Mapping[str, object]) -> None:
        """Lehne einen Schritt über die Grenze ab. LinuxCNC ließe ihn weg und sagte nichts.

        Ohne Referenz kennt die Achse keine.
        """
        axis = cast(AxisName, params["axis"])
        if not self._control.read_state().homed.get(axis):
            return
        direction, distance = str(params["direction"]), cast(float, params["distance_mm"])
        reason = self._limit_reason(axis, direction, 0.0, distance)
        if reason is not None:
            text = f"Hier endet der Verfahrweg der Achse {axis.upper()}."
            raise CommandRejectedError(reason, text)

    def _way_to_the_parking_place(self) -> Mapping[str, object]:
        """Nenne, wohin Z vor dem Ausschalten fährt (ADR-0043)."""
        place = self._profile.parking
        if place is None:
            text = "Im Profil steht keine Parkstelle. „Maschine ausschalten“ geht immer."
            raise CommandRejectedError("not_available", text)
        return {
            **asdict(place),
            "down_mm_min": min(_PARKS_WITH_MM_MIN, self._profile.axes["z"].max_velocity_mm_min),
            "spindle_coasts_s": self._profile.spindle.spinup_s or 0.0,
        }

    def _run_of_the_spindle(self, params: Mapping[str, object]) -> Mapping[str, object]:
        """Lass die Spindel kurz laufen, aber nur ohne Werkzeug, und nur, was sie laut Profil kann.

        SAFETY: Somebody looks at her from close by, and a tool may be too long for that speed.
        """
        spindle, rpm = self._profile.spindle, cast(float, params["rpm"])
        if params["direction"] == "ccw" and not spindle.can_reverse:
            text = "Laut Profil kann die Spindel nicht links herum laufen."
            raise CommandRejectedError("not_available", text)
        if not spindle.has_speeds and rpm != spindle.rpm_max:
            # SAFETY: Whoever asks for 1000 must not get 24000 (B-413).
            text = (
                "Die Steuerung kann diese Spindel nur ein- und ausschalten. Sie läuft immer mit "
                f"{decimal_text(spindle.rpm_max)} U/min."
            )
            raise CommandRejectedError("limit_violation", text)
        if not spindle.rpm_min <= rpm <= spindle.rpm_max:
            text = (
                f"Die Spindel läuft laut Profil mit {decimal_text(spindle.rpm_min)} bis "
                f"{decimal_text(spindle.rpm_max)} U/min."
            )
            raise CommandRejectedError("limit_violation", text)
        basis = self._control.basis()
        if basis.start.tool or not basis.tool_told or basis.aborted_change is not None:
            text = (
                "Zur Probe läuft die Spindel nur ohne Werkzeug. Bitte herausnehmen und unter "
                "„Werkzeuge“ angeben, dass die Spindel leer ist."
            )
            raise CommandRejectedError("wrong_tool", text)
        ramp = spindle.spinup_s or 0.0  # Auslaufen dauert meist ebenso lang.
        return {
            "direction": params["direction"],
            "rpm": rpm,
            "seconds": ramp + _TRIES_THE_SPINDLE_FOR_SECONDS,
            "coasts_s": ramp,
        }

    # ---- Inbetriebnahme ------------------------------------------------------------------------

    def commission(
        self, what: str, params: Mapping[str, Any], client_id: str
    ) -> Mapping[str, object] | None:
        """Führe ein Kommando unter ``commissioning.`` aus. An der Maschine ändert keines etwas."""
        match what:
            case "get":
                return self.proofs.document()
            case "begin":
                reason = check_control(self._control.control_state)
                if reason is not None:
                    raise CommandRejectedError(reason)
                view = self._view()
                if self._switching_on or (view is not None and view.moving is not None):
                    # SAFETY: The machine goes on in a moment, or an axis is still on her way. Then
                    # the gauge was set to zero too early, and the scale came out 6 % wrong (B-446).
                    text = "Die Maschine führt gerade noch etwas aus. Bitte gleich noch einmal."
                    raise CommandRejectedError("busy", text)
                self.proofs.begin(
                    params["page"], params["by"], client_id, params.get("proof"), view
                )
            case "answer":
                self.proofs.answer(
                    params["proof"],
                    params.get("answer"),
                    params.get("measured_mm"),
                    client_id,
                    self._view(),
                    terminal=params.get("terminal"),
                )
            case "skip":
                self.proofs.skip(
                    params["proof"], params["by"], params["reason"], client_id, self._view()
                )
            case "discard":
                self.proofs.discard(params["proof"], client_id)
            case _:
                self.proofs.end(client_id, self._view())
        return None

    def go_on_from(self, previous: SetupCommands) -> None:
        """Diese Sitzung löst jene ab. Wer gerade in die Maschine fasst, tut es immer noch."""
        self.proofs.go_on_from(previous.proofs)

    def observe(self) -> None:
        """Sieh nach, ob sich gerade etwas zeigt. Kommt alle 0,1 s."""
        status = self._control.snapshot()
        self.proofs.observe(status, time.monotonic(), lost_card=self._has_lost_the_card)

    def fields(self) -> Mapping[str, Callable[[], object]]:
        """Nenne die Felder des Status, die dieses Modul kennt."""
        place = self._profile.parking
        return {
            "parking": lambda: None if place is None else asdict(place),
            "commissioning": self.proofs.summary,
        }

    def _view(self) -> View | None:
        status = self._control.snapshot()
        return View.of(status, time.monotonic(), lost_card=self._has_lost_the_card)

    @property
    def _has_lost_the_card(self) -> bool:
        """Melde, ob die Steuerung ausgefallen ist, weil ihre Karte nicht mehr antwortet.

        SAFETY: Not whenever she failed. A cycle that came too late would pass for a cable that
        somebody pulled, and nobody would look for what is really wrong (B-421).
        """
        failure = self._control.control_failure
        return failure is not None and failure.cause == CARD_SILENT
