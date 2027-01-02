"""Antasten aus Sicht des Service (ADR-0031): Abläufe zusammenstellen, Berührungen deuten.

Der Maschinenprozess meldet nur, wo die Achsen standen, als der Taster auslöste. Erst hier wird
daraus eine Kante, eine Höhe oder eine Länge, denn dafür braucht es die Werkzeugtabelle und die
Bezugshöhen. Gemessen ist damit noch nichts übernommen.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Protocol, cast

from config.profile import MachineProfile, ProbeProfile, ToolsetterProfile
from core.errors import CommandRejectedError
from core.machine.offsets import Vector
from core.machine.probing import Kind
from core.machine_notes import LengthReference, MachineNotes
from core.program_runner import MachineBasis
from core.state_machine import AXES, AxisName
from core.texts import decimal_text, timestamp
from core.tool_data import SAY_WHAT_IS_IN_IT, ToolData, ToolsInUse
from core.zero_points import SYSTEM, ZeroPoints

EXPIRES_AFTER_SECONDS: Final = 600.0
"""So lange gilt ein Ergebnis. Danach weiß niemand mehr, was inzwischen am Tisch geschah (B-56)."""
AT_THE_TOOLSETTER: Final = frozenset({"tool_length", "calibrate_toolsetter"})

# SAFETY: So much above the reference height the search for a tool ends. Without a tool the spindle
# itself would press the tool setter down.
_STAYS_ABOVE_MM: Final = 5.0
# SAFETY: So much room there must be between the tool at the very top and the tool setter below it.
_PASSES_ABOVE_BY_MM: Final = 3.0
# So viel Platz bleibt noch, wo der Eilgang vor dem Messtaster endet.
_ENDS_BESIDE_BY_MM: Final = 10.0
_LONGEST_TOOL_MM: Final = 1000.0
# So verschieden weit darf es in einem Ring in X und in Y sein.
_ROUND_WITHIN_MM: Final = 0.05
# So viel wirkt eine Kugel höchstens größer oder kleiner, als sie ist.
_TIP_DIFFERS_AT_MOST_MM: Final = 0.5
_ACCURATE_TO_DIGITS: Final = 4
# So weit daneben verfälscht eine Kugel mit 4 mm Durchmesser die Kante um weniger als 1 µm.
_BESIDE_THE_CORNER_MM: Final = 0.05


class ProbeMachine(Protocol):
    """Was dieser Dienst von der Steuerung braucht."""

    @property
    def machine(self) -> Mapping[str, object] | None: ...

    @property
    def tools(self) -> ToolsInUse: ...

    @property
    def notes(self) -> MachineNotes: ...

    @property
    def parameters_version(self) -> int: ...

    def basis(self) -> MachineBasis: ...


@dataclass(frozen=True)
class Contact:
    """Eine Berührung: Achse, Richtung der Suche und wo die Spindel dabei stand."""

    axis: AxisName
    sign: int
    at: Vector

    @property
    def place(self) -> float:
        """Nenne die Stelle in der Achse, in der gesucht wurde."""
        return self.at[AXES.index(self.axis)]


@dataclass(frozen=True)
class Order:
    """Ein Ablauf, so wie er begonnen hat."""

    kind: Kind
    params: Mapping[str, object]
    """Für den Maschinenprozess."""
    tool: ToolData
    """Damit wird gemessen, mit diesen Maßen."""
    ring_mm: float | None = None
    """Innendurchmesser des Rings, in dem die Kugel kalibriert wird."""
    reference: LengthReference | None = None
    """Gegen diese Bezugshöhe wird die Länge gerechnet."""
    directions: Mapping[str, str] = field(default_factory=dict)
    """Dorthin sucht er, oder dorthin zeigt die Schneide, an der er misst."""


@dataclass(frozen=True)
class Measured:
    """Was sich aus den Berührungen ergibt."""

    spot: Mapping[AxisName, float] | None = None
    diameter_mm: float | None = None
    length_mm: float | None = None
    height_mm: float | None = None
    """Bezugshöhe des Messtasters."""


@dataclass(frozen=True)
class Result:
    """Das Ergebnis eines Ablaufs, solange es gilt."""

    order: Order
    contacts: tuple[Contact, ...]
    failure: str | None
    measured: Measured
    shift_mm: float | None
    zero: ZeroPoints
    """Diese Nullpunkte galten dabei."""
    version: int
    ends_at: float
    measured_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``probe.schema.json``."""
        measured = self.measured
        return {
            "result_id": self.id,
            "kind": self.order.kind,
            "measured_at": timestamp(self.measured_at),
            "expires_at": timestamp(self.measured_at + timedelta(seconds=EXPIRES_AFTER_SECONDS)),
            "failure": self.failure,
            "spot": None if measured.spot is None else dict(measured.spot),
            "diameter_mm": measured.diameter_mm,
            "tool": self.order.tool.number or None,
            "length_mm": measured.length_mm,
            "shift_mm": self.shift_mm,
        }


class ProbeCycles:
    """Stellt Abläufe zusammen und hält das letzte Ergebnis fest, solange es gilt."""

    def __init__(
        self,
        control: ProbeMachine,
        profile: MachineProfile,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._control = control
        self._profile = profile
        self._clock = clock
        self._order: Order | None = None
        """Dieser Ablauf ist begonnen und noch nicht ausgewertet."""
        self._seen = 0
        """So viele Abläufe des Maschinenprozesses sind ausgewertet."""
        self._result: Result | None = None

    # ---- Ein Ablauf beginnt ----------------------------------------------------------------------

    def plan(
        self, kind: Kind, params: Mapping[str, object], basis: MachineBasis, *, is_a_probe: bool
    ) -> Order:
        """Stelle einen Ablauf zusammen oder sage, was dafür fehlt.

        ``is_a_probe``: Das Werkzeug in der Spindel steht als Taster in der Tabelle.
        """
        self._require_a_known_tool(basis, cast(int | None, params.get("tool")))
        if kind in AT_THE_TOOLSETTER:
            return self._at_the_toolsetter(kind, params.get("lowest_point"), basis)
        probe = self._profile.probe
        if probe is None:
            raise _not_available("Im Profil dieser Maschine steht kein Taster.")
        if basis.start.tool != probe.tool:
            text = f"Dafür muss T{probe.tool} stecken, der Taster."
            raise CommandRejectedError("wrong_tool", text)
        tool = basis.tools.get(probe.tool)
        if tool is None or not is_a_probe or tool.diameter_mm <= 0:
            # SAFETY: An end mill under this number gives no signal, and the axis would push it into
            # the part.
            raise _not_available(
                f"T{probe.tool} steht nicht als Taster in der Werkzeugtabelle. Bitte dort anlegen, "
                "mit dem Durchmesser seiner Kugel."
            )
        order = Order(kind, {"motion": _motion_of(probe)}, tool)
        if kind == "surface" and tool.length_mm <= 0:
            raise _not_available(
                f"T{probe.tool} hat in der Werkzeugtabelle keine Länge. Ohne sie ergibt sich keine "
                "Höhe. Bitte zuerst die Länge des Tasters messen."
            )
        if kind == "calibrate_length":
            return replace(order, reference=self._length_reference(basis))
        if kind == "calibrate_tip":
            return replace(order, ring_mm=float(cast(float, params["diameter_mm"])))
        extra = {"tip_radius_mm": tool.diameter_mm / 2.0} if kind == "corner_outside" else {}
        return replace(
            order, params={**order.params, **params, **extra}, directions=_directions_of(params)
        )

    def begins(self, order: Order) -> None:
        """Dieser Ablauf geht gleich hinaus. Ein früheres Ergebnis gilt nicht mehr."""
        self._order, self._result = order, None

    def refused(self) -> None:
        """Er hat gar nicht erst begonnen."""
        self._order = None

    def _at_the_toolsetter(self, kind: Kind, lowest_point: object, basis: MachineBasis) -> Order:
        setter, number = self._profile.toolsetter, basis.start.tool
        if setter is None:
            raise _not_available("Im Profil dieser Maschine steht kein Messtaster.")
        if self._profile.probe is not None and number == self._profile.probe.tool:
            text = (
                f"T{number} ist der Taster, und der gehört nicht auf den Messtaster. Seine Länge "
                "misst er an der Fläche, an der die Bezugshöhe gemerkt ist."
            )
            raise CommandRejectedError("wrong_tool", text)
        tool = basis.tools.get(number)
        if tool is None:
            says = "ist die Spindel leer" if number == 0 else f"fehlt T{number} in der Tabelle"
            text = f"Laut Steuerung {says}. Der Messtaster braucht ein Werkzeug von dort."
            raise CommandRejectedError("wrong_tool", text)
        lowest, reference = self._profile.axes["z"].travel_min_mm, None
        if kind == "tool_length":
            reference = self._toolsetter_reference(setter, basis)
            lowest = reference.height_mm + _STAYS_ABOVE_MM
            if reference.height_mm + tool.length_mm > -_PASSES_ABOVE_BY_MM:
                # SAFETY: The way over there is level. It would hit the tool setter from the side.
                raise _not_available(
                    f"T{number} ist laut Tabelle {decimal_text(tool.length_mm)} mm lang. Damit "
                    "käme es auch ganz oben nicht über den Messtaster hinweg. Ist es wirklich so "
                    "lang, bitte von Hand messen, sonst zuerst die Länge berichtigen."
                )
        elif tool.length_mm <= 0:
            raise _not_available(
                f"T{number} hat in der Werkzeugtabelle keine Länge. Zum Einrichten taugt nur ein "
                "Werkzeug, dessen Länge stimmt."
            )
        x_mm, radius_mm = setter.x_mm, tool.diameter_mm / 2.0
        directions: Mapping[str, str] = {}
        if tool.diameter_mm > setter.plate_diameter_mm:
            # SAFETY: A face mill is hollow in the middle, a drill has its tip there. Measured in
            # the wrong place either one comes out too short, and every program goes too deep by
            # that much. Which of the two it is, only the operator knows.
            if lowest_point is None:
                raise _not_available(
                    f"T{number} ist breiter als die Tastfläche. Bitte angeben, ob seine tiefste "
                    "Stelle in der Mitte liegt oder außen an den Schneiden."
                )
            if lowest_point == "edge":
                x_mm = self._profile.beside_the_toolsetter(radius_mm)
                directions = {"x": self._profile.tooth_direction}
        travel = self._profile.axes["z"]
        params = {
            "at": {"x": x_mm, "y": setter.y_mm},
            "center": {"x": setter.x_mm, "y": setter.y_mm},
            "clear_mm": setter.plate_diameter_mm / 2.0 + radius_mm + _ENDS_BESIDE_BY_MM,
            "lowest_mm": lowest,
            "motion": _motion_of(setter, travel.travel_max_mm - travel.travel_min_mm),
        }
        return Order(kind, params, tool, reference=reference, directions=directions)

    def _require_a_known_tool(self, basis: MachineBasis, named: int | None) -> None:
        """Lehne ab, solange nicht sicher ist, was steckt, oder wenn es nicht das genannte ist.

        SAFETY: Every contact is calculated with the measures of this tool.
        """
        number = basis.start.tool
        if not basis.tool_told or basis.aborted_change is not None:
            text = f"Es steht nicht fest, was in der Spindel steckt. Bitte {SAY_WHAT_IS_IN_IT}."
            raise CommandRejectedError("wrong_tool", text)
        if named is not None and named != number:
            says = f"steckt T{number}" if number else "ist die Spindel leer"
            raise CommandRejectedError("wrong_tool", f"Laut Steuerung {says}, nicht T{named}.")

    def _length_reference(self, basis: MachineBasis) -> LengthReference:
        reference = self._control.notes.now.length_reference
        if reference is None:
            raise _not_available(
                "Es gibt keine Bezugshöhe. Zuerst mit der leeren Spindel oder einem Werkzeug "
                "bekannter Länge eine Fläche berühren und „Bezugshöhe merken“ drücken."
            )
        why = reference.why_outdated(basis.tools)
        if why is not None:
            raise _not_available(f"{why} Bitte neu merken.")
        return reference

    def _toolsetter_reference(
        self, setter: ToolsetterProfile, basis: MachineBasis
    ) -> LengthReference:
        reference = self._control.notes.now.toolsetter_reference
        if reference is None:
            raise _not_available(
                "Der Messtaster ist noch nicht eingerichtet. Dafür braucht es einmal ein Werkzeug, "
                "dessen Länge stimmt."
            )
        if reference.at_mm != (setter.x_mm, setter.y_mm):
            raise _not_available(
                "Seit dem Einrichten steht der Messtaster laut Profil an einer anderen Stelle. "
                "Bitte neu einrichten."
            )
        why = reference.why_outdated(basis.tools)
        if why is not None:
            raise _not_available(f"{why} Bitte den Messtaster neu einrichten.")
        return reference

    # ---- Ein Ablauf ist zu Ende ------------------------------------------------------------------

    def observe(self) -> None:
        """Werte einen beendeten Ablauf aus und verwirf ein Ergebnis, das nicht mehr gilt."""
        machine = self._control.machine
        if machine is None:
            self._order = self._result = None
            return
        probing = cast(Mapping[str, Any], machine["probing"])
        is_new = probing["number"] != self._seen and probing["running"] is None
        if self._order is not None and is_new:
            self._result, self._order = self._evaluated(self._order, probing), None
        if self._order is None and probing["running"] is None:
            self._seen = probing["number"]
        if self._result is not None and not self._still_holds(self._result):
            self._result = None

    def _evaluated(self, order: Order, probing: Mapping[str, Any]) -> Result:
        contacts = tuple(
            Contact(
                contact["axis"],
                1 if contact["direction"] == "plus" else -1,
                (contact["at"]["x"], contact["at"]["y"], contact["at"]["z"]),
            )
            for contact in probing["contacts"]
        )
        # Zuerst, denn das kann scheitern. Dann kommt derselbe Ablauf beim nächsten Mal dran.
        version, zero = self._control.parameters_version, self._control.basis().zero
        failure, measured, shift = cast(str | None, probing["failure"]), Measured(), None
        if failure is None:
            try:
                measured = evaluate(order, contacts)
            except ValueError as error:
                failure = str(error)
        if measured.height_mm is not None:
            shift = self._set_up_the_toolsetter(order.tool, measured.height_mm)
        elif measured.length_mm is not None:
            self._keep_the_reference(order, measured.length_mm)
        return Result(
            order,
            contacts,
            failure,
            measured,
            shift,
            zero,
            version,
            self._clock() + EXPIRES_AFTER_SECONDS,
        )

    def _set_up_the_toolsetter(self, tool: ToolData, height_mm: float) -> float | None:
        """Merke dir seine Höhe und nenne, um wie viel sie sich geändert hat."""
        setter, notes = self._profile.toolsetter, self._control.notes
        assert setter is not None
        before, at_mm = notes.now.toolsetter_reference, (setter.x_mm, setter.y_mm)
        now = timestamp(datetime.now(UTC))
        reference = LengthReference(height_mm, tool.number, now, (tool.length_mm,), at_mm)
        notes.change(toolsetter_reference=reference)
        if before is None or before.at_mm != at_mm:
            return None
        return round(height_mm - before.height_mm, _ACCURATE_TO_DIGITS)

    def _keep_the_reference(self, order: Order, length_mm: float) -> None:
        """Hat jemand das Werkzeug neu gemessen, mit dem die Bezugshöhe gesetzt ist, gilt sie auch
        noch mit der neuen Länge."""
        reference = order.reference
        if reference is None or reference.tool != order.tool.number:
            return
        name = "length_reference" if reference.at_mm is None else "toolsetter_reference"
        kept = reference.with_its_tool_measured(order.tool, length_mm)
        self._control.notes.change(**{name: kept})

    def _still_holds(self, result: Result) -> bool:
        """Melde, ob seit der Messung noch alles so ist wie dabei.

        SAFETY: Referenced anew, the same place has other coordinates. And whoever has set another
        zero point since then does not expect that one more tap throws it over.
        """
        machine = self._control.machine
        if machine is None or self._clock() >= result.ends_at:
            return False
        homed = cast(Mapping[str, bool], machine["homed"])
        number = cast(Mapping[str, int], machine["tool"])["number"]
        tool = result.order.tool
        now = next((one for one in self._control.tools.tools if one.number == number), None)
        if not all(homed[axis] for axis in AXES) or now is None or number != tool.number:
            return False
        if now.differs_from(tool):
            return False
        if self._control.parameters_version == result.version:
            return True
        return self.is_from_these(result, self._control.basis().zero)

    @staticmethod
    def is_from_these(result: Result, zero: ZeroPoints) -> bool:
        """Melde, ob bei der Messung dieselben Nullpunkte galten. Welches System davon gewählt ist,
        zählt nicht."""
        return not zero.changed_from(result.zero) - {SYSTEM}

    # ---- Was davon gilt --------------------------------------------------------------------------

    def current(self, result_id: str, now: ZeroPoints) -> Result:
        """Nenne das Ergebnis mit dieser Kennung oder lehne ab, wenn es nicht mehr gilt."""
        result = self._result
        if (
            result is None
            or result.id != result_id
            or not self._still_holds(result)
            or not self.is_from_these(result, now)
        ):
            text = "Dieses Ergebnis gilt nicht mehr. Bitte noch einmal antasten."
            raise CommandRejectedError("not_found", text)
        return result

    def document(self, seen: Mapping[str, Any]) -> dict[str, object]:
        """Ergänze, was der Maschinenprozess von den Tastern sieht, zur Form aus
        ``probe.schema.json``."""
        order = self._order if seen.get("running") is not None else None
        document = {
            **seen,
            "directions": {} if order is None else dict(order.directions),
            "result": None if self._result is None else self._result.as_document(),
        }
        probe, setter = self._profile.probe, self._profile.toolsetter
        if probe is not None:
            furthest_mm = probe.max_search_distance_mm
            document["probe"] = {**seen["probe"], "max_search_distance_mm": furthest_mm}
        if setter is not None:
            reference = self._control.notes.now.toolsetter_reference
            if reference is not None and reference.at_mm != (setter.x_mm, setter.y_mm):
                reference = None
            document["toolsetter"] = {
                **seen["toolsetter"],
                "plate_diameter_mm": setter.plate_diameter_mm,
                "tooth_direction": self._profile.tooth_direction,
                "reference": None if reference is None else reference.as_document(),
            }
        return document


def _directions_of(params: Mapping[str, object]) -> dict[str, str]:
    """Nenne, wohin ein Ablauf am Teil sucht. Bohrung und Oberfläche haben keine Richtung."""
    if "axis" in params:
        return {str(params["axis"]): str(params["direction"])}
    return {
        axis: str(params[f"{axis}_direction"]) for axis in "xy" if f"{axis}_direction" in params
    }


def evaluate(order: Order, contacts: Sequence[Contact]) -> Measured:
    """Rechne aus, was die Berührungen bedeuten. Ein ``ValueError`` nennt, was nicht stimmt."""
    tool, places = order.tool, [_edge(contact, order.tool) for contact in contacts]
    if order.kind in {"tool_length", "calibrate_length"}:
        assert order.reference is not None
        length_mm = round(contacts[0].at[2] - order.reference.height_mm, _ACCURATE_TO_DIGITS)
        if not 0.0 < length_mm <= _LONGEST_TOOL_MM:
            raise ValueError(
                f"Das ergäbe eine Länge von {decimal_text(length_mm)} mm. Stimmt die Bezugshöhe "
                "noch?"
            )
        return Measured(length_mm=length_mm)
    if order.kind == "calibrate_toolsetter":
        return Measured(height_mm=contacts[0].at[2] - tool.length_mm)
    if order.kind == "surface":
        return Measured({"z": round(contacts[0].at[2] - tool.length_mm, _ACCURATE_TO_DIGITS)})
    if order.kind == "calibrate_tip":
        return Measured(diameter_mm=_tip_diameter(order, contacts))
    if order.kind == "bore":
        right, left, back, front = places
        spot = {"x": (right + left) / 2.0, "y": (back + front) / 2.0}
        return Measured(_rounded(spot), round(back - front, _ACCURATE_TO_DIGITS))
    if order.kind == "corner_outside":
        _require_flat_contacts(tool, contacts, places)
    return Measured(_rounded({c.axis: place for c, place in zip(contacts, places, strict=True)}))


def _require_flat_contacts(
    tool: ToolData, contacts: Sequence[Contact], places: Sequence[float]
) -> None:
    """Prüfe, dass die Kugel beide Kanten mit ihrer Seite berührt hat und nicht die Ecke gestreift.

    SAFETY: Standing half a radius beside the corner she touches it with her flank, up to 1.4 mm too
    late. The other edge was found nevertheless, and the zero point was wrong without a word.
    """
    for contact, other, edge in zip(contacts, reversed(contacts), reversed(places), strict=True):
        index = AXES.index(other.axis)
        stood = contact.at[index] - (tool.x_mm, tool.y_mm, 0.0)[index]
        if (stood - edge) * other.sign < -_BESIDE_THE_CORNER_MM:
            raise ValueError(
                f"Bei der Suche in {contact.axis.upper()} stand der Taster schon neben der Ecke "
                "und hat sie nur gestreift. Bitte weiter zur Mitte der Kante stellen."
            )


def _edge(contact: Contact, tool: ToolData) -> float:
    """Nenne die Stelle, an der das Teil beginnt: einen Radius vor der Mitte der Kugel."""
    offset = (tool.x_mm, tool.y_mm, 0.0)[AXES.index(contact.axis)]
    return contact.place - offset + contact.sign * tool.diameter_mm / 2.0


def _tip_diameter(order: Order, contacts: Sequence[Contact]) -> float:
    """Rechne aus, wie groß die Kugel wirkt: So viel kürzer als der Ring ist ihr Weg darin.

    SAFETY: Half of an error is in every edge from now on.
    """
    assert order.ring_mm is not None
    # Die ersten beiden liegen auf irgendeiner Sehne. Erst danach geht es durch die Mitte.
    y_upper, y_lower, x_upper, x_lower = (contact.place for contact in contacts[2:])
    in_x, in_y = x_upper - x_lower, y_upper - y_lower
    if abs(in_x - in_y) > _ROUND_WITHIN_MM:
        raise ValueError(
            f"Der Weg im Ring ist in X {decimal_text(round(in_x, 3))} mm und in Y "
            f"{decimal_text(round(in_y, 3))} mm. Liegt er eben, und ist er rund?"
        )
    diameter = round(order.ring_mm - (in_x + in_y) / 2.0, _ACCURATE_TO_DIGITS)
    if abs(diameter - order.tool.diameter_mm) > _TIP_DIFFERS_AT_MOST_MM:
        raise ValueError(
            f"Damit wirkte die Kugel {decimal_text(diameter)} mm groß, in der Werkzeugtabelle "
            f"stehen {decimal_text(order.tool.diameter_mm)} mm. Stimmt der Durchmesser des Rings?"
        )
    return diameter


def _rounded(spot: Mapping[str, float]) -> dict[AxisName, float]:
    return {cast(AxisName, axis): round(at, _ACCURATE_TO_DIGITS) for axis, at in spot.items()}


def _motion_of(
    feeler: ProbeProfile | ToolsetterProfile, search_mm: float | None = None
) -> dict[str, float]:
    if search_mm is None:
        search_mm = cast(ProbeProfile, feeler).max_search_distance_mm
    return {
        "fast_mm_min": feeler.fast_feed_mm_min,
        "fine_mm_min": feeler.fine_feed_mm_min,
        "search_mm": search_mm,
        "retract_mm": feeler.retract_distance_mm,
    }


def _not_available(text: str) -> CommandRejectedError:
    return CommandRejectedError("not_available", text)
