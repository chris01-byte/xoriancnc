"""Inbetriebnahme, wo etwas läuft oder fährt: Antriebe, Achsen und Spindel (ADR-0042)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from core.errors import CommandRejectedError
from tests.commissioning_bench import Mill
from tests.mesa_profiles import closed, opened


@pytest.fixture
def mill(tmp_path: Path) -> Mill:
    return Mill.with_card(tmp_path)


def _refusal(call: Callable[[], object]) -> tuple[str, str]:
    with pytest.raises(CommandRejectedError) as refused:
        call()
    return refused.value.reason, str(refused.value.message)


def _step(mill: Mill) -> str:
    return str((mill.running or {})["step"])


# ---- Antriebe ------------------------------------------------------------------------------------


def test_the_calculation_is_shown_and_somebody_compares_it(mill: Mill) -> None:
    mill.done_before("drives")
    found = mill.commissioning.document()["proofs"]
    (about,) = [str(one["about"]) for one in found if one["id"] == "drive.x"]  # type: ignore[attr-defined]
    # 3000 mm/min mal 800 Schritte sind 40 kHz, 2,5 µs und 2,5 µs sind 200 kHz ohne Reserve.
    assert about.startswith("3000 mm/min bei 800 Schritten je mm sind 40 kHz.")
    assert "gehen 160 kHz" in about

    mill.begin("drives", "drive.x")
    assert _refusal(lambda: mill.answer("drive.x", "right_way"))[0] == "not_available"
    mill.answer("drive.x", "compared")

    assert mill.state("drive.x") == "proven"


def _press_the_estop(mill: Mill) -> None:
    mill.pressed.add("estop")
    mill.activity = "estop"
    mill.look(2)


def _let_z_rest(mill: Mill, looks: int = 310) -> None:
    mill.activity = "idle"
    mill.look()
    _press_the_estop(mill)
    mill.look(looks)


@pytest.mark.parametrize(
    ("sunk_mm", "holds", "says"),
    [(0.0, True, "nicht gesunken"), (0.1, False, "0,1 mm gesunken"), (5.0, False, "5 mm")],
)
def test_how_far_z_sinks_without_power(mill: Mill, sunk_mm: float, holds: bool, says: str) -> None:
    """# SAFETY: Gemessen und ins Profil eingetragen (ADR-0043). Ein Zehntel in einer halben Minute
    ist ein Zentimeter in der Stunde, also zählt alles, was zu sehen ist (B-418)."""
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    assert _step(mill) == "switch_on"
    assert _refusal(lambda: mill.measure("rest.z", 0.0))[0] == "not_available"

    mill.activity = "idle"
    mill.look()
    assert _step(mill) == "trip"
    _press_the_estop(mill)
    assert _step(mill) == "measure"
    mill.look(290)
    reason, message = _refusal(lambda: mill.measure("rest.z", sunk_mm))
    assert reason == "not_available" and "warten" in message
    mill.look(11)
    mill.measure("rest.z", sunk_mm)

    # Im Profil stand dazu noch nichts. Gemessen ist es trotzdem.
    assert mill.state("rest.z") == "proven"
    assert mill.fixes == {"axes.z.holds_without_power": holds}
    assert says in mill.result("rest.z")


@pytest.mark.parametrize(("sunk_mm", "state"), [(0.0, "proven"), (5.0, "outdated")])
def test_what_was_measured_has_to_stand_in_the_profile(
    tmp_path: Path, sunk_mm: float, state: str
) -> None:
    """# SAFETY: Stand dort, Z halte von selbst, galt auch eine als nachgewiesen, die absank, und
    nach einem Neustart warnte davor nichts mehr (B-418)."""
    mill = Mill.with_card(tmp_path, axes__z__holds_without_power=True)
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    _let_z_rest(mill)
    mill.measure("rest.z", sunk_mm)

    assert mill.state("rest.z") == state
    assert mill.pages["drives"] == "open"
    if state == "proven":
        assert mill.fixes == {}
        return
    assert mill.fixes == {"axes.z.holds_without_power": False}
    # Steht es im neuen Profil, ist es nachgewiesen. Noch einmal messen muss es niemand.
    other = Mill.with_card(tmp_path, axes__z__holds_without_power=False)
    other.proofs = mill.proofs
    assert other.state("rest.z") == "proven"


def test_switching_off_does_not_show_whether_z_holds(mill: Mill) -> None:
    """# SAFETY: Ohne Ausgang für die Freigabe hat der Motor dann weiter Strom. Z bliebe stehen, und
    im Profil stünde, sie halte auch ohne. Mit einem Ausgang hat er keinen mehr, und Z liegt schon
    unten, bis jemand den Not-Aus drückt. Auch das sah aus, als hielte sie (B-436)."""
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    mill.activity = "idle"
    mill.look()
    mill.activity = "off"
    mill.look(2)
    assert _step(mill) == "trip", "Vielleicht kommt der Not-Aus gerade erst an."
    mill.look(2)

    assert _step(mill) == "switch_on" and "nicht durch den Not-Aus" in mill.hint()
    _press_the_estop(mill)
    mill.look(400)
    assert _refusal(lambda: mill.measure("rest.z", 0.0))[0] == "not_available"
    mill.pressed.discard("estop")
    mill.activity = "idle"
    mill.look()
    mill.activity = (
        "off"  # Der Not-Aus schaltet ab, und seine Rückmeldung kommt einen Blick danach.
    )
    mill.look(1)
    _press_the_estop(mill)
    assert _step(mill) == "measure" and (mill.running or {})["hint"] is None


def test_z_rests_only_while_the_estop_is_pressed(mill: Mill) -> None:
    """# SAFETY: Entriegelt hat der Antrieb wieder Strom. Die Zeit danach zählt nicht."""
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    _let_z_rest(mill, 50)
    mill.pressed.discard("estop")
    mill.activity = "off"
    mill.look(400)

    assert _step(mill) == "switch_on" and "war nur 5 s gedrückt" in mill.hint()
    assert "mindestens 30 s lang" in mill.hint()
    assert _refusal(lambda: mill.measure("rest.z", 0.0))[0] == "not_available"

    mill.activity = "idle"
    mill.look()
    assert (mill.running or {})["hint"] is None
    _press_the_estop(mill)
    mill.look(300)
    mill.pressed.discard("estop")  # Wer erst danach ans Gerät geht, darf trotzdem eintragen.
    mill.activity = "off"
    mill.look(300)
    mill.measure("rest.z", 0.0)
    assert mill.proofs["rest.z"].result == "In 30 s ohne Strom nicht gesunken."


# ---- Drehrichtung --------------------------------------------------------------------------------


def _at_axes(mill: Mill, page: str) -> Mill:
    mill.done_before(page)
    mill.drive("x")
    return mill


def test_a_direction_needs_a_step(mill: Mill) -> None:
    """# SAFETY: Wer nur bestätigt, hat nichts gesehen."""
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")
    assert _refusal(lambda: mill.answer("direction.x", "as_shown"))[0] == "not_available"

    mill.drive("y", 1.0)
    assert _step(mill) == "drive", "Gefahren ist eine andere Achse."
    mill.drive("x", 0.01)
    assert _step(mill) == "drive", "So wenig sieht niemand."
    mill.drive("x", -0.1)
    assert (_step(mill), (mill.running or {})["moved_mm"]) == ("answer", -0.1)
    mill.answer("direction.x", "as_shown")

    assert mill.state("direction.x") == "proven"
    assert mill.result("direction.x") == "In Richtung des Pfeils gefahren, 0,1 mm."


@pytest.mark.parametrize("steps", [(1.0, -0.1), (0.1, 0.1, -0.1), (1.0, 1.0, -1.0), (-1.0, 0.1)])
def test_only_the_last_step_is_asked_for(mill: Mill, steps: tuple[float, ...]) -> None:
    """# SAFETY: Gezeigt war die Summe. Nach zwei Schritten vor und einem zurück zeigte der Pfeil
    nach vorn, gesehen hatte jeder den letzten, und die verkehrte Richtung galt als nachgewiesen.
    Die Referenzfahrt lief danach in das falsche Ende (B-403)."""
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")

    mill.drive("x", *steps)

    assert (mill.running or {})["moved_mm"] == steps[-1]
    assert _step(mill) == "answer"


def test_a_step_back_right_after_it_is_a_new_one(mill: Mill) -> None:
    """Auch wenn zwischen beiden niemand gesehen hat, dass sie stand."""
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")
    mill.moving = "x"
    for way in (0.5, 0.5, -0.2, -0.2, -0.2):
        mill._go("x", way)
        mill.look(1)

    assert (mill.running or {})["moved_mm"] == pytest.approx(-0.6)


def test_the_way_goes_on_while_she_drives(mill: Mill) -> None:
    """Ein langsamer Schritt bleibt ein Schritt, auch wenn er zwischen zwei Blicken stockt."""
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")
    mill.moving = "x"
    for way in (0.3, 0.0, 0.3, 0.4):
        mill._go("x", way)
        mill.look(1)

    assert (mill.running or {})["moved_mm"] == pytest.approx(1.0)


def test_leaving_the_setup_mode_does_not_undo_what_was_seen(mill: Mill) -> None:
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")
    mill.drive("x", 1.0)
    mill.switch_off()
    mill.look(3)
    assert (_step(mill), (mill.running or {})["moved_mm"]) == ("answer", 1.0)

    mill.drive("x", -0.1)  # Neu eingeschaltet, zählt er ab null.
    assert (mill.running or {})["moved_mm"] == -0.1


def test_the_wrong_direction_becomes_a_correction(mill: Mill) -> None:
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")
    mill.drive("x", 1.0)
    mill.answer("direction.x", "did_not_move")
    assert "Antrieb Strom" in mill.hint() and mill.state("direction.x") == "open"
    assert _step(mill) == "drive"
    assert _refusal(lambda: mill.answer("direction.x", "reversed"))[0] == "not_available"

    mill.drive("x", 1.0)
    mill.answer("direction.x", "reversed")

    assert mill.fixes == {"axes.x.drive.reverse": True}
    assert mill.state("direction.x") == "open" and mill.running is None
    assert "x" in mill.commissioning.unproven_axes


def test_doubted_and_found_wrong_it_is_no_longer_proven(mill: Mill) -> None:
    """# SAFETY: Y galt nach „Andersherum“ weiter als nachgewiesen, und die Referenzfahrt fuhr in
    den Endschalter am falschen Ende (B-404)."""
    mill.done_before("probes")
    mill.drive("y")
    mill.begin("direction", "direction.y")
    mill.drive("y", 1.0)
    mill.answer("direction.y", "reversed")

    assert mill.state("direction.y") == "open" and mill.pages["direction"] == "open"
    assert _refusal(lambda: mill.commissioning.require_for_homing(("y",)))[0]
    mill.commissioning.require_for_homing(("x", "z"))


# ---- Maßstab -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lead_in", "begins"),
    [
        ((), False),
        ((1.0,), False),
        ((0.1, 0.1), False),
        ((1.0, 1.0), True),
        ((-1.0, -1.0), True),
        ((1.0, 1.0, -1.0), False),
        ((-1.0, 1.0, 1.0), True),
    ],
)
def test_a_scale_needs_the_play_out_first(
    mill: Mill, lead_in: tuple[float, ...], begins: bool
) -> None:
    """# SAFETY: Mit 0,4 mm Spiel und zwei Schritten zu 0,1 mm davor kam ein Maßstab heraus, der 2 %
    falsch war, und mit ihm gemessen galt er als nachgewiesen (B-419)."""
    _at_axes(mill, "scale")
    mill.drive("x", *lead_in)
    if not begins:
        reason, message = _refusal(lambda: mill.begin("scale", "scale.x"))
        assert reason == "not_available" and "zuerst 2 mm" in message
        return

    mill.begin("scale", "scale.x")
    assert (_step(mill), (mill.running or {})["moved_mm"]) == ("drive", 0.0)


def test_after_the_setup_mode_the_play_is_back(mill: Mill) -> None:
    """# SAFETY: Inzwischen kann jemand woanders hingefahren sein, auch von Hand."""
    _at_axes(mill, "scale")
    mill.drive("x", 1.0, 1.0)
    mill.switch_off()
    mill.look()
    mill.drive("x")

    assert "zuerst 2 mm" in _refusal(lambda: mill.begin("scale", "scale.x"))[1]


@pytest.mark.parametrize(
    ("measured_mm", "is_right"),
    [(10.0, True), (10.049, True), (9.951, True), (10.05, False), (9.95, False)],
)
def test_half_a_percent_is_the_limit(mill: Mill, measured_mm: float, is_right: bool) -> None:
    _at_axes(mill, "scale")
    mill.drive("x", -1.0, -1.0)
    mill.begin("scale", "scale.x")
    mill.drive("x", *[-1.0] * 10)
    assert (mill.running or {})["moved_mm"] == -10.0

    mill.measure("scale.x", measured_mm)

    assert (mill.state("scale.x") == "proven") is is_right
    assert (mill.fixes == {}) is is_right


@pytest.mark.parametrize(
    ("measured_mm", "steps", "says"),
    [
        (9.5, 842.105, "842,105 statt 800"),
        (10.4, 769.231, "769,231 statt 800"),
        (20.0, 400.0, "2-mal so weit wie verlangt"),
        (2.5, 3200.0, "nur ein Viertel"),
    ],
)
def test_the_right_steps_per_millimetre_are_calculated(
    mill: Mill, measured_mm: float, steps: float, says: str
) -> None:
    """Fährt sie zu kurz, braucht sie mehr Schritte je mm, und danach stimmt es."""
    _at_axes(mill, "scale")
    mill.drive("x", 1.0, 1.0)
    mill.begin("scale", "scale.x")
    mill.drive("x", *[1.0] * 10)
    mill.measure("scale.x", measured_mm)

    assert mill.fixes == {"axes.x.drive.steps_per_mm": steps}
    (fix,) = mill.commissioning.document()["corrections"]  # type: ignore[misc]
    assert says in fix["text"]
    # Mit 800 Schritten je mm fuhr sie ``measured_mm`` weit, mit den neuen also genau 10 mm.
    assert measured_mm / 800.0 * steps == pytest.approx(10.0, rel=1e-5)


def test_a_scale_over_a_short_way_or_back_and_forth_counts_nothing(mill: Mill) -> None:
    """# SAFETY: Sonst misst man das Spiel mit, und jeder Weg wäre um so viel falsch."""
    _at_axes(mill, "scale")
    mill.drive("x", 1.0, 1.0)
    mill.begin("scale", "scale.x")
    mill.drive("x", 1.0, 1.0, 1.0, 1.0)
    reason, message = _refusal(lambda: mill.measure("scale.x", 4.0))
    assert reason == "not_available" and "mindestens 5 mm" in message

    mill.drive("x", 1.0, 1.0, -1.0, 1.0, 1.0)
    assert _step(mill) == "drive" and "noch einmal beginnen" in mill.hint()
    assert _refusal(lambda: mill.measure("scale.x", 7.0))[0] == "not_available"
    # Neu begonnen zählt es wieder.
    mill.begin("scale", "scale.x")
    mill.drive("x", *[1.0] * 5)
    mill.measure("scale.x", 5.0)
    assert mill.state("scale.x") == "proven"


def test_a_way_against_the_lead_in_measures_the_play(mill: Mill) -> None:
    """# SAFETY: Der Weg zurück beginnt mit dem Spiel, auch wenn er danach lang genug ist."""
    _at_axes(mill, "scale")
    mill.drive("x", 1.0, 1.0)
    mill.begin("scale", "scale.x")
    mill.drive("x", *[-1.0] * 8)

    assert _step(mill) == "drive"
    assert _refusal(lambda: mill.measure("scale.x", 8.0))[0] == "not_available"


def test_leaving_the_setup_mode_ends_the_measurement(mill: Mill) -> None:
    """# SAFETY: Dazwischen kann jemand hin und her gefahren sein, und die Messuhr mit (B-419)."""
    _at_axes(mill, "scale")
    mill.drive("x", 1.0, 1.0)
    mill.begin("scale", "scale.x")
    mill.drive("x", *[1.0] * 6)
    assert _step(mill) == "measure"

    mill.activity, mill.moved = "idle", None
    mill.look()

    assert _step(mill) == "drive" and "zwischendurch aus" in mill.hint()
    assert _refusal(lambda: mill.measure("scale.x", 6.0))[0] == "not_available"
    mill.drive("x", *[1.0] * 6)
    assert _refusal(lambda: mill.measure("scale.x", 12.0))[0] == "not_available"


@pytest.mark.parametrize(
    ("page", "proof", "step"),
    [
        ("homing", "stop.x.min", "drive"),
        ("homing", "reference.x", "home"),
        ("direction", "direction.x", "drive"),
        ("scale", "scale.x", "drive"),
    ],
)
def test_with_the_power_off_switching_on_comes_first(
    mill: Mill, page: str, proof: str, step: str
) -> None:
    """Nach dem Halt am Endschalter ist die Maschine aus. Verlangt war trotzdem gleich die nächste
    Fahrt, und die Taste dafür war grau."""
    mill.done_before(page)
    mill.drive("x", 1.0, 1.0)
    mill.begin(page, proof)
    assert _step(mill) == step

    mill.switch_off()
    mill.look()
    assert _step(mill) == "switch_on"
    mill.activity = "idle"
    mill.look()
    assert _step(mill) == step


# ---- Auf die Schalter ----------------------------------------------------------------------------


def test_every_axis_goes_to_her_ends_before_any_of_them_searches(mill: Mill) -> None:
    """# SAFETY: Z zuerst und zuletzt nach oben, damit danach nichts mehr hängt (B-409)."""
    order = [
        str(one["id"])
        for one in mill.commissioning.document()["proofs"]  # type: ignore[attr-defined]
        if one["page"] == "homing"
    ]
    assert order == [
        *("stop.z.min", "stop.z.home", "stop.z.max"),
        *("stop.x.max", "stop.x.home", "stop.x.min"),
        *("stop.y.max", "stop.y.home", "stop.y.min"),
        *("reference.z", "reference.x", "reference.y"),
    ]


@pytest.mark.parametrize("sequence", [None, 1])
def test_z_goes_first_even_without_a_switch_for_it(tmp_path: Path, sequence: int | None) -> None:
    """# SAFETY: Ohne Referenzschalter kam Z zuletzt dran, und X und Y fuhren an ihre Enden, während
    das Werkzeug noch unten hing (B-449). Ebenso, wenn sie laut Profil später sucht."""
    changes: dict[str, object] = (
        {"axes__z__homing": {"method": "manual", "at_mm": 0}, "axes__z__switches__home": None}
        if sequence is None
        else {"axes__z__homing__sequence": sequence, "axes__x__homing__sequence": 0}
    )
    mill = Mill.with_card(tmp_path, **changes)
    order = [
        str(one["id"])
        for one in mill.commissioning.document()["proofs"]  # type: ignore[attr-defined]
        if one["page"] == "homing"
    ]

    assert [name.split(".")[1] for name in order[:2]] == ["z", "z"]
    assert order.index("reference.z") == min(order.index(f"reference.{axis}") for axis in "xyz")


def test_one_switch_for_both_is_driven_onto_once(tmp_path: Path) -> None:
    """Hängt der Referenzschalter am Endschalter, zeigt der schon, wo er sitzt."""
    mill = Mill.with_card(tmp_path, axes__x__switches__home=closed(1))

    ids = {str(one["id"]) for one in mill.commissioning.document()["proofs"]}  # type: ignore[attr-defined]
    assert {"stop.x.min", "stop.x.max"} <= ids and "stop.x.home" not in ids


def test_she_goes_onto_each_switch_and_the_machine_goes_off(mill: Mill) -> None:
    """# SAFETY: Gezeigt, nicht angenommen, und niemand braucht dafür eine Hand am Schalter."""
    mill.done_before("homing")
    mill.begin("homing", "stop.x.min")
    assert _step(mill) == "switch_on"

    mill.drive("x", -1.0, -1.0)
    assert (_step(mill), (mill.running or {})["tripped"]) == ("drive", False)
    mill.drive_onto("x", -1.0, "x-min")

    assert mill.state("stop.x.min") == "proven"
    assert mill.result("stop.x.min") == (
        "Angefahren. Er hat sich gemeldet, und die Maschine ging aus."
    )
    # Die Maschine ist aus, und der nächste Punkt kommt von selbst.
    assert ((mill.running or {})["proof"], _step(mill)) == ("stop.z.min", "switch_on")


def test_no_other_order_flashes_up_while_it_shows_who_reported(mill: Mill) -> None:
    """Die Maschine geht aus, und erst beim nächsten Blick steht fest, wer es war. Dazwischen stand
    0,1 s lang da, die Achse sei neu vor den Schalter zu stellen."""
    mill.done_before("homing")
    mill.drive("x", 1.0)
    mill.begin("homing", "stop.x.max")
    mill.moving = "x"
    mill._go("x", 0.5)
    mill.look(1)
    assert _step(mill) == "drive"

    mill._go("x", 0.1)
    mill.switch_off()
    steps = []
    for reports in ((), ("x-min",), (), (), ()):  # Auch wenn er sich erst danach meldet.
        mill.pressed |= set(reports)
        mill.look(1)
        steps.append(_step(mill))

    assert steps == ["drive", "drive", "drive", "drive", "answer"]


@pytest.mark.parametrize("step_mm", [-1.0, -0.1, -0.02])
def test_also_the_shortest_last_step_counts(mill: Mill, step_mm: float) -> None:
    """Der Schalter kann sich gleich am Anfang eines Schritts melden."""
    mill.done_before("homing")
    mill.drive("x", -1.0)
    mill.begin("homing", "stop.x.min")
    mill.look(20)
    mill.moving = "x"
    mill.place["x"] += step_mm / 2.0
    mill.pressed.add("x-min")
    mill.switch_off()
    mill.look(4)

    assert mill.state("stop.x.min") == "proven"


def test_the_reference_switch_lies_where_she_searches_it(mill: Mill) -> None:
    """# SAFETY: Sitzt er am anderen Ende, findet sie ihn nie und fährt in den Anschlag."""
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.home")
    mill.drive_onto("x", -1.0, "x-home", goes_off=False)

    assert mill.state("stop.x.home") == "proven"
    assert mill.result("stop.x.home") == "Angefahren. Er sitzt dort, wo die Achse ihn sucht."


def test_a_reference_switch_behind_the_limit_is_told(mill: Mill) -> None:
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.home")

    mill.drive_onto("x", -1.0, "x-min")

    assert mill.state("stop.x.home") == "open"
    assert "muss vor dem Endschalter kommen" in mill.hint()


def test_on_the_way_to_her_limit_she_passes_the_reference_switch(mill: Mill) -> None:
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.drive_onto("x", -1.0, "x-home", goes_off=False)
    assert ((mill.running or {})["hint"], mill.state("stop.x.min")) == (None, "open")

    mill.drive_onto("x", -1.0, "x-min")
    assert mill.state("stop.x.min") == "proven"


def _swapped_at_the_mill(mill: Mill, proof: str, step_mm: float, name: str) -> None:
    """Sie fährt, und es meldet sich der Schalter, der am anderen Ende sitzen sollte."""
    axis = name[0]
    mill.done_before("homing")
    mill.drive(axis)
    mill.begin("homing", proof)
    mill.drive_onto(axis, step_mm, name)
    assert mill.state(proof) == "open"
    assert (_step(mill), (mill.running or {})["moved_mm"]) == (
        "answer",
        pytest.approx(0.6 * step_mm),
    )
    assert "sollte am anderen Ende sitzen" in mill.hint()


@pytest.mark.parametrize(
    ("proof", "step_mm", "name"),
    [("stop.x.min", -1.0, "x-max"), ("stop.x.max", 1.0, "x-min"), ("stop.x.min", 1.0, "x-min")],
)
def test_a_switch_at_the_other_end_is_found(
    mill: Mill, proof: str, step_mm: float, name: str
) -> None:
    """# SAFETY: Auf der Seite „Schalter“ hat jemand die Enden verwechselt. „Vom Endschalter
    wegfahren“ fuhr danach 5 mm tiefer hinein (B-405)."""
    _swapped_at_the_mill(mill, proof, step_mm, name)
    for answer in ("this_switch", "did_not_move", "right_way"):
        assert _refusal(lambda answer=answer: mill.answer(proof, answer, terminal=1))[0]

    mill.answer(proof, "as_shown")

    assert mill.fixes == {"axes.x.switches.min.input": 2, "axes.x.switches.max.input": 1}
    assert mill.state(proof) == "open" and "x" in mill.commissioning.unproven_axes


def test_the_page_goes_on_with_what_the_swapped_ends_do_not_hold_up(mill: Mill) -> None:
    """Verlangt war danach die Referenzfahrt von X, und die lehnt der Service ab, solange ihre Enden
    nicht feststehen. Weiter ging es dort nicht."""
    mill.done_before("spindle")
    for axis in "xyz":
        del mill.proofs[f"reference.{axis}"]
    for end in ("max", "min"):
        del mill.proofs[f"stop.x.{end}"]
    mill.drive("x")
    mill.begin("homing")
    assert (mill.running or {})["proof"] == "stop.x.max"
    mill.drive_onto("x", 1.0, "x-min")

    mill.answer("stop.x.max", "as_shown")

    assert (mill.running or {})["proof"] == "reference.z"
    mill.activity, mill.homed["z"] = "idle", True
    mill.look()
    assert (mill.running or {})["proof"] == "reference.y"
    mill.homed["y"] = True
    mill.look()
    assert mill.running is None
    assert mill.waits == {"stop.x.min", "stop.x.max", "reference.x"}


def test_contact_and_reference_switch_go_with_the_ends(tmp_path: Path) -> None:
    """Der Referenzschalter von Z hängt am Endschalter oben. Ohne ihn wäre der Entwurf ungültig."""
    mill = Mill.with_card(
        tmp_path, axes__z__switches__min=opened(9), axes__z__switches__home=closed(10)
    )
    _swapped_at_the_mill(mill, "stop.z.max", 1.0, "z-min")
    mill.answer("stop.z.max", "as_shown")

    assert mill.fixes == {
        "axes.z.switches.min.input": 10,
        "axes.z.switches.min.contact": "normally_closed",
        "axes.z.switches.max.input": 9,
        "axes.z.switches.max.contact": "normally_open",
        "axes.z.switches.home.input": 9,
        "axes.z.switches.home.contact": "normally_open",
    }


def test_the_reference_switch_at_the_other_end_turns_the_search(mill: Mill) -> None:
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.home")
    mill.drive_onto("x", 1.0, "x-home", goes_off=False)
    assert _step(mill) == "answer"
    mill.answer("stop.x.home", "as_shown")

    assert mill.fixes == {"axes.x.homing.direction": "plus"}


def test_a_short_cam_reports_from_behind_as_well(mill: Mill) -> None:
    """# SAFETY: Sie stand schon zwischen ihm und ihrem Ende. Dann stimmt die Richtung, und er fährt
    noch einmal von der anderen Seite darauf."""
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.home")
    mill.drive_onto("x", 1.0, "x-home", goes_off=False)
    assert _step(mill) == "answer"
    mill.pressed.clear()
    mill.drive("x", 1.0, 1.0)

    mill.begin("homing", "stop.x.home")
    mill.drive_onto("x", -1.0, "x-home", goes_off=False)

    assert mill.state("stop.x.home") == "proven" and mill.fixes == {}


def test_a_single_switch_at_the_other_end_is_moved_by_hand(tmp_path: Path) -> None:
    """Für „dieser entfällt“ gibt es keine Berichtigung. Der Hinweis sagt, was einzutragen ist."""
    mill = Mill.with_card(tmp_path, axes__x__switches__max=None)
    _swapped_at_the_mill(mill, "stop.x.min", 1.0, "x-min")
    mill.answer("stop.x.min", "as_shown")

    assert mill.fixes == {} and mill.state("stop.x.min") == "open"
    assert "gehört sein Eingang zum Endschalter plus" in mill.hint()


def test_or_she_goes_the_wrong_way_after_all(mill: Mill) -> None:
    """# SAFETY: Zwei Antworten widersprechen sich. Es kann auch die zur Drehrichtung gewesen sein,
    und dann stimmt auf keiner Seite danach noch etwas."""
    _swapped_at_the_mill(mill, "stop.x.min", -1.0, "x-max")

    mill.answer("stop.x.min", "reversed")

    assert mill.fixes == {"axes.x.drive.reverse": True}
    assert mill.state("direction.x") == "open" and mill.running is None
    reason, message = _refusal(lambda: mill.begin("homing"))
    assert reason == "not_available" and "„Drehrichtung“" in message


def test_nobody_is_asked_without_a_contradiction(mill: Mill) -> None:
    """# SAFETY: Ohne Fahrt auf einen Schalter gibt es nichts zu tauschen."""
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.drive("x", -1.0)

    for answer in ("as_shown", "reversed"):
        assert _refusal(lambda answer=answer: mill.answer("stop.x.min", answer))[0]
    assert mill.fixes == {}


def test_the_other_end_is_not_the_one_asked_for(mill: Mill) -> None:
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.drive_onto("x", 1.0, "x-max")

    assert mill.state("stop.x.min") == mill.state("stop.x.max") == "open"
    assert "Das war Endschalter X plus. Verlangt ist das andere Ende." in mill.hint()
    assert _step(mill) == "switch_on"


def test_switches_on_one_line_are_told_apart_by_the_way(tmp_path: Path) -> None:
    """Beide hängen an einem Eingang. Welcher es war, zeigt nur, wohin sie fuhr."""
    mill = Mill.with_card(tmp_path, axes__x__switches__max=closed(1))
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.drive_onto("x", 1.0, "x-min")
    assert mill.state("stop.x.min") == "open"

    mill.pressed.clear()
    mill.look()
    mill.drive_onto("x", -1.0, "x-min")
    assert mill.state("stop.x.min") == "proven"


def test_both_ends_at_once_prove_neither(mill: Mill) -> None:
    """# SAFETY: So meldet sich ein Kabel, das abgerissen ist, und keine Achse an ihrem Ende."""
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.drive_onto("x", -1.0, "x-min", "x-max")

    assert mill.state("stop.x.min") == "open"
    assert "Zugleich haben sich beide Endschalter gemeldet." in mill.hint()


def test_a_hand_at_the_switch_proves_nothing(mill: Mill) -> None:
    """# SAFETY: Nur die Achse selbst zeigt, an welchem Ende er sitzt. Nach einem Schritt, der schon
    zu Ende ist, griff jemand hin, und das zählte."""
    mill.done_before("homing")
    mill.begin("homing", "stop.x.min")
    mill.drive("x", -1.0)
    mill.look(5)
    mill.pressed.add("x-min")
    mill.switch_off()
    mill.look(5)

    assert mill.state("stop.x.min") == "open"
    assert "die Achse fuhr gerade nicht" in mill.hint()


@pytest.mark.parametrize("other", ["y", "z"])
def test_another_axis_on_her_way_proves_nothing(mill: Mill, other: str) -> None:
    """# SAFETY: Endschalter X galt als nachgewiesen, während nur Z fuhr (B-421)."""
    mill.done_before("homing")
    mill.drive(other)
    mill.begin("homing", "stop.x.min")

    mill.drive_onto(other, -1.0, "x-min")

    assert mill.state("stop.x.min") == "open"


def test_standing_on_it_already_she_has_to_leave_first(mill: Mill) -> None:
    mill.done_before("homing")
    mill.pressed.add("x-min")
    mill.begin("homing", "stop.x.min")
    assert "Vom Endschalter wegfahren" in mill.hint()
    mill.look(5)
    assert mill.state("stop.x.min") == "open"

    mill.pressed.clear()
    mill.look()
    assert (mill.running or {})["hint"] is None, "Jetzt steht sie nicht mehr darauf."
    mill.drive("x", 1.0)
    mill.drive_onto("x", -1.0, "x-min")
    assert mill.state("stop.x.min") == "proven"


def test_with_a_reference_she_never_reaches_the_switch(mill: Mill) -> None:
    """„Noch einmal“ an einer fertigen Maschine endete an „Hier endet der Verfahrweg“, und wie es
    weitergeht, stand nirgends."""
    mill.done_before("probes")
    mill.activity, mill.homed["x"] = "idle", True
    mill.begin("homing", "stop.x.min")
    assert _step(mill) == "switch_on" and "hat noch ihre Referenz" in mill.hint()

    mill.switch_off()
    mill.homed["x"] = False
    mill.look()
    assert (_step(mill), (mill.running or {})["hint"]) == ("switch_on", None)
    mill.drive("x")
    assert _step(mill) == "drive"
    mill.drive_onto("x", -1.0, "x-min")
    assert mill.state("stop.x.min") == "proven"


def test_a_machine_that_stays_on_is_told_loudly(mill: Mill) -> None:
    """# SAFETY: Genau darum geht es hier."""
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.drive_onto("x", -1.0, "x-min", goes_off=False)
    mill.look(25)

    assert mill.state("stop.x.min") == "open"
    assert "die Maschine ging nicht aus" in mill.hint()


@pytest.mark.parametrize("by", ["the E-stop", "the key"])
@pytest.mark.parametrize("after", [1, 3, 15])
def test_only_by_herself_the_machine_goes_off_at_a_switch(mill: Mill, after: int, by: str) -> None:
    """# SAFETY: Sie blieb an, und der Bildschirm verlangte „sofort Not-Aus“. Wer das tat, hatte
    damit nachgewiesen, was gerade nicht ging (B-434). Auf „Maschine ausschalten“ ist niemand so
    schnell."""
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.drive("x", -1.0)
    mill.moving = "x"
    mill._go("x", -0.5)
    mill.look(1)
    mill.pressed.add("x-min")
    for _ in range(after):
        mill._go("x", -0.05)
        mill.look(1)
    mill.switch_off()
    if by == "the E-stop":
        mill.pressed.add("estop")
        mill.activity = "estop"
    mill.look(10)

    if by == "the key" and after < 15:
        return  # So früh war es der Endschalter.
    assert mill.state("stop.x.min") == "open"
    wanted = "Der Not-Aus kam dazwischen." if after < 15 else "die Maschine ging nicht aus"
    assert wanted in mill.hint()


@pytest.mark.parametrize("late", [0, 1, 2])
@pytest.mark.parametrize("has_one_input", [False, True])
def test_the_estop_may_take_the_power_from_the_switch(
    tmp_path: Path, has_one_input: bool, late: int
) -> None:
    """# SAFETY: X fuhr gerade mitten in ihrem Weg, und mit dem Strom fiel ihr Endschalter ab. Hat
    sie nur einen oder beide an einem Eingang, galt ihr Ende als nachgewiesen (B-434)."""
    mill = Mill.with_card(tmp_path, axes__x__switches__max=closed(1) if has_one_input else None)
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.moving = "x"
    mill._go("x", -0.5)
    mill.look(1)

    mill.pressed.add("x-min")
    mill._go("x", -0.1)
    mill.switch_off()
    mill.look(late)  # Die Rückmeldung kommt manchmal erst danach an.
    mill.pressed.add("estop")
    mill.activity = "estop"
    mill.look(10)

    assert mill.state("stop.x.min") == "open"
    assert "Der Not-Aus kam dazwischen." in mill.hint()


def test_the_estop_proves_no_reference_switch(mill: Mill) -> None:
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.home")
    mill.drive_onto("x", -1.0, "x-home", "estop")

    assert mill.state("stop.x.home") == "open"
    assert "Der Not-Aus kam dazwischen." in mill.hint()


def test_a_failure_of_the_control_proves_no_switch(mill: Mill) -> None:
    """# SAFETY: Ohne Karte stehen im Status nur Platzhalter: jede Achse bei null und nirgends
    Strom. Das sah aus wie ein Sprung auf den Referenzschalter (B-437)."""
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.home")
    mill.drive("x", 1.0, 1.0)

    mill.link, mill.lost_card = "failed", True
    mill.current.update(dict.fromkeys(range(32), False))
    mill.place["x"] = 0.0
    mill.switch_off()
    mill.look(5)

    assert mill.state("stop.x.home") == "open" and mill.running is None


def test_a_short_twitch_is_not_an_end(mill: Mill) -> None:
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.min")
    mill.moving = "x"
    mill._go("x", -0.5)
    mill.look(1)
    mill.pressed.add("x-min")
    mill._go("x", -0.1)
    mill.switch_off()
    mill.look(1)
    mill.pressed.clear()
    mill.look(4)

    assert mill.state("stop.x.min") == "open" and "nur kurz gemeldet" in mill.hint()


# ---- Referenz ------------------------------------------------------------------------------------


def test_only_a_new_reference_counts(mill: Mill) -> None:
    """# SAFETY: Was von vorher gilt, sagt nichts darüber, ob sie ihren Schalter findet."""
    mill.done_before("homing")
    mill.activity, mill.homed["x"] = "idle", True
    mill.begin("homing", "reference.x")
    mill.look(5)
    assert mill.state("reference.x") == "open"
    assert "schon referenziert" in mill.hint()

    mill.activity, mill.homed["x"] = "homing", False
    mill.look()
    mill.homed["x"] = True
    mill.look()
    assert mill.state("reference.x") == "open", "Sie fährt noch von ihrem Schalter weg."
    mill.activity = "idle"
    mill.look()
    assert mill.state("reference.x") == "proven"


def test_a_switch_that_stays_tripped_after_homing_is_told(mill: Mill) -> None:
    """Die nächste Referenzfahrt begänne sonst in die falsche Richtung."""
    mill.done_before("homing")
    mill.activity = "homing"
    mill.begin("homing", "reference.x")
    mill.pressed.add("x-home")
    mill.activity, mill.homed["x"] = "idle", True
    mill.look()

    assert mill.state("reference.x") == "open"
    assert "„Danach weg vom Schalter“" in mill.hint()


def test_a_mark_is_set_by_hand(tmp_path: Path) -> None:
    by_hand = {"method": "manual", "at_mm": 0}
    mill = Mill.with_card(tmp_path, axes__x__homing=by_hand, axes__x__switches__home=None)
    mill.done_before("homing")
    mill.activity = "idle"
    mill.begin("homing", "reference.x")
    mill.homed["x"] = True
    mill.look()

    assert mill.result("reference.x") == "An der Marke gesetzt."


# ---- Spindel -------------------------------------------------------------------------------------


def _run_the_spindle(mill: Mill, direction: str = "cw", *, reaches: bool = True) -> None:
    mill.turns = direction
    mill.look(5)
    if reaches:
        mill.pressed.add("at-speed")
    mill.look(5)
    mill.turns = "stopped"
    mill.look()
    mill.pressed.discard("at-speed")
    mill.look()


def test_the_spindle_ran_reached_her_speed_and_somebody_saw_which_way(mill: Mill) -> None:
    mill.done_before("spindle")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.cw")
    assert _step(mill) == "run"
    assert _refusal(lambda: mill.answer("spindle.cw", "right_way"))[0] == "not_available"

    _run_the_spindle(mill, "ccw")
    assert _step(mill) == "run", "Das war die andere Richtung."
    _run_the_spindle(mill)
    assert _step(mill) == "answer"
    mill.answer("spindle.cw", "did_not_turn")
    assert "Freigabe und Sollwert" in mill.hint()
    assert _refusal(lambda: mill.answer("spindle.cw", "right_way"))[0] == "not_available"
    _run_the_spindle(mill)
    mill.answer("spindle.cw", "right_way")

    assert mill.state("spindle.cw") == "proven"
    assert mill.result("spindle.cw") == "Richtig herum. Drehzahl erreicht nach 0,5 s."


def test_whoever_turns_her_round_takes_the_power_away_first(mill: Mill) -> None:
    """# SAFETY: In einem Umrichter steht noch minutenlang Spannung, und „zwei Motorphasen tauschen“
    stand da ohne ein Wort davon (B-414). Dreht sie danach andersherum, gilt das auch für links."""
    mill.done_before("probes")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.cw")
    _run_the_spindle(mill)
    mill.answer("spindle.cw", "wrong_way")

    for wanted in ("im Umrichter die Drehrichtung umkehren", "vom Netz trennen", "Entladezeit"):
        assert wanted in mill.hint()
    assert mill.state("spindle.cw") == mill.state("spindle.ccw") == "open"


@pytest.mark.parametrize("is_right_proven", [True, False])
def test_the_motor_cables_stay_if_right_is_right(mill: Mill, is_right_proven: bool) -> None:
    """# SAFETY: Wer sie dann tauscht, dem läuft M3 links herum, und nachgewiesen wäre rechts
    (B-420)."""
    mill.done_before("probes")
    if not is_right_proven:
        del mill.proofs["spindle.cw"]
        mill.skip("spindle.cw")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.ccw")
    _run_the_spindle(mill, "ccw")
    mill.answer("spindle.ccw", "wrong_way")

    assert ("an den Motorkabeln nichts ändern" in mill.hint()) is is_right_proven
    assert ("zwei Motorphasen" in mill.hint()) is not is_right_proven
    assert mill.state("spindle.cw") == ("proven" if is_right_proven else "skipped")


def test_a_fast_drive_reports_her_speed_before_the_next_look(mill: Mill) -> None:
    """Zwischen zwei Blicken schaltet LinuxCNC die Spindel ein, und der Umrichter meldet sich schon.
    Das hieß dann, es habe vorher angestanden, und der Nachweis ging nie weiter."""
    mill.done_before("spindle")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.cw")
    mill.turns = "cw"
    mill.pressed.add("at-speed")
    mill.look(3)
    mill.turns = "stopped"
    mill.pressed.discard("at-speed")
    mill.look()

    assert (_step(mill), (mill.running or {})["hint"]) == ("answer", None)
    mill.answer("spindle.cw", "right_way")
    assert mill.result("spindle.cw") == "Richtig herum. Drehzahl erreicht nach 0,1 s."


@pytest.mark.parametrize(
    ("fault", "says"),
    [
        ("never", "kam nicht"),
        ("before", "stand schon an, bevor die Spindel lief"),
        ("stays", "steht noch an, obwohl die Spindel aus ist"),
    ],
)
def test_a_speed_that_does_not_come_and_go_proves_nothing(
    mill: Mill, fault: str, says: str
) -> None:
    """# SAFETY: Der Vorschub wartet auf dieses Signal."""
    mill.done_before("spindle")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.cw")
    if fault == "stays":
        mill.turns = "cw"
        mill.look(3)
        mill.pressed.add("at-speed")
        mill.look(3)
        mill.turns = "stopped"
        mill.look(60)
    else:
        if fault == "before":
            mill.pressed.add("at-speed")
            mill.look()
        _run_the_spindle(mill, reaches=False)
        mill.pressed.discard("at-speed")
        mill.look()

    assert _step(mill) == "run"
    assert f"„Drehzahl erreicht“ {says}" in mill.hint()
    assert _refusal(lambda: mill.answer("spindle.cw", "right_way"))[0] == "not_available"


def test_without_the_signal_it_is_enough_to_look(tmp_path: Path) -> None:
    mill = Mill.with_card(tmp_path, spindle__at_speed=None)
    mill.done_before("spindle")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.cw")
    _run_the_spindle(mill, reaches=False)
    mill.answer("spindle.cw", "right_way")

    assert mill.result("spindle.cw") == "Richtig herum."
