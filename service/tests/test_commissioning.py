"""Inbetriebnahme: Was zählt als Nachweis, und was nicht? (ADR-0042)"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import pytest

from config.profile import load_profile
from core.commissioning.items import PAGES, items_of
from core.commissioning.proof import Proof
from core.commissioning.record import BEFORE_POWER, BEFORE_SETUP
from core.errors import CommandRejectedError
from tests.commissioning_bench import Mill
from tests.mesa_profiles import BOARDS, closed, load, opened, probe, toolsetter

SWITCHES = ("min", "max", "home")


@pytest.fixture
def mill(tmp_path: Path) -> Mill:
    return Mill.with_card(tmp_path)


def _refusal(call: Callable[[], object]) -> tuple[str, str]:
    with pytest.raises(CommandRejectedError) as refused:
        call()
    return refused.value.reason, str(refused.value.message)


# ---- Was nachzuweisen ist ------------------------------------------------------------------------


@pytest.mark.parametrize("board", BOARDS)
def test_everything_the_profile_names_has_to_be_shown(tmp_path: Path, board: str) -> None:
    """Auch an der kleinsten Karte, wo sich mehrere einen Eingang teilen."""
    profile = load(tmp_path, board)
    ids = {item.id for item in items_of(profile)}

    for axis in "xyz":
        assert {f"switch.{axis}.{side}" for side in SWITCHES} <= ids
        assert {f"fault.{axis}", f"drive.{axis}", f"direction.{axis}", f"scale.{axis}"} <= ids
        assert {f"stop.{axis}", f"reference.{axis}"} <= ids
    assert {"card", "cable", "estop", "rest.z", "fault.spindle"} <= ids
    assert {"spindle.cw", "spindle.ccw"} <= ids
    # Jeder Draht an einem Öffner, aber nicht der des Not-Aus: Den prüft seine eigene Seite.
    wires = {item.terminals[0] for item in items_of(profile) if item.id.startswith("wire.")}
    at_speed = profile.spindle.at_speed
    assert at_speed is not None and at_speed.input not in wires and 0 not in wires
    assert len(wires) == {"7i76e": 13, "7i95": 13, "7i96s": 7}[board]


def test_what_is_not_there_is_not_asked_for(tmp_path: Path) -> None:
    profile = load(
        tmp_path,
        axes__x__switches={},
        axes__x__homing={"method": "manual", "at_mm": 0},
        axes__x__drive__fault=None,
        axes__y__switches__max=opened(6),
        spindle__at_speed=None,
        spindle__fault=None,
        spindle__reverse=None,
    )
    ids = {item.id for item in items_of(profile)}

    assert not {name for name in ids if name.startswith("switch.x.")}
    assert not {"stop.x", "fault.x", "fault.spindle", "spindle.ccw"} & ids
    assert "reference.x" in ids, "Auch von Hand braucht sie eine."
    assert "switch.y.max" in ids and "wire.6" not in ids, "Ein Schließer merkt es nicht."


def test_the_simulator_only_has_what_one_can_practise(repository_root: Path) -> None:
    mill = Mill(load_profile(repository_root / "profiles/sim.toml"))

    absent = {page for page, state in mill.pages.items() if state == "absent"}
    assert absent == {"card", "estop", "switches", "drives", "probes"}
    assert mill.commissioning.is_required is False
    assert mill.commissioning.directions_unproven == ()
    assert mill.commissioning.missing_for_programs == ()
    mill.commissioning.require(BEFORE_SETUP, "Der Einrichtbetrieb")
    mill.commissioning.require_directions(("x", "y", "z"))


# ---- Die Reihenfolge -----------------------------------------------------------------------------


def test_a_page_opens_only_after_all_before_it(mill: Mill) -> None:
    """# SAFETY: Nichts fährt, bevor Not-Aus und Schalter sich gezeigt haben."""
    assert mill.commissioning.summary()["next"] == "card"
    for page in PAGES[1:-1]:
        reason, message = _refusal(lambda page=page: mill.begin(page))
        assert (reason, message) == ("not_available", "Zuerst kommt die Seite „Karte“.")

    for page in PAGES[:-1]:
        mill.done_before(page)
        mill.activity = "off"
        if page != "scale":  # Dafür muss die Achse schon gefahren sein.
            mill.begin(page)
            assert mill.running is not None


def test_what_goes_only_with_proofs(mill: Mill) -> None:
    """# SAFETY: Eingeschaltet wird erst, wenn Not-Aus und Schalter wirken."""
    commissioning = mill.commissioning

    reason, message = _refusal(lambda: commissioning.require(BEFORE_POWER, "Einschalten"))
    assert reason == "not_available"
    assert message.startswith("Einschalten geht erst, wenn die Inbetriebnahme so weit ist.")
    assert "Karte, Not-Aus und Schalter" in message

    mill.done_before("drives")
    commissioning.require(BEFORE_POWER, "Einschalten")
    _, message = _refusal(lambda: commissioning.require(BEFORE_SETUP, "Der Einrichtbetrieb"))
    assert "Es fehlt: Antriebe." in message

    mill.done_before("direction")
    commissioning.require(BEFORE_SETUP, "Der Einrichtbetrieb")
    assert commissioning.directions_unproven == ("x", "y", "z")
    reason, message = _refusal(lambda: commissioning.require_directions(("x", "y")))
    assert reason == "not_available" and "X und Y" in message
    assert commissioning.missing_for_programs == (
        "Drehrichtung",
        "Maßstab",
        "Referenzfahrt",
        "Spindel",
    )

    mill.done_before("probes")
    commissioning.require_directions(("x", "y", "z"))
    assert commissioning.missing_for_programs == ()


def test_an_axis_that_stays_where_she_is_needs_no_direction(tmp_path: Path) -> None:
    """Von Hand referenziert fährt sie nicht."""
    by_hand = {"method": "manual", "at_mm": 0}
    mill = Mill.with_card(tmp_path, axes__x__homing=by_hand, axes__x__switches__home=None)
    mill.done_before("direction")

    mill.commissioning.require_directions(("x",))
    assert _refusal(lambda: mill.commissioning.require_directions(("x", "z")))[0]


def test_hands_in_the_machine_need_it_switched_off(mill: Mill) -> None:
    """# SAFETY: Auf diesen Seiten zieht jemand Drähte ab und drückt Schalter."""
    for page in ("card", "estop", "switches"):
        mill.done_before(page)
        mill.activity = "idle"
        assert _refusal(lambda page=page: mill.begin(page))[0] == "busy"

    mill.activity = "off"
    mill.begin("switches")
    mill.activity = "idle"
    mill.look()
    assert mill.running is None, "Jemand hat eingeschaltet."


# ---- Karte und Not-Aus ---------------------------------------------------------------------------


def test_the_control_finds_its_card_by_itself(mill: Mill) -> None:
    """Der Treiber findet nur die Klemmen der Karte aus dem Profil."""
    assert mill.state("card") == "proven"
    assert mill.proofs["card"].by is None

    waiting = Mill.__new__(Mill)
    waiting.__init__(mill.profile)  # type: ignore[misc]
    waiting.proofs.clear()
    waiting.link = "starting"
    waiting.look()
    assert waiting.state("card") == "open"


def test_the_cable_is_proven_by_the_failure(mill: Mill) -> None:
    mill.begin("card")
    assert (mill.running or {})["step"] == "unplug"
    mill.look(5)
    assert mill.state("cable") == "open"

    mill.link, mill.lost_card = "failed", True
    mill.look()

    assert mill.state("cable") == "proven" and mill.pages["card"] == "done"
    assert mill.running is None


def test_another_failure_proves_nothing_about_the_cable(mill: Mill) -> None:
    mill.begin("card")
    mill.link = "failed"
    mill.look(5)

    assert mill.state("cable") == "open"


def test_the_estop_needs_all_four_changes(mill: Mill) -> None:
    """# SAFETY: Ein Taster, der nur einmal wirkt, oder ein Draht, der nichts auslöst, zählt
    nicht."""
    mill.done_before("estop")
    mill.begin("estop")
    steps = []
    for change in (mill.pressed.add, mill.pressed.discard):
        steps.append((mill.running or {})["step"])
        change("estop")
        mill.look()
    for change_wire in (mill.broken.add, mill.broken.discard):
        steps.append((mill.running or {})["step"])
        assert mill.state("estop") == "open"
        change_wire(0)
        mill.look()

    assert steps == ["trip", "clear", "pull_wire", "reconnect"]
    assert mill.state("estop") == "proven" and mill.pages["estop"] == "done"
    assert mill.proofs["estop"].by == "CB"


def test_an_open_chain_has_to_close_first(mill: Mill) -> None:
    mill.done_before("estop")
    mill.pressed.add("estop")
    mill.begin("estop")
    assert (mill.running or {})["step"] == "clear"
    assert "entriegeln" in (mill.running or {})["hint"]

    mill.pressed.discard("estop")
    mill.look()
    assert ((mill.running or {})["step"], (mill.running or {})["hint"]) == ("trip", None)


def test_an_estop_at_another_terminal_is_found(mill: Mill) -> None:
    mill.done_before("estop")
    mill.current[20] = True
    mill.begin("estop")

    mill.current[20] = False
    mill.look()

    assert (mill.running or {})["other_terminal"] == 20
    mill.answer("estop", "this_switch")
    assert mill.fixes == {"safety.estop_feedback.input": 20}
    assert mill.state("estop") == "open"
    assert (mill.running or {})["step"] == "clear"
    mill.current[20] = True
    mill.look()
    assert mill.running is None


# ---- Schalter ------------------------------------------------------------------------------------


def _at_switches(mill: Mill) -> Mill:
    mill.done_before("switches")
    mill.begin("switches")
    return mill


def test_every_switch_one_after_the_other(mill: Mill) -> None:
    """Der Bildschirm nennt den nächsten von selbst, und jeder bekommt Name und Zeit."""
    _at_switches(mill)
    order = []
    while (running := mill.running) is not None and running["proof"] is not None:
        order.append(running["proof"])
        kind, place, *side = running["proof"].split(".")
        name = f"{place}-{side[0]}" if side else f"{place}-fault"
        assert (running["step"], running["tripped"]) == ("trip", False)
        mill.press(name)
        assert mill.state(f"{kind}.{'.'.join([place, *side])}") == "proven"

    assert order[:4] == ["switch.x.min", "switch.x.max", "switch.x.home", "fault.x"]
    assert order[-1] == "fault.spindle" and len(order) == 13
    assert mill.result("switch.x.max") == "Eingang 2 hat sich gemeldet und ist wieder frei."
    # Danach kommen die Drähte, alle zugleich.
    assert (mill.running or {})["step"] == "pull_wires"
    assert (mill.running or {})["proof"] is None


def test_a_signal_has_to_last(mill: Mill) -> None:
    """Ein Zucken auf der Leitung ist kein gedrückter Schalter."""
    _at_switches(mill)

    for _ in range(3):
        mill.pressed.add("x-min")
        mill.look(1)
        mill.pressed.discard("x-min")
        mill.look(1)

    assert mill.state("switch.x.min") == "open"
    assert (mill.running or {})["step"] == "trip"


def test_a_switch_held_too_long_does_not_count_as_the_next_one(tmp_path: Path) -> None:
    """# SAFETY: Referenzschalter und Störungsmeldung sind vertauscht. Wer den Schalter noch hielt,
    während er „Das war er“ drückte, hatte damit schon die Störungsmeldung nachgewiesen."""
    swapped = {"axes.y.switches.home.input": 8, "axes.y.drive.fault.input": 7}
    mill = Mill.with_card(tmp_path, **{name.replace(".", "__"): n for name, n in swapped.items()})
    _at_switches(mill)
    for name in ("x-min", "x-max", "x-home", "x-fault", "y-min", "y-max"):
        mill.press(name)
    assert (mill.running or {})["proof"] == "switch.y.home"

    # An der Maschine hängt er an 7.
    mill.pressed.add("y-fault")
    mill.look()
    assert (mill.running or {})["other_terminal"] == 7
    mill.answer("switch.y.home", "this_switch")

    assert mill.fixes == {"axes.y.switches.home.input": 7}
    running = mill.running or {}
    assert (running["proof"], running["step"], running["tripped"]) == (
        "switch.y.home",
        "clear",
        True,
    )
    assert running["other_terminal"] is None
    mill.pressed.discard("y-fault")
    mill.look()
    running = mill.running or {}
    assert (running["proof"], running["step"]) == ("fault.y", "trip")
    assert mill.state("fault.y") == "open"


def test_another_switch_does_not_count(mill: Mill) -> None:
    """# SAFETY: Vertauschte Endschalter fielen sonst erst auf, wenn einer nicht hält."""
    _at_switches(mill)

    mill.press("x-max")

    running = mill.running or {}
    assert (running["proof"], running["step"]) == ("switch.x.min", "trip")
    assert running["other_terminal"] == 2
    assert mill.state("switch.x.min") == mill.state("switch.x.max") == "open"
    # Es war der falsche. Mit dem richtigen geht es weiter.
    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven"
    assert (mill.running or {})["other_terminal"] is None


def test_swapped_switches_become_a_correction(mill: Mill) -> None:
    """Der Bediener sagt: Ich habe wirklich den linken gedrückt. Danach kommt der nächste."""
    _at_switches(mill)

    mill.press("x-max")
    mill.answer("switch.x.min", "this_switch")
    assert (mill.running or {})["proof"] == "switch.x.max"
    mill.press("x-min")
    mill.answer("switch.x.max", "this_switch")

    assert mill.fixes == {"axes.x.switches.min.input": 2, "axes.x.switches.max.input": 1}
    assert mill.state("switch.x.min") == mill.state("switch.x.max") == "open"
    assert mill.pages["switches"] == "open"


@pytest.mark.parametrize(("at_rest", "contact"), [(True, None), (False, "normally_open")])
def test_a_switch_at_a_free_terminal_is_found(mill: Mill, at_rest: bool, contact: str) -> None:
    """Was für ein Kontakt es ist, zeigt der Strom in Ruhe."""
    mill.current[24] = at_rest
    _at_switches(mill)

    mill.current[24] = not at_rest
    mill.look()
    assert (mill.running or {})["other_terminal"] == 24
    mill.answer("switch.x.min", "this_switch")

    wanted: dict[str, object] = {"axes.x.switches.min.input": 24}
    if contact is not None:
        wanted["axes.x.switches.min.contact"] = contact
    assert mill.fixes == wanted


def test_nobody_confirms_a_signal_that_never_came(mill: Mill) -> None:
    """# SAFETY: Ein Häkchen beweist nichts."""
    _at_switches(mill)

    for answer in ("this_switch", "inverted", "compared", "as_shown"):
        reason, _ = _refusal(lambda answer=answer: mill.answer("switch.x.min", answer))
        assert reason == "not_available"
    assert _refusal(lambda: mill.answer("switch.x.max", "this_switch"))[0] == "not_available"
    assert mill.state("switch.x.min") == "open" and mill.fixes == {}


def test_a_switch_the_wrong_way_round_never_passes(tmp_path: Path) -> None:
    """# SAFETY: Er meldet sich in Ruhe und ist frei, solange jemand drückt. Auf den ersten Blick
    sieht das aus wie ein Druck."""
    mill = Mill.with_card(tmp_path)
    # Im Profil steht ein Öffner, angeschlossen ist ein Schließer.
    mill.current[1] = False
    _at_switches(mill)
    assert ((mill.running or {})["step"], (mill.running or {})["tripped"]) == ("clear", True)
    assert "falsche Kontaktart" in (mill.running or {})["hint"]

    mill.current[1] = True  # gedrückt
    mill.look()
    assert (mill.running or {})["step"] == "answer"
    mill.current[1] = False  # losgelassen
    mill.look(4)
    assert mill.state("switch.x.min") == "open"

    mill.answer("switch.x.min", "inverted")
    assert mill.fixes == {"axes.x.switches.min.contact": "normally_open"}
    assert (mill.running or {})["proof"] == "switch.x.max"


def test_a_switch_that_stays_tripped_is_found_at_the_end(mill: Mill) -> None:
    """# SAFETY: Wer ihn beim Beginnen schon drückte, hat ihn verkehrt herum durchgebracht."""
    _at_switches(mill)
    mill.current[1] = True
    for name in ("x-min",):
        mill.look()
        mill.current[1] = False
        mill.look()
        mill.current[1] = True
        mill.look()
        assert mill.state("switch.x.min") == "proven", name
    mill.current[1] = False  # So steht er in Ruhe.
    for name in ("x-max", "x-home", "x-fault"):
        mill.press(name)
    for axis in "yz":
        for side in (*SWITCHES, "fault"):
            mill.press(f"{axis}-{side}")
    mill.press("spindle-fault")
    for number in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14):
        mill.pull(number)
    mill.commissioning.skip("wire.1", "CB", "Der Draht ist gelötet.")
    mill.look()

    assert mill.state("switch.x.min") == "open"
    assert mill.pages["switches"] == "open"


def test_switches_on_one_input_are_pressed_one_by_one(tmp_path: Path) -> None:
    """Auseinanderhalten kann der Service sie nicht, und das steht dabei."""
    mill = Mill.with_card(tmp_path, axes__x__switches__max=closed(1))
    _at_switches(mill)

    mill.press("x-min")
    assert mill.state("switch.x.max") == "open"
    assert (mill.running or {})["proof"] == "switch.x.max"
    about = {str(one["id"]): str(one["about"]) for one in _proofs(mill)}
    assert about["switch.x.min"] == "Eingang 1, Öffner. Daran hängt auch: Endschalter X plus"


def test_wires_in_any_order_and_several_at_once(mill: Mill) -> None:
    """Wer einen ganzen Stecker abzieht, erledigt alle darin."""
    mill.done_before("drives")
    for name in [name for name in mill.proofs if name.startswith("wire.")]:
        del mill.proofs[name]
    mill.begin("switches")
    assert (mill.running or {})["step"] == "pull_wires"

    mill.broken |= {9, 10, 11}
    mill.look()
    assert mill.state("wire.9") == "open", "Erst wenn er wieder dran ist."
    mill.broken.clear()
    mill.look()
    assert {mill.state(f"wire.{number}") for number in (9, 10, 11)} == {"proven"}
    mill.pull(4)
    assert mill.state("wire.4") == "proven" and mill.state("wire.5") == "open"


def test_a_wire_without_current_proves_nothing(mill: Mill) -> None:
    """# SAFETY: Ist er schon ab, fällt beim Abziehen nichts mehr auf."""
    mill.done_before("drives")
    del mill.proofs["wire.5"]
    mill.broken.add(5)
    mill.begin("switches")

    assert "An Eingang 5 fließt schon jetzt kein Strom" in (mill.running or {})["hint"]
    mill.look(5)
    assert mill.state("wire.5") == "open"
    mill.broken.clear()
    mill.look()
    assert mill.state("wire.5") == "open", "Anklemmen allein genügt nicht."
    mill.pull(5)
    assert mill.state("wire.5") == "proven"


# ---- Antriebe ------------------------------------------------------------------------------------


def test_the_calculation_is_shown_and_somebody_compares_it(mill: Mill) -> None:
    mill.done_before("drives")
    (about,) = [str(one["about"]) for one in _proofs(mill) if one["id"] == "drive.x"]
    # 3000 mm/min mal 800 Schritte sind 40 kHz, 2,5 µs und 2,5 µs sind 200 kHz ohne Reserve.
    assert about.startswith("3000 mm/min bei 800 Schritten je mm sind 40 kHz.")
    assert "gehen 160 kHz" in about

    mill.begin("drives", "drive.x")
    assert _refusal(lambda: mill.answer("drive.x", "right_way"))[0] == "not_available"
    mill.answer("drive.x", "compared")

    assert mill.state("drive.x") == "proven"


@pytest.mark.parametrize(("sunk_mm", "holds"), [(0.0, True), (0.1, True), (0.15, False)])
def test_how_far_z_sinks_without_power(mill: Mill, sunk_mm: float, holds: bool) -> None:
    """Gemessen und ins Profil eingetragen (ADR-0043)."""
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    assert (mill.running or {})["step"] == "switch_on"
    assert _refusal(lambda: mill.measure("rest.z", 0.0))[0] == "not_available"

    mill.activity = "idle"
    mill.look()
    assert (mill.running or {})["step"] == "trip"
    _press_the_estop(mill)
    assert (mill.running or {})["step"] == "measure"
    reason, message = _refusal(lambda: mill.measure("rest.z", sunk_mm))
    assert reason == "not_available" and "warten" in message
    mill.look(100)
    mill.measure("rest.z", sunk_mm)

    assert mill.state("rest.z") == "proven"
    assert mill.fixes == {"axes.z.holds_without_power": holds}


def _press_the_estop(mill: Mill) -> None:
    mill.pressed.add("estop")
    mill.activity = "estop"
    mill.look(2)


def test_switching_off_does_not_show_whether_z_holds(mill: Mill) -> None:
    """# SAFETY: Ohne Ausgang für die Freigabe hat der Motor dann weiter Strom. Z bliebe stehen, und
    im Profil stünde, sie halte auch ohne."""
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    mill.activity = "idle"
    mill.look()
    mill.activity = "off"
    mill.look(200)

    assert (mill.running or {})["step"] == "trip"
    assert _refusal(lambda: mill.measure("rest.z", 0.0))[0] == "not_available"
    _press_the_estop(mill)
    assert (mill.running or {})["step"] == "measure"


def test_z_rests_only_while_the_estop_is_pressed(mill: Mill) -> None:
    """# SAFETY: Entriegelt hat der Antrieb wieder Strom. Die Zeit danach zählt nicht."""
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    mill.activity = "idle"
    mill.look()
    _press_the_estop(mill)
    mill.look(50)
    mill.pressed.discard("estop")
    mill.activity = "off"
    mill.look(200)

    running = mill.running or {}
    assert running["step"] == "switch_on" and "war nur 5 s gedrückt" in str(running["hint"])
    assert _refusal(lambda: mill.measure("rest.z", 0.0))[0] == "not_available"

    mill.activity = "idle"
    mill.look()
    assert (mill.running or {})["hint"] is None
    _press_the_estop(mill)
    mill.look(100)
    mill.pressed.discard("estop")  # Wer erst danach ans Gerät geht, darf trotzdem eintragen.
    mill.activity = "off"
    mill.look(300)
    mill.measure("rest.z", 0.0)
    assert mill.proofs["rest.z"].result == "In 10 s ohne Strom 0 mm gesunken."


def test_a_measured_value_that_is_already_there_is_no_correction(tmp_path: Path) -> None:
    mill = Mill.with_card(tmp_path, axes__z__holds_without_power=True)
    mill.done_before("drives")
    mill.begin("drives", "rest.z")
    mill.activity = "idle"
    mill.look()
    _press_the_estop(mill)
    mill.look(101)
    mill.measure("rest.z", 0.02)

    assert mill.fixes == {} and mill.state("rest.z") == "proven"


# ---- Drehrichtung und Maßstab --------------------------------------------------------------------


def _at_axes(mill: Mill, page: str) -> Mill:
    mill.done_before(page)
    mill.activity = "setup"
    mill.drive("x")
    return mill


def test_a_direction_needs_a_step(mill: Mill) -> None:
    """# SAFETY: Wer nur bestätigt, hat nichts gesehen."""
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")
    assert _refusal(lambda: mill.answer("direction.x", "as_shown"))[0] == "not_available"

    mill.drive("y", 1.0)
    assert (mill.running or {})["step"] == "drive", "Gefahren ist eine andere Achse."
    mill.drive("x", 0.01)
    assert (mill.running or {})["step"] == "drive", "So wenig sieht niemand."
    mill.drive("x", -0.11)
    assert ((mill.running or {})["step"], (mill.running or {})["moved_mm"]) == ("answer", -0.1)
    mill.answer("direction.x", "as_shown")

    assert mill.state("direction.x") == "proven"
    assert mill.commissioning.directions_unproven == ("y", "z")


def test_the_wrong_direction_becomes_a_correction(mill: Mill) -> None:
    _at_axes(mill, "direction")
    mill.begin("direction", "direction.x")
    mill.drive("x", 1.0)
    mill.answer("direction.x", "did_not_move")
    assert "Antrieb Strom" in (mill.running or {})["hint"] and mill.state("direction.x") == "open"

    mill.answer("direction.x", "reversed")

    assert mill.fixes == {"axes.x.drive.reverse": True}
    assert mill.state("direction.x") == "open"
    assert "x" in mill.commissioning.directions_unproven


def test_a_scale_needs_the_play_out_first(mill: Mill) -> None:
    """Der erste Schritt nach einem Richtungswechsel fährt nur das Spiel der Spindel."""
    _at_axes(mill, "scale")
    assert _refusal(lambda: mill.begin("scale", "scale.x"))[0] == "not_available"

    mill.drive("x", 1.0, 1.0)
    mill.begin("scale", "scale.x")
    assert ((mill.running or {})["step"], (mill.running or {})["moved_mm"]) == ("drive", 0.0)


@pytest.mark.parametrize(
    ("measured_mm", "is_right"),
    [(10.0, True), (10.049, True), (9.951, True), (10.05, False), (9.95, False)],
)
def test_half_a_percent_is_the_limit(mill: Mill, measured_mm: float, is_right: bool) -> None:
    _at_axes(mill, "scale")
    mill.drive("x", -1.0)
    mill.begin("scale", "scale.x")
    mill.drive("x", *[-1.0] * 10)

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
    mill.drive("x", 1.0)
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
    mill.drive("x", 1.0)
    mill.begin("scale", "scale.x")
    mill.drive("x", 1.0, 1.0, 1.0, 1.0)
    reason, message = _refusal(lambda: mill.measure("scale.x", 4.0))
    assert reason == "not_available" and "mindestens 5 mm" in message

    mill.drive("x", 1.0, 1.0, -1.0, 1.0)
    assert (mill.running or {})["step"] == "drive"
    assert _refusal(lambda: mill.measure("scale.x", 6.0))[0] == "not_available"
    # Neu begonnen zählt es wieder.
    mill.begin("scale", "scale.x")
    mill.drive("x", *[1.0] * 5)
    mill.measure("scale.x", 5.0)
    assert mill.state("scale.x") == "proven"


# ---- Referenzfahrt -------------------------------------------------------------------------------


def test_the_limit_switch_has_to_stop_her_on_the_way(mill: Mill) -> None:
    """# SAFETY: Gezeigt, nicht angenommen. Und wie weit sie höchstens noch fuhr."""
    mill.done_before("homing")
    mill.activity = "idle"
    mill.begin("homing", "stop.x")
    assert (mill.running or {})["step"] == "home"

    mill.activity = "homing"
    for _ in range(3):
        mill.place["x"] -= 0.5
        mill.look(1)
    assert (mill.running or {})["step"] == "stop_it"
    mill.pressed.add("x-max")
    mill.place["x"] -= 0.4
    mill.activity = "off"
    mill.look()

    assert mill.state("stop.x") == "proven"
    assert mill.result("stop.x") == "Ausgelöst. Sie stand nach höchstens 0,4 mm."


@pytest.mark.parametrize(
    ("page", "proof", "step"),
    [
        ("homing", "stop.x", "home"),
        ("homing", "reference.x", "home"),
        ("direction", "direction.x", "drive"),
        ("scale", "scale.x", "drive"),
    ],
)
def test_with_the_power_off_switching_on_comes_first(
    mill: Mill, page: str, proof: str, step: str
) -> None:
    """Nach dem Halt am Endschalter ist die Maschine aus. Verlangt war trotzdem gleich die nächste
    Referenzfahrt, und die Taste dafür war grau."""
    mill.done_before(page)
    mill.activity, mill.moved = "setup", {"x": 1.0, "y": 0.0, "z": 0.0}
    mill.look()
    mill.moved = {"x": 2.0, "y": 0.0, "z": 0.0}
    mill.look()
    mill.begin(page, proof)
    assert (mill.running or {})["step"] == step

    mill.activity, mill.moved = "off", None
    mill.look()
    assert (mill.running or {})["step"] == "switch_on"
    mill.activity = "idle"
    mill.look()
    assert (mill.running or {})["step"] == step


def test_homing_to_the_end_is_no_stop(mill: Mill) -> None:
    mill.done_before("homing")
    mill.activity = "idle"
    mill.begin("homing", "stop.x")
    mill.activity = "homing"
    mill.look()
    mill.activity, mill.homed["x"] = "idle", True
    mill.look()

    assert mill.state("stop.x") == "open"
    assert ((mill.running or {})["step"]) == "home"
    assert "ohne dass sich der Endschalter gemeldet hat" in (mill.running or {})["hint"]


def test_a_machine_that_stays_on_is_told_loudly(mill: Mill) -> None:
    """# SAFETY: Genau darum geht es hier."""
    mill.done_before("homing")
    mill.activity = "idle"
    mill.begin("homing", "stop.x")
    mill.activity = "homing"
    mill.look()
    mill.pressed.add("x-min")
    for _ in range(40):
        mill.place["x"] -= 0.5
        mill.look(1)
        if (mill.running or {})["hint"]:
            break

    assert mill.state("stop.x") == "open"
    assert "die Maschine ging nicht aus" in (mill.running or {})["hint"]


def test_an_axis_that_does_not_search_stops_while_standing(tmp_path: Path) -> None:
    """Dann genügt, dass die Maschine ausgeht."""
    by_hand = {"method": "manual", "at_mm": 0}
    mill = Mill.with_card(tmp_path, axes__x__homing=by_hand, axes__x__switches__home=None)
    mill.done_before("homing")
    mill.begin("homing", "stop.x")
    assert (mill.running or {})["step"] == "switch_on"
    mill.activity = "idle"
    mill.look()
    assert (mill.running or {})["step"] == "stop_it"
    mill.activity = "off"
    mill.look()
    assert (mill.running or {})["step"] == "switch_on", "Ausgeschaltet hat sie jemand anders."

    mill.activity = "idle"
    mill.look()
    mill.pressed.add("x-min")
    mill.activity = "off"
    mill.look()
    assert mill.result("stop.x") == "Ausgelöst. Die Maschine ging aus."


def test_her_own_reference_switch_is_not_the_one_to_stop_her(tmp_path: Path) -> None:
    """Hängt der Referenzschalter am Endschalter, soll sie ihn ja finden."""
    mill = Mill.with_card(tmp_path, axes__x__switches__home=closed(1))
    mill.done_before("homing")
    mill.activity = "idle"
    mill.begin("homing", "stop.x")
    mill.activity = "homing"
    mill.look()
    mill.pressed.add("x-min")
    mill.look(3)
    assert mill.state("stop.x") == "open"

    mill.pressed.clear()
    mill.pressed.add("x-max")
    mill.activity = "off"
    mill.look()
    assert mill.state("stop.x") == "proven"


def test_only_a_new_reference_counts(mill: Mill) -> None:
    """# SAFETY: Was von vorher gilt, sagt nichts darüber, ob sie ihren Schalter findet."""
    mill.done_before("homing")
    mill.activity, mill.homed["x"] = "idle", True
    mill.begin("homing", "reference.x")
    mill.look(5)
    assert mill.state("reference.x") == "open"
    assert "schon referenziert" in (mill.running or {})["hint"]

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
    assert "backoff_mm" in (mill.running or {})["hint"]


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
    assert (mill.running or {})["step"] == "run"
    assert _refusal(lambda: mill.answer("spindle.cw", "right_way"))[0] == "not_available"

    _run_the_spindle(mill, "ccw")
    assert (mill.running or {})["step"] == "run", "Das war die andere Richtung."
    _run_the_spindle(mill)
    assert (mill.running or {})["step"] == "answer"
    mill.answer("spindle.cw", "wrong_way")
    assert "Motorphasen" in (mill.running or {})["hint"]
    assert _refusal(lambda: mill.answer("spindle.cw", "right_way"))[0] == "not_available"
    _run_the_spindle(mill)
    mill.answer("spindle.cw", "right_way")

    assert mill.state("spindle.cw") == "proven"
    assert mill.result("spindle.cw") == "Richtig herum. Drehzahl erreicht nach 0,5 s."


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

    assert ((mill.running or {})["step"], (mill.running or {})["hint"]) == ("answer", None)
    mill.answer("spindle.cw", "right_way")
    assert mill.result("spindle.cw") == "Richtig herum. Drehzahl erreicht nach 0,1 s."


@pytest.mark.parametrize("fault", ["never", "before", "stays"])
def test_a_speed_that_does_not_come_and_go_proves_nothing(mill: Mill, fault: str) -> None:
    """# SAFETY: Der Vorschub wartet auf dieses Signal."""
    mill.done_before("spindle")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.cw")
    if fault != "never":
        mill.pressed.add("at-speed")
        mill.look()
    if fault == "stays":
        mill.pressed.discard("at-speed")
        mill.turns = "cw"
        mill.look(3)
        mill.pressed.add("at-speed")
        mill.look(3)
        mill.turns = "stopped"
        mill.look(60)
    else:
        _run_the_spindle(mill, reaches=False)
        mill.pressed.discard("at-speed")
        mill.look()

    assert (mill.running or {})["step"] == "run"
    assert "Drehzahl erreicht" in (mill.running or {})["hint"]
    assert _refusal(lambda: mill.answer("spindle.cw", "right_way"))[0] == "not_available"


def test_without_the_signal_it_is_enough_to_look(tmp_path: Path) -> None:
    mill = Mill.with_card(tmp_path, spindle__at_speed=None)
    mill.done_before("spindle")
    mill.activity = "idle"
    mill.begin("spindle", "spindle.cw")
    _run_the_spindle(mill, reaches=False)
    mill.answer("spindle.cw", "right_way")

    assert mill.result("spindle.cw") == "Richtig herum."


# ---- Taster --------------------------------------------------------------------------------------


def test_probe_and_tool_setter_count_like_a_switch(tmp_path: Path) -> None:
    mill = Mill.with_card(tmp_path, probe=probe(closed(15)), toolsetter=toolsetter(opened(16)))
    mill.done_before("probes")
    mill.begin("probes")
    for name in ("probe", "toolsetter"):
        assert (mill.running or {})["proof"] == f"switch.{name}"
        mill.press(name)
    assert (mill.running or {})["step"] == "pull_wires"
    mill.pull(15)

    assert mill.pages["probes"] == "done" and mill.running is None


# ---- Aufheben, übergehen, veralten ---------------------------------------------------------------


def test_a_proof_belongs_to_the_values_it_was_shown_with(tmp_path: Path) -> None:
    """# SAFETY: An einer anderen Klemme hat ihn noch niemand gesehen."""
    mill = Mill.with_card(tmp_path)
    mill.done_before("probes")
    # So liegt es auf der Platte.
    kept = {
        name: Proof.from_document(json.loads(json.dumps(asdict(proof))))
        for name, proof in mill.proofs.items()
    }

    def outdated(**changes: object) -> set[str]:
        other = Mill(load(tmp_path, **changes), kept)
        return {str(one["id"]) for one in _proofs(other) if one["state"] != "proven"}

    assert outdated() == set()
    assert outdated(axes__x__max_accel_mm_s2=200, axes__x__travel_max_mm=350) == set()
    assert outdated(axes__x__homing__velocity_mm_min=300) == set()
    assert outdated(axes__x__max_velocity_mm_min=2000) == {"drive.x"}
    assert outdated(axes__x__switches__min=closed(20)) == {"switch.x.min", "wire.20", "stop.x"}
    assert outdated(axes__x__switches__home=opened(3)) == {"switch.x.home", "reference.x"}
    assert outdated(axes__x__drive__reverse=True) == {"direction.x", "stop.x", "reference.x"}
    assert outdated(axes__x__drive__steps_per_mm=400) == {"drive.x", "scale.x", "reference.x"}
    assert outdated(safety__estop_feedback=closed(20)) == {"estop"}
    assert outdated(spindle__rpm_max=18000) == {"spindle.cw", "spindle.ccw"}
    # Eine andere Karte beginnt ganz von vorn.
    other = Mill(load(tmp_path, "7i95"), kept)
    assert other.state("card") == "proven", "Die erkennt die Steuerung selbst."
    assert {other.state(name) for name in ("cable", "estop", "direction.x")} == {"outdated"}


def test_only_what_cannot_be_shown_everywhere_can_be_skipped(mill: Mill) -> None:
    """# SAFETY: Not-Aus, Schalter, Richtung, Maßstab und Referenz gehen an jeder Maschine."""
    skippable = {str(one["id"]).split(".")[0] for one in _proofs(mill) if one["can_skip"]}
    assert skippable == {"cable", "fault", "wire", "rest", "stop", "spindle"}

    for name in ("estop", "switch.x.min", "drive.x", "direction.x", "scale.x", "reference.x"):
        reason, message = _refusal(lambda name=name: mill.commissioning.skip(name, "CB", "eilig"))
        assert reason == "not_available" and "nicht übergehen" in message
    mill.commissioning.skip("cable", "CB", "Der Stecker sitzt im Schrank fest.")
    assert mill.state("cable") == "skipped" and mill.pages["card"] == "done"
    assert mill.result("cable") == "Der Stecker sitzt im Schrank fest."
    assert _refusal(lambda: mill.commissioning.skip("wire.31", "CB", "nichts"))[0] == "not_found"


def test_skipping_goes_on_to_the_next_one(mill: Mill) -> None:
    _at_switches(mill)
    for name in ("x-min", "x-max", "x-home"):
        mill.press(name)
    assert (mill.running or {})["proof"] == "fault.x"

    mill.commissioning.skip("fault.x", "CB", "Der Antrieb hat keinen Testknopf.")
    mill.look()

    assert (mill.running or {})["proof"] == "switch.y.min"


def test_a_proof_can_be_shown_once_more(mill: Mill) -> None:
    """Etwa nachdem jemand umgeklemmt hat."""
    mill.done_before("drives")
    revision = mill.commissioning.summary()["revision"]

    mill.commissioning.discard("switch.y.home")
    assert mill.state("switch.y.home") == "open" and mill.pages["switches"] == "open"
    assert mill.commissioning.summary()["revision"] != revision
    mill.begin("switches")
    mill.press("y-home")
    assert mill.pages["switches"] == "done" and mill.running is None


def test_repeating_one_keeps_it_until_it_is_shown_again(mill: Mill) -> None:
    """Wer nur nachsieht und abbricht, verliert nichts."""
    mill.done_before("drives")
    mill.begin("switches", "switch.y.home")
    assert mill.state("switch.y.home") == "proven"
    mill.commissioning.end()
    assert (mill.state("switch.y.home"), mill.running) == ("proven", None)


def test_it_ends_with_the_device_that_began_it(mill: Mill) -> None:
    """Dann liest niemand mehr, was zu drücken ist."""
    _at_switches(mill)

    mill.commissioning.client_disconnected("b")
    assert mill.running is not None
    mill.commissioning.client_disconnected("a")
    assert mill.running is None


def _proofs(mill: Mill) -> list[dict[str, object]]:
    return list(mill.commissioning.document()["proofs"])  # type: ignore[call-overload]
