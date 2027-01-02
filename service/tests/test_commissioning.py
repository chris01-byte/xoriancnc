"""Inbetriebnahme: Was zählt als Nachweis, und was nicht? (ADR-0042)"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import pytest

from config.inputs import uses_by_input
from config.profile import load_profile
from core.commissioning.items import PAGES, items_of
from core.commissioning.proof import Correction, Proof
from core.commissioning.record import BEFORE_POWER, BEFORE_SETUP
from core.errors import CommandRejectedError
from core.operation_log import LOGGER_NAME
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
        assert {f"stop.{axis}.min", f"stop.{axis}.max", f"reference.{axis}"} <= ids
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
    assert not {name for name in ids if name.startswith("stop.x.")}
    assert not {"fault.x", "fault.spindle", "spindle.ccw"} & ids
    assert "reference.x" in ids, "Auch von Hand braucht sie eine."
    assert "switch.y.max" in ids and "wire.6" not in ids, "Ein Schließer merkt es nicht."


def test_every_switch_says_at_which_end_he_sits(tmp_path: Path) -> None:
    """# SAFETY: „X minus“ allein sagt niemandem, welchen er drücken soll. Nimmt er den anderen,
    steht der im Profil, und vom Endschalter weg geht es dann in ihn hinein (B-405)."""
    profile = load(tmp_path, axes__x__homing__direction="plus")
    sides = {item.id: item.side for item in items_of(profile) if item.side is not None}

    assert sides == {
        **{f"{kind}.{axis}.min": "min" for kind in ("switch", "stop") for axis in "xyz"},
        **{f"{kind}.{axis}.max": "max" for kind in ("switch", "stop") for axis in "xyz"},
        **{"switch.x.home": "max", "switch.y.home": "min", "switch.z.home": "max"},
        **{"stop.x.home": "max", "stop.y.home": "min", "stop.z.home": "max"},
    }


def test_the_simulator_only_has_what_one_can_practise(repository_root: Path) -> None:
    mill = Mill(load_profile(repository_root / "profiles/sim.toml"))

    absent = {page for page, state in mill.pages.items() if state == "absent"}
    assert absent == {"card", "estop", "switches", "drives", "probes"}
    assert mill.commissioning.is_required is False
    assert mill.commissioning.unproven_axes == ()
    assert mill.commissioning.missing_for_programs == ()
    mill.commissioning.require(BEFORE_SETUP, "Der Einrichtbetrieb")
    mill.commissioning.require_for_homing(("x", "y", "z"))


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
    assert commissioning.unproven_axes == ("x", "y", "z")
    assert commissioning.missing_for_programs == (
        "Drehrichtung",
        "Maßstab",
        "Referenzfahrt",
        "Spindel",
    )

    mill.done_before("probes")
    assert commissioning.unproven_axes == () == commissioning.missing_for_programs


@pytest.mark.parametrize("by_hand", [False, True])
def test_a_reference_needs_everything_that_makes_an_axis_go(tmp_path: Path, by_hand: bool) -> None:
    """# SAFETY: Mit einer Referenz fährt sie weit und schnell, auch wenn sie jemand nur an ihre
    Marke gestellt hat. Im Versuch fuhr sie ohne Nachweis mit 3000 mm/min verkehrt herum (B-407) und
    mit ungeprüftem Maßstab 160 mm statt 10 (B-408)."""
    changes: dict[str, object] = {}
    if by_hand:
        changes = {
            "axes__x__homing": {"method": "manual", "at_mm": 0},
            "axes__x__switches__home": None,
        }
    mill = Mill.with_card(tmp_path, **changes)
    ask = mill.commissioning.require_for_homing

    mill.done_before("drives")
    reason, message = _refusal(lambda: ask(("x",)))
    assert reason == "not_available" and "Es fehlt: Antriebe." in message

    mill.done_before("direction")
    _, message = _refusal(lambda: ask(("x",)))
    ends = ["Fahrt auf Endschalter X plus", "Fahrt auf Endschalter X minus"]
    if by_hand:
        ends.reverse()
    else:
        ends.insert(1, "Fahrt auf Referenzschalter X")
    wanted = ["Drehrichtung X", "Maßstab X", *ends]
    assert f"Es fehlt: {', '.join(wanted[:-1])} und {wanted[-1]}." in message

    needed = ["direction.x", "scale.x", "stop.x.min", "stop.x.max", "stop.x.home"]
    for name in needed[:-1] if by_hand else needed:
        assert _refusal(lambda: ask(("x",)))[0] == "not_available"
        item = mill.commissioning._items[name]
        mill.proofs[name] = Proof("2027-01-01T08:00:00.000Z", "CB", "", item.basis)
    ask(("x",))
    assert _refusal(lambda: ask(("x", "z")))[0] == "not_available"
    assert mill.commissioning.unproven_axes == ("y", "z")


def test_an_end_that_was_skipped_lets_her_search_but_proves_nothing(mill: Mill) -> None:
    """# SAFETY: Den unteren Endschalter einer Z mit Bremse erreicht niemand in Schritten von 1 mm.
    Vom Schalter weg fährt sie dann aber nur ein kleines Stück."""
    mill.done_before("spindle")
    del mill.proofs["stop.z.min"]
    assert _refusal(lambda: mill.commissioning.require_for_homing(("z",)))[0]

    mill.skip("stop.z.min", "Z hat eine Bremse.")

    mill.commissioning.require_for_homing(("z",))
    assert mill.commissioning.unproven_axes == ("z",)


def test_hands_in_the_machine_need_it_switched_off(mill: Mill) -> None:
    """# SAFETY: Auf diesen Seiten zieht jemand Drähte ab und drückt Schalter."""
    for page in ("card", "estop", "switches"):
        mill.done_before(page)
        mill.activity = "idle"
        assert _refusal(lambda page=page: mill.begin(page))[0] == "busy"

    mill.activity = "off"
    mill.commissioning.require_nobody_inside("Einschalten")
    mill.begin("switches")
    reason, message = _refusal(lambda: mill.commissioning.require_nobody_inside("Einschalten"))
    assert reason == "busy" and "CB die Seite „Schalter“" in message
    mill.activity = "idle"
    mill.look()
    assert mill.running is None, "Trotzdem ist sie an."


def test_with_power_on_nobody_has_to_stop_checking(mill: Mill) -> None:
    """Auf den anderen Seiten gehört das Einschalten dazu."""
    mill.done_before("drives")
    mill.begin("drives")

    mill.commissioning.require_nobody_inside("Einschalten")


def test_only_the_device_that_began_goes_on(mill: Mill) -> None:
    """# SAFETY: Ein zweites Gerät sieht weder Schalter noch Achse, und seine Antwort stünde unter
    fremdem Namen im Protokoll."""
    _at_switches(mill)
    mill.press("x-max")
    commissioning = mill.commissioning
    others: tuple[Callable[[], object], ...] = (
        lambda: mill.begin("switches", client="b"),
        lambda: mill.answer("switch.x.min", "this_switch", client="b"),
        lambda: commissioning.skip("fault.x", "CB", "eilig", "b", mill.view),
        lambda: commissioning.discard("switch.x.min", "b"),
        lambda: mill.finish(client="b"),
    )
    for other in others:
        reason, message = _refusal(other)
        assert reason == "busy" and "an einem anderen Gerät" in message
    assert mill.fixes == {} and (mill.running or {})["proof"] == "switch.x.min"

    mill.finish()
    mill.begin("switches", client="b")
    assert mill.running is not None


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
    assert mill.step == "done"
    mill.finish()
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
        mill.look(7)  # Erst nach einer halben Sekunde steht fest, dass es nur dieser war.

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


def test_an_inverted_estop_is_not_taken_for_a_pressed_one(mill: Mill) -> None:
    """Solange sie offen ist, zählt kein Druck, sondern nur, dass sie sich schließt."""
    mill.done_before("estop")
    mill.current[0] = False
    mill.begin("estop")
    mill.look(20)

    assert ((mill.running or {})["step"], mill.state("estop")) == ("clear", "open")
    assert "an einer anderen Klemme" in mill.hint()


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("is_free", [True, False])
def test_an_estop_at_another_terminal_shows_by_its_wire(
    tmp_path: Path, board: str, is_free: bool
) -> None:
    """# SAFETY: Er nimmt auch den Antrieben den Strom, und ihre Meldungen fallen mit ab. Auf der
    Taste stand dann ein Antrieb, und im Profil danach auch (B-411)."""
    mill = Mill.with_card(tmp_path, board)
    number = mill.profile.card.inputs - 1
    uses = uses_by_input(mill.profile)
    if not is_free:
        number = next(n for n, here in uses.items() if here[0].kind == "drive_fault")
    faults = {n for n, here in uses.items() if here[0].kind == "drive_fault"} - {number}
    mill.done_before("estop")
    # Im Profil steht 0. Dort hängt nichts, oder es hängt dort, was laut Profil am andern hängt.
    mill.current.update({0: not is_free, number: True})
    mill.begin("estop")
    assert (mill.running or {})["step"] == ("clear" if is_free else "trip")

    mill.broken |= faults
    mill.current[number] = False
    if not is_free:
        mill.current[0] = False  # Auch diesem Antrieb fehlt jetzt der Strom.
    mill.look(7)
    running = mill.running or {}
    assert (running["step"], running["other_terminal"]) == ("clear", None)

    mill.current[number] = True
    mill.look()
    assert (mill.running or {})["step"] == ("pull_wire" if is_free else "clear")
    mill.broken.clear()  # Die Antriebe sind erst später wieder da.
    if not is_free:
        mill.current[0] = True
    mill.look(10)
    running = mill.running or {}
    assert (running["step"], running["other_terminal"]) == ("pull_wire", None)

    mill.current[number] = False  # Jetzt ist nur sein Draht ab.
    mill.look(7)
    assert (mill.running or {})["other_terminal"] == number
    mill.answer("estop", "this_switch")
    assert (mill.running or {})["step"] == "reconnect" and mill.fixes == {}
    mill.current[number] = True
    mill.look()
    assert mill.step == "done" and mill.state("estop") == "open"

    fixes = {"safety.estop_feedback.input": number}
    for use in uses.get(number, []):
        fixes[f"{use.path}.input"] = 0  # Sonst wäre das neue Profil ungültig.
    assert mill.fixes == fixes


def test_a_free_terminal_that_drops_with_the_estop_is_told(mill: Mill) -> None:
    """Der Eingang aus dem Profil gehört dann vielleicht nur einem Antrieb, dem er den Strom
    nimmt."""
    mill.done_before("estop")
    mill.current[20] = True
    mill.begin("estop")
    mill.pressed.add("estop")
    mill.current[20] = False
    mill.look(7)
    mill.pressed.clear()
    mill.current[20] = True
    mill.look()

    assert (mill.running or {})["step"] == "pull_wire"
    assert "Auch Eingang 20 hat sich gemeldet" in mill.hint()
    mill.current[20] = False  # Sein Draht, nicht der an 0.
    mill.look(7)
    assert ((mill.running or {})["other_terminal"], mill.state("estop")) == (20, "open")


def test_the_wire_of_the_estop_has_to_go_alone(mill: Mill) -> None:
    """# SAFETY: Wer den ganzen Stecker abzieht, weiß danach nicht, welcher Draht es war."""
    mill.done_before("estop")
    mill.begin("estop")
    mill.press("estop")

    mill.broken |= {0, 1, 2}
    mill.look(7)
    assert ((mill.running or {})["step"], (mill.running or {})["other_terminal"]) == (
        "pull_wire",
        None,
    )
    assert "Zugleich haben sich Eingang 0, 1 und 2 gemeldet." in mill.hint()
    mill.broken.clear()
    mill.look(10)
    assert mill.state("estop") == "open"
    mill.broken.add(0)
    mill.look(7)
    assert (mill.running or {})["step"] == "reconnect"
    mill.broken.clear()
    mill.look()
    assert mill.state("estop") == "proven"


def test_a_wire_that_never_dropped_with_the_button_is_not_his(mill: Mill) -> None:
    """# SAFETY: Der Draht an dieser Klemme ist in Ordnung, aber er gehört nicht zum Not-Aus."""
    mill.done_before("estop")
    mill.current[20] = True
    mill.begin("estop")
    mill.current[20] = False
    mill.look(7)
    mill.current[20] = True
    mill.look()
    assert "Eingang 0 hat sich dabei nicht gemeldet, dafür Eingang 20." in mill.hint()

    mill.broken.add(0)
    mill.look(7)
    mill.broken.clear()
    mill.look(7)

    assert mill.state("estop") == "open" and (mill.running or {})["step"] == "pull_wire"
    assert "Beim Drücken hat er sich aber nicht gemeldet." in mill.hint()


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
    mill.look(7)
    assert (mill.running or {})["other_terminal"] == 7
    mill.answer("switch.y.home", "this_switch")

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
    # Was an 7 vermutlich hängt, macht dem Gefundenen Platz, bis es selbst gefragt ist.
    assert mill.fixes == {"axes.y.switches.home.input": 7, "axes.y.drive.fault.input": 8}


def test_another_switch_does_not_count(mill: Mill) -> None:
    """# SAFETY: Vertauschte Endschalter fielen sonst erst auf, wenn einer nicht hält."""
    _at_switches(mill)

    mill.press("x-max")

    running = mill.running or {}
    assert (running["proof"], running["step"]) == ("switch.x.min", "trip")
    assert running["other_terminal"] == 2
    assert mill.state("switch.x.min") == mill.state("switch.x.max") == "open"


def test_after_the_wrong_one_the_right_one_has_to_come_twice(mill: Mill) -> None:
    """# SAFETY: Hängt der verlangte an 2, meldet sich 2. Wer dann den anderen probiert, hätte mit
    ihm nachgewiesen, was für diesen gilt."""
    _at_switches(mill)
    mill.press("x-max")

    mill.press("x-min")

    assert mill.state("switch.x.min") == "open"
    assert (mill.running or {})["other_terminal"] is None
    assert "Nacheinander haben sich Eingang 1 und 2 gemeldet." in mill.hint()
    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven"


def test_two_at_once_prove_nothing(mill: Mill) -> None:
    """# SAFETY: Endschalter und Referenzschalter sind vertauscht, und jemand schiebt die Achse auf
    beide. Der eine galt als nachgewiesen, und der andere hatte danach keine Aufgabe (B-416)."""
    _at_switches(mill)

    for both in (("x-min", "x-home"), ("x-max", "x-home")):
        mill.press(*both, times=8)
        running = mill.running or {}
        assert (running["proof"], running["step"]) == ("switch.x.min", "trip")
        assert running["other_terminal"] is None
    assert "Zugleich haben sich Eingang 2 und 3 gemeldet." in mill.hint()
    assert "von Hand und nicht mit der Achse" in mill.hint()
    assert mill.fixes == {} and mill.state("switch.x.min") == "open"

    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven"


@pytest.mark.parametrize("first", ["x-min", "x-home"])
def test_two_that_overlap_are_at_once(mill: Mill, first: str) -> None:
    """Wer sie nacheinander erreicht, aber noch beide hält."""
    _at_switches(mill)
    mill.pressed.add(first)
    mill.look(8)
    mill.pressed |= {"x-min", "x-home"}
    mill.look(8)
    mill.pressed.clear()
    mill.look()

    assert mill.state("switch.x.min") == "open"
    assert (mill.running or {})["other_terminal"] is None
    assert "Zugleich haben sich Eingang 1 und 3 gemeldet." in mill.hint()


@pytest.mark.parametrize("stays", ["x-home", "x-min"])
def test_when_one_of_two_stays_it_begins_anew(mill: Mill, stays: str) -> None:
    """Die Achse steht jetzt auf einem davon. Weiter ging es dann nur mit „Prüfen beenden“."""
    _at_switches(mill)
    mill.pressed |= {"x-min", "x-home"}
    mill.look(8)
    mill.pressed = {stays}
    mill.look(8)

    if stays == "x-min":
        # SAFETY: So wie er jetzt steht, könnte er auch verkehrt herum angeschlossen sein.
        assert (mill.running or {})["step"] == "already" and "meldet sich schon" in mill.hint()
        mill.pressed.clear()
        mill.look(8)
        assert ((mill.running or {})["step"], mill.state("switch.x.min")) == ("answer", "open")
        return
    assert ((mill.running or {})["step"], mill.state("switch.x.min")) == ("trip", "open")
    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven"


def test_what_did_not_count_does_not_count_while_it_is_held(mill: Mill) -> None:
    """Der Hinweis gilt auch noch, wenn jemand den Schalter lange festhält."""
    _at_switches(mill)
    mill.press("x-max")

    mill.press("x-min", times=40)

    assert mill.state("switch.x.min") == "open"
    assert "Nacheinander" in mill.hint()


def test_the_answer_names_the_terminal_from_the_screen(mill: Mill) -> None:
    """# SAFETY: Die Taste wechselte von 0 über 4 auf 12, und ins Profil kam 12 (B-411)."""
    _at_switches(mill)
    mill.press("x-max")
    shown = (mill.running or {})["other_terminal"]
    mill.press("x-home")
    mill.press("x-home")
    assert (mill.running or {})["other_terminal"] == 3

    reason, message = _refusal(lambda: mill.answer("switch.x.min", "this_switch", terminal=shown))
    assert reason == "not_available" and "etwas anderes gemeldet" in message
    assert mill.fixes == {}
    mill.answer("switch.x.min", "this_switch", terminal=3)
    assert mill.fixes == {"axes.x.switches.min.input": 3}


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
@pytest.mark.parametrize("nothing_at_its_own", [False, True])
def test_a_switch_at_a_free_terminal_is_found(
    mill: Mill, nothing_at_its_own: bool, at_rest: bool, contact: str | None
) -> None:
    """Was für ein Kontakt es ist, zeigt der Strom in Ruhe. Hängt an der Klemme aus dem Profil gar
    nichts, sieht es aus, als wäre er schon ausgelöst. Auch dann ist er zu finden (B-415)."""
    mill.current[24] = at_rest
    if nothing_at_its_own:
        mill.broken.add(1)
    _at_switches(mill)
    assert (mill.running or {})["step"] == ("already" if nothing_at_its_own else "trip")
    if nothing_at_its_own:
        assert "an einer anderen Klemme" in mill.hint()

    mill.current[24] = not at_rest
    mill.look(7)
    assert (mill.running or {})["other_terminal"] == 24
    mill.answer("switch.x.min", "this_switch")

    wanted: dict[str, object] = {"axes.x.switches.min.input": 24}
    if contact is not None:
        wanted["axes.x.switches.min.contact"] = contact
    assert (mill.running or {})["proof"] == "switch.x.min", "Jemand hält ihn noch."
    mill.current[24] = at_rest
    mill.look()
    assert (mill.running or {})["proof"] == "switch.x.max"
    assert mill.fixes == wanted


def test_nobody_confirms_a_signal_that_never_came(mill: Mill) -> None:
    """# SAFETY: Ein Häkchen beweist nichts."""
    _at_switches(mill)
    mill.look(10)

    for answer in ("this_switch", "inverted", "compared", "as_shown"):
        reason, _ = _refusal(lambda answer=answer: mill.answer("switch.x.min", answer, terminal=1))
        assert reason == "not_available"
    assert _refusal(lambda: mill.answer("switch.x.max", "this_switch", terminal=1))[0]
    assert mill.state("switch.x.min") == "open" and mill.fixes == {}


def test_a_switch_the_wrong_way_round_never_passes(tmp_path: Path) -> None:
    """# SAFETY: Er meldet sich in Ruhe und ist frei, solange jemand drückt. Auf den ersten Blick
    sieht das aus wie ein Druck."""
    mill = Mill.with_card(tmp_path)
    # Im Profil steht ein Öffner, angeschlossen ist ein Schließer.
    mill.current[1] = False
    _at_switches(mill)
    assert ((mill.running or {})["step"], (mill.running or {})["tripped"]) == ("already", True)
    assert "falsche Kontaktart" in (mill.running or {})["hint"]

    assert _refusal(lambda: mill.answer("switch.x.min", "inverted"))[0], "Noch drückt niemand."

    mill.current[1] = True  # gedrückt
    mill.look(7)
    assert (mill.running or {})["step"] == "answer"
    mill.current[1] = False  # losgelassen
    mill.look(4)
    assert mill.state("switch.x.min") == "open"
    assert "gerade erst geändert" in _refusal(lambda: mill.answer("switch.x.min", "inverted"))[1]

    mill.look(4)
    mill.answer("switch.x.min", "inverted")
    assert mill.fixes == {"axes.x.switches.min.contact": "normally_open"}
    assert (mill.running or {})["proof"] == "switch.x.max"


@pytest.mark.parametrize("is_checking", [True, False])
def test_a_switch_that_stays_tripped_is_found_at_the_end(mill: Mill, is_checking: bool) -> None:
    """# SAFETY: Wer ihn beim Beginnen schon drückte, hat ihn verkehrt herum durchgebracht. Auch wer
    den letzten Draht übergeht, ohne dass gerade etwas läuft, kommt daran nicht vorbei."""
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
    mill.press("x-max", times=7)
    assert "Zugleich haben sich Eingang 1 und 2 gemeldet." in mill.hint()
    mill.look(7)  # An 1 bleibt es dabei, und von hier aus zählt es neu.
    for name in ("x-max", "x-home", "x-fault"):
        mill.press(name)
    for axis in "yz":
        for side in (*SWITCHES, "fault"):
            mill.press(f"{axis}-{side}")
    mill.press("spindle-fault")
    for number in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14):
        mill.pull(number)
    if is_checking:
        mill.skip("wire.1", "Der Draht ist gelötet.")
        mill.look()
        assert mill.state("switch.x.min") == "proven" and mill.step == "done"
        assert "Es meldet sich aber noch: Endschalter X minus." in mill.hint()
        mill.finish()
    else:
        mill.finish()
        mill.skip("wire.1", "Der Draht ist gelötet.")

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


# ---- Taster --------------------------------------------------------------------------------------


def test_probe_and_tool_setter_count_like_a_switch(tmp_path: Path) -> None:
    mill = Mill.with_card(tmp_path, probe=probe(closed(15)), toolsetter=toolsetter(opened(16)))
    mill.done_before("probes")
    # Fräsen geht auch, ohne dass schon jemand den Taster geprüft hat.
    assert mill.pages["probes"] == "open" and mill.commissioning.missing_for_programs == ()
    mill.begin("probes")
    for name in ("probe", "toolsetter"):
        assert (mill.running or {})["proof"] == f"switch.{name}"
        mill.press(name)
    assert (mill.running or {})["step"] == "pull_wires"
    mill.pull(15)

    assert mill.pages["probes"] == "done" and mill.step == "done"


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
    for name in ("pulse_ns", "pause_ns", "dir_setup_ns", "dir_hold_ns"):
        assert outdated(**{f"axes__x__drive__{name}": 4000}) == {"drive.x"}, name
    ends = {"stop.x.min", "stop.x.max", "stop.x.home"}
    assert outdated(axes__x__switches__min=closed(20)) == {"switch.x.min", "wire.20", "stop.x.min"}
    assert outdated(axes__x__switches__home=opened(3)) == {
        "switch.x.home",
        "stop.x.home",
        "reference.x",
    }
    assert outdated(axes__x__drive__reverse=True) == {"direction.x", "reference.x", *ends}
    assert outdated(axes__x__drive__steps_per_mm=400) == {"drive.x", "scale.x", "reference.x"}
    # Wo sie sucht und wie weit sie danach wegfährt, zeigt erst die Referenzfahrt.
    assert outdated(axes__x__homing__direction="plus") == {"stop.x.home", "reference.x"}
    assert outdated(axes__x__homing__backoff_mm=7) == {"reference.x"}
    assert outdated(axes__z__drive__enable={"output": 5, "inverted": False}) == {"rest.z"}
    assert outdated(safety__estop_feedback=closed(20)) == {"estop"}
    both = {"spindle.cw", "spindle.ccw"}
    assert outdated(spindle__rpm_max=18000) == both
    assert outdated(spindle__enable={"output": 7}) == both
    assert outdated(spindle__reverse={"output": 7}) == {"spindle.ccw"}
    # SAFETY: Dann hält er wieder alles auf, als wäre er nie erbracht.
    changed = Mill(load(tmp_path, axes__x__switches__home=opened(3)), kept)
    assert changed.state("switch.x.home") == "outdated" and changed.pages["switches"] == "open"
    _, missing = _refusal(lambda: changed.commissioning.require(BEFORE_POWER, "Einschalten"))
    assert "Es fehlt: Schalter." in missing
    # Eine andere Karte beginnt ganz von vorn.
    other = Mill(load(tmp_path, "7i95"), kept)
    assert other.state("card") == "proven", "Die erkennt die Steuerung selbst."
    assert {other.state(name) for name in ("cable", "estop", "direction.x")} == {"outdated"}


def test_only_what_cannot_be_shown_everywhere_can_be_skipped(mill: Mill) -> None:
    """# SAFETY: Not-Aus, Schalter, Richtung, Maßstab und Referenz gehen an jeder Maschine."""
    skippable = {str(one["id"]).split(".")[0] for one in _proofs(mill) if one["can_skip"]}
    assert skippable == {"cable", "fault", "wire", "rest", "stop", "spindle"}

    for name in ("estop", "switch.x.min", "drive.x", "direction.x", "scale.x", "reference.x"):
        reason, message = _refusal(lambda name=name: mill.skip(name, "eilig"))
        assert reason == "not_available" and "nicht übergehen" in message
    mill.skip("cable", "Der Stecker sitzt im Schrank fest.")
    assert mill.state("cable") == "skipped" and mill.pages["card"] == "done"
    assert mill.result("cable") == "Der Stecker sitzt im Schrank fest."
    assert _refusal(lambda: mill.skip("wire.31"))[0] == "not_found"


def test_skipping_goes_on_to_the_next_one(mill: Mill) -> None:
    _at_switches(mill)
    for name in ("x-min", "x-max", "x-home"):
        mill.press(name)
    assert (mill.running or {})["proof"] == "fault.x"

    mill.skip("fault.x", "Der Antrieb hat keinen Testknopf.")
    mill.look()

    assert (mill.running or {})["proof"] == "switch.y.min"


def test_a_proof_can_be_shown_once_more(mill: Mill) -> None:
    """Etwa nachdem jemand umgeklemmt hat."""
    mill.done_before("drives")
    revision = mill.commissioning.summary()["revision"]

    mill.commissioning.discard("switch.y.home", "a")
    assert mill.state("switch.y.home") == "open" and mill.pages["switches"] == "open"
    assert mill.commissioning.summary()["revision"] != revision
    mill.begin("switches")
    mill.press("y-home")
    assert mill.pages["switches"] == "done" and mill.step == "done"


def test_an_answer_belongs_to_what_is_asked(mill: Mill) -> None:
    """# SAFETY: Inzwischen ist vielleicht schon die nächste Achse dran."""
    mill.done_before("direction")
    mill.drive("x")
    mill.begin("direction", "direction.x")
    mill.drive("x", 1.0)

    reason, message = _refusal(lambda: mill.answer("direction.y", "as_shown"))

    assert (reason, message) == ("not_available", "Dieser Punkt ist gerade nicht dran.")
    assert mill.state("direction.x") == mill.state("direction.y") == "open"


def test_the_log_says_who_showed_what_and_with_which_values(
    mill: Mill, caplog: pytest.LogCaptureFixture
) -> None:
    """Und der Bildschirm holt sich die Liste neu."""
    caplog.set_level("INFO", logger=LOGGER_NAME)
    _at_switches(mill)
    revision = mill.commissioning.summary()["revision"]

    mill.press("x-min")

    assert mill.commissioning.summary()["revision"] != revision
    (entry,) = [one for one in caplog.records if "Endschalter X minus" in one.getMessage()]
    assert "nachgewiesen" in entry.getMessage()
    data = vars(entry)["data"]
    assert (data["proof"], data["by"]) == ("switch.x.min", "CB")
    assert data["basis"] == {"board": "7i76e", "input": 1, "contact": "normally_closed"}


def test_the_log_keeps_what_has_to_be_corrected(
    mill: Mill, caplog: pytest.LogCaptureFixture
) -> None:
    _at_switches(mill)
    mill.current[20] = True
    mill.look()
    mill.current[20] = False
    mill.look(7)
    caplog.set_level("INFO", logger=LOGGER_NAME)
    revision = mill.commissioning.summary()["revision"]

    mill.answer("switch.x.min", "this_switch")

    assert mill.commissioning.summary()["revision"] != revision
    (entry,) = [one for one in caplog.records if "Im Profil zu berichtigen" in one.getMessage()]
    assert "Endschalter X minus: Eingang 20 statt 1." in entry.getMessage()


def test_whoever_checks_again_doubts_it(mill: Mill) -> None:
    """# SAFETY: Umgeklemmt und mit „Noch einmal“ nachgesehen: Der Not-Aus hing jetzt an 16, und die
    Maschine ließ sich trotzdem einschalten und blieb an, als er aufging (B-404)."""
    mill.done_before("drives")
    revision = mill.commissioning.summary()["revision"]

    mill.begin("switches", "switch.y.home")

    assert mill.state("switch.y.home") == "open" and mill.pages["switches"] == "open"
    assert mill.commissioning.summary()["revision"] != revision
    mill.finish()
    assert _refusal(lambda: mill.commissioning.require(BEFORE_POWER, "Einschalten"))[0]


def test_what_cannot_begin_is_not_doubted(mill: Mill) -> None:
    """Ohne Vorlauf beginnt der Maßstab nicht. Dann bleibt auch, was davor galt."""
    mill.done_before("homing")
    mill.drive("x", 1.0)

    assert _refusal(lambda: mill.begin("scale", "scale.x"))[0] == "not_available"
    assert mill.state("scale.x") == "proven"


# ---- Was zu berichtigen ist ----------------------------------------------------------------------


def _with_two_corrections(mill: Mill) -> Mill:
    _at_switches(mill)
    for asked, pressed in (("x.min", "x-max"), ("x.max", "x-min")):
        mill.press(pressed)
        mill.answer(f"switch.{asked}", "this_switch")
    return mill


def test_going_on_keeps_what_was_found(mill: Mill) -> None:
    """„Weiter prüfen“ sprang zum berichtigten Punkt zurück und warf die Berichtigung weg. Drei
    verkehrte Achsen brauchten so drei Entwürfe (B-417)."""
    _with_two_corrections(mill)
    found = mill.fixes
    mill.finish()

    mill.begin("switches")

    assert (mill.running or {})["proof"] == "switch.x.home"
    assert mill.fixes == found and len(found) == 2


def test_what_changes_with_a_correction_waits_for_it(mill: Mill) -> None:
    """Endschalter X plus hängt an 20, und an seiner Klemme aus dem Plan hängt nichts. Den Draht
    dort abzuziehen war trotzdem verlangt, und die Seite kam nie zu einem Ende."""
    mill.current[20] = True
    mill.broken.add(2)
    _at_switches(mill)
    mill.press("x-min")
    mill.current[20] = False
    mill.look(7)
    mill.answer("switch.x.max", "this_switch")
    mill.current[20] = True
    mill.look()
    while (running := mill.running) is not None and running["proof"] is not None:
        _, place, *side = running["proof"].split(".")
        mill.press(f"{place}-{side[0]}" if side else f"{place}-fault")

    assert mill.waits == {"switch.x.max", "wire.2", "stop.x.max", "reference.x"}
    for number in range(1, 15):
        if number not in (2, 13):
            mill.pull(number)
    assert mill.step == "done" and mill.pages["switches"] == "open"
    mill.finish()
    assert "zu berichtigen" in _refusal(lambda: mill.begin("switches"))[1]


def test_every_correction_says_what_waits_for_it(mill: Mill) -> None:
    mill.done_before("homing")
    mill.drive("y")
    mill.begin("homing", "stop.y.max")
    mill.drive_onto("y", 1.0, "y-min")
    mill.answer("stop.y.max", "as_shown")

    mill.pressed.clear()
    mill.look()
    # Beide Enden sind getauscht. Der Referenzschalter bleibt, wo er ist.
    assert mill.waits == {"stop.y.min", "stop.y.max", "reference.y"}
    assert mill.fixes == {"axes.y.switches.min.input": 6, "axes.y.switches.max.input": 5}
    mill.commissioning.discard("stop.y.max", "a")
    assert mill.waits == set()


def test_corrections_outlive_a_restart_but_not_another_profile(tmp_path: Path, mill: Mill) -> None:
    """Sie liegen bei den Daten der Maschine, wie die Nachweise."""
    _with_two_corrections(mill)
    kept = {
        name: Correction.from_document(json.loads(json.dumps(asdict(correction))))
        for name, correction in mill.corrections.items()
    }

    again = Mill(mill.profile, mill.proofs, kept)
    assert again.fixes == mill.fixes
    (first, _) = again.commissioning.document()["corrections"]  # type: ignore[misc]
    assert first == {
        "proof": "switch.x.min",
        "path": "axes.x.switches.min.input",
        "value": 2,
        "before": 1,
        "text": "Endschalter X minus: Eingang 2 statt 1.",
    }
    other = load(tmp_path, axes__x__switches__min=closed(2), axes__x__switches__max=closed(1))
    assert Mill(other, mill.proofs, kept).fixes == {}


def test_only_corrections_are_left(mill: Mill) -> None:
    """Dann hilft nur noch der Entwurf, und das steht da."""
    mill.done_before("direction")
    for axis in "xyz":
        mill.drive(axis)
        mill.begin("direction")
        assert (mill.running or {})["proof"] == f"direction.{axis}"
        mill.drive(axis, 1.0)
        mill.answer(f"direction.{axis}", "reversed")

    reason, message = _refusal(lambda: mill.begin("direction"))
    assert reason == "not_available" and "zu berichtigen" in message
    assert mill.pages["direction"] == "open" and len(mill.fixes) == 3


def test_a_finished_page_does_not_begin_by_itself(mill: Mill) -> None:
    mill.done_before("drives")

    reason, message = _refusal(lambda: mill.begin("switches"))

    assert reason == "not_available" and "fehlt nichts mehr" in message


def test_whoever_begins_again_or_skips_drops_the_correction(mill: Mill) -> None:
    """Was dazu gefunden war, hat er gerade angezweifelt."""
    _with_two_corrections(mill)
    mill.press("x-home")
    mill.current[20] = False  # Ein Schließer.
    mill.look()
    mill.current[20] = True
    mill.look(7)
    mill.answer("fault.x", "this_switch")
    mill.current[20] = False
    mill.look()
    mill.finish()
    assert len(mill.fixes) == 4

    mill.begin("switches", "switch.x.min")
    assert "axes.x.switches.min.input" not in mill.fixes
    mill.finish()
    mill.skip("fault.x")
    assert set(mill.fixes) == {"axes.x.switches.max.input"}
    mill.commissioning.discard("switch.x.max", "a")
    assert mill.fixes == {}


def _proofs(mill: Mill) -> list[dict[str, object]]:
    return list(mill.commissioning.document()["proofs"])  # type: ignore[call-overload]


def _corrections(mill: Mill) -> list[dict[str, object]]:
    return list(mill.commissioning.document()["corrections"])  # type: ignore[call-overload]
