"""Inbetriebnahme, solange jemand die Hände in der Maschine hat: Wann sie gesperrt bleibt, was ein
Not-Aus dazwischen bedeutet und was ein Schalter sagt, den schon jemand hielt (ADR-0042)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from config.inputs import uses_by_input
from core.errors import CommandRejectedError
from tests.commissioning_bench import Mill
from tests.mesa_profiles import closed, opened, probe, toolsetter

FAULTS = ("x-fault", "y-fault", "z-fault", "spindle-fault")


@pytest.fixture
def mill(tmp_path: Path) -> Mill:
    return Mill.with_card(tmp_path)


def _refusal(call: Callable[[], object]) -> tuple[str, str]:
    with pytest.raises(CommandRejectedError) as refused:
        call()
    return refused.value.reason, str(refused.value.message)


def _enabling(mill: Mill) -> Callable[[], None]:
    return lambda: mill.commissioning.require_nobody_inside("Einschalten")


def _asked(mill: Mill) -> tuple[object, str | None]:
    return (mill.running or {}).get("proof"), mill.step


# ---- Gesperrt, bis er fertig ist -----------------------------------------------------------------


def test_after_the_last_item_his_hand_is_still_in_there(mill: Mill) -> None:
    """# SAFETY: Kaum war der Schalter losgelassen, nahm der Service „Einschalten“ und die
    Referenzfahrt von einem zweiten Gerät an (B-435)."""
    mill.done_before("drives")
    mill.begin("switches", "switch.x.min")
    mill.press("x-min")

    assert mill.state("switch.x.min") == "proven" and mill.pages["switches"] == "done"
    assert _asked(mill) == (None, "done") and (mill.running or {})["hint"] is None
    mill.look(50)
    reason, message = _refusal(_enabling(mill))
    assert reason == "busy" and "dort „Prüfen beenden“ gedrückt ist" in message
    assert _refusal(lambda: mill.finish(client="b"))[0] == "busy"

    mill.finish()
    assert mill.running is None
    mill.commissioning.require_nobody_inside("Einschalten")


@pytest.mark.parametrize("page", ["card", "estop", "switches"])
def test_a_device_that_is_gone_leaves_the_machine_locked(mill: Mill, page: str) -> None:
    """# SAFETY: Ein Tablet geht schlafen, während jemand Drähte abzieht. Danach konnte am anderen
    Gerät jeder einschalten (B-435)."""
    mill.done_before(page)
    mill.begin(page)
    commissioning = mill.commissioning
    commissioning.client_disconnected("b")
    assert mill.step not in {None, "abandoned"}

    commissioning.client_disconnected("a")

    assert mill.step == "abandoned" and (mill.running or {})["hint"] is None
    reason, message = _refusal(_enabling(mill))
    assert reason == "busy" and "ist nicht mehr verbunden" in message
    assert "nachsehen, ob noch jemand in die Maschine fasst" in message
    for client in ("a", "b"):
        # Auch wer sich neu verbindet, sagt zuerst, dass niemand mehr hineinfasst.
        refused = _refusal(lambda client=client: mill.begin(page, client=client))
        assert refused[0] == "busy" and "nicht mehr verbunden" in refused[1]
    mill.finish(client="b")
    assert mill.running is None
    mill.commissioning.require_nobody_inside("Einschalten")


def test_nothing_counts_while_nobody_reads_what_is_asked(mill: Mill) -> None:
    mill.done_before("switches")
    mill.begin("switches")
    mill.commissioning.client_disconnected("a")

    mill.press("x-min")

    assert mill.state("switch.x.min") == "open"
    assert ((mill.running or {})["tripped"], mill.step) == (None, "abandoned")
    refused = _refusal(lambda: mill.answer("switch.x.min", "inverted", client="b"))
    assert refused[0] == "busy"


def test_where_something_drives_it_ends_with_the_device(mill: Mill) -> None:
    """Dort endet mit der Verbindung auch der Einrichtbetrieb."""
    mill.done_before("direction")
    mill.drive("x")
    mill.begin("direction")

    mill.commissioning.client_disconnected("a")

    assert mill.running is None


def test_a_restart_of_the_control_does_not_open_the_machine(mill: Mill) -> None:
    """# SAFETY: Neu gestartet wird nach jedem Netzwerkkabel, das abgezogen war. Die Hand steckt
    dann noch im Schrank."""
    mill.done_before("drives")
    mill.begin("switches", "switch.x.min")
    again = Mill(mill.profile, mill.proofs, mill.corrections)
    again.commissioning.go_on_from(mill.commissioning)
    again.look(5)

    assert _asked(again) == (None, "done")
    assert _refusal(_enabling(again))[0] == "busy"
    assert _refusal(lambda: again.finish(client="b"))[0] == "busy"
    again.commissioning.client_disconnected("a")
    assert again.step == "abandoned"
    again.finish(client="b")
    assert again.running is None


def test_a_restart_does_not_go_on_where_something_drives(mill: Mill) -> None:
    mill.done_before("direction")
    mill.drive("x")
    mill.begin("direction")
    again = Mill(mill.profile, mill.proofs)

    again.commissioning.go_on_from(mill.commissioning)

    assert again.running is None


def test_the_cable_ends_only_when_he_says_so(mill: Mill) -> None:
    mill.begin("card")
    mill.link, mill.lost_card = "failed", True
    mill.look(5)

    assert mill.step == "done" and _refusal(_enabling(mill))[0] == "busy"
    mill.finish()
    assert mill.running is None


# ---- Ein Not-Aus dazwischen ----------------------------------------------------------------------


def _press_the_estop(mill: Mill, *, later: int = 0) -> None:
    """Er nimmt den Antrieben den Strom, und ihre Meldungen fallen ab, manche erst nach einer
    Weile."""
    mill.pressed.add("estop")
    mill.activity = "estop"
    mill.look(later)
    mill.pressed |= set(FAULTS)
    mill.look(5)


def _release_the_estop(mill: Mill, *, starts_within: int = 15) -> None:
    """Die Antriebe laufen erst nach einer Weile wieder."""
    mill.pressed.discard("estop")
    mill.activity = "off"
    mill.look(starts_within)
    mill.pressed -= set(FAULTS)
    mill.look(2)


def _at_the_wires(mill: Mill) -> Mill:
    mill.done_before("drives")
    for name in [name for name in mill.proofs if name.startswith("wire.")]:
        del mill.proofs[name]
    mill.begin("switches")
    assert mill.step == "pull_wires"
    return mill


@pytest.mark.parametrize("later", [0, 1, 20])
def test_the_estop_proves_no_wire(mill: Mill, later: int) -> None:
    """# SAFETY: Gedrückt und entriegelt, und vier Drähte galten als geprüft, die niemand angefasst
    hatte (B-438)."""
    _at_the_wires(mill)

    _press_the_estop(mill, later=later)
    assert _asked(mill) == (None, "release_estop")
    _release_the_estop(mill)
    assert mill.step == "wait"
    mill.look(30)

    assert mill.step == "pull_wires"
    assert {mill.state(f"wire.{number}") for number in range(1, 15) if number != 13} == {"open"}
    mill.pull(4)
    assert mill.state("wire.4") == "proven"


def test_a_wire_pulled_before_the_estop_has_to_go_once_more(mill: Mill) -> None:
    """Was davor zu sehen war, gilt nicht mehr: Vielleicht steckt dahinter schon der Not-Aus."""
    _at_the_wires(mill)
    mill.broken.add(1)
    mill.look()
    _press_the_estop(mill)
    _release_the_estop(mill)
    mill.broken.clear()
    mill.look(40)

    assert mill.step == "pull_wires" and mill.state("wire.1") == "open"


def test_with_the_estop_pressed_no_switch_counts(mill: Mill) -> None:
    """# SAFETY: Vor dieser Seite schiebt jemand die Achsen weg, und dafür ist der Not-Aus gedrückt.
    Nach dem Entriegeln stand da „Das war Endschalter X minus: Eingang 0 ins Profil“, und niemand
    hatte etwas betätigt (B-442)."""
    mill.done_before("switches")
    _press_the_estop(mill)
    mill.commissioning.begin("switches", "AB", "a", None, mill.view)
    assert mill.step == "release_estop", "Auch in den ersten Zehntelsekunden."
    mill.look()
    running = mill.running or {}
    assert (running["proof"], running["step"]) == ("switch.x.min", "release_estop")
    assert (running["tripped"], running["hint"], running["other_terminal"]) == (None, None, None)

    mill.press("x-min", times=8)
    assert mill.state("switch.x.min") == "open" and mill.step == "release_estop"
    refused = _refusal(lambda: mill.answer("switch.x.min", "this_switch", terminal=0))
    assert refused == ("not_available", "Dieser Punkt ist gerade nicht dran.")

    _release_the_estop(mill)
    assert mill.step == "wait"
    mill.press("x-min", times=5)
    assert mill.state("switch.x.min") == "open", "So lange zählt noch nichts."
    mill.look(30)
    running = mill.running or {}
    assert (running["step"], running["other_terminal"], running["hint"]) == ("trip", None, None)
    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven"


def test_it_waits_for_slow_drives_but_not_forever(mill: Mill) -> None:
    """Ein Servo braucht nach dem Einschalten länger als ein Schrittmotor. Meldet einer danach
    immer noch eine Störung, hat er wirklich eine."""
    mill.done_before("switches")
    _press_the_estop(mill)
    mill.begin("switches", "fault.x")
    _release_the_estop(mill, starts_within=70)
    assert mill.step == "wait", "Eben hat sich noch etwas geändert."
    mill.look(10)
    assert (mill.step, (mill.running or {})["hint"]) == ("trip", None)

    _press_the_estop(mill)
    mill.pressed.discard("estop")
    mill.look(95)
    assert mill.step == "wait"
    mill.look(10)
    assert mill.step == "already" and "schon eine Störung an" in mill.hint()


def test_it_waits_a_while_even_if_every_drive_seems_to_run(tmp_path: Path) -> None:
    """Im Profil stehen Schließer, angeschlossen sind Öffner. Ohne Strom scheint keiner eine Störung
    zu haben, und ihr Anlaufen sah danach aus wie ein Druck."""
    faults = {
        f"axes__{axis}__drive__fault": opened(at) for axis, at in (("x", 4), ("y", 8), ("z", 12))
    }
    mill = Mill.with_card(tmp_path, **faults)
    mill.done_before("switches")
    mill.pressed.add("estop")
    mill.activity = "estop"
    mill.begin("switches")
    mill.pressed.discard("estop")
    mill.activity = "off"
    mill.look(15)
    mill.current.update(dict.fromkeys((4, 8, 12), True))
    mill.look(90)

    running = mill.running or {}
    assert (running["step"], running["other_terminal"], running["hint"]) == ("trip", None, None)


def test_it_waits_until_nothing_changes_any_more(mill: Mill) -> None:
    """Steht im Profil die falsche Kontaktart, sieht ein laufender Antrieb wie eine Störung aus und
    einer ohne Strom wie keine. Dann hilft nur, dass nichts mehr geschieht."""
    mill.done_before("switches")
    _press_the_estop(mill)
    mill.begin("switches")
    mill.pressed.discard("estop")
    mill.pressed -= set(FAULTS[1:])
    mill.look(28)
    mill.pressed.discard("x-fault")
    mill.look(5)

    assert mill.step == "wait"
    mill.look(8)
    assert mill.step == "trip"


def test_the_estop_itself_is_no_hindrance_on_its_page(mill: Mill) -> None:
    """Dort geht es um ihn."""
    mill.done_before("estop")
    mill.begin("estop")
    mill.pressed.add("estop")
    mill.look()

    assert mill.step == "clear"


def test_after_a_failure_of_the_control_nothing_counts_at_first(mill: Mill) -> None:
    """# SAFETY: Ohne Karte stehen im Status nur Platzhalter, und damit meldet sich jeder
    Öffner (B-437)."""
    mill.done_before("switches")
    mill.begin("switches")
    mill.current.update(dict.fromkeys(range(32), False))
    mill.link, mill.lost_card = "failed", True
    mill.look(10)
    assert mill.state("switch.x.min") == "open" and mill.step == "wait"
    assert (mill.running or {})["hint"] is None

    mill.current.clear()
    mill.link, mill.lost_card = "connected", False
    mill.look()
    assert mill.step == "wait", "Auch die Klemmen hatten vielleicht keinen Strom."
    mill.look(40)

    assert _asked(mill) == ("switch.x.min", "trip") and mill.state("switch.x.min") == "open"
    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven"


# ---- Schon beim Beginnen betätigt ----------------------------------------------------------------


def test_a_finger_that_was_there_too_early_turns_nothing_round(mill: Mill) -> None:
    """# SAFETY: Er hielt den Schalter schon, ließ los und drückte noch einmal. Die Taste „Jemand
    drückt ihn gerade“ stimmte jetzt für ihn, und aus dem Öffner wurde ein Schließer (B-439)."""
    mill.done_before("switches")
    mill.pressed.add("x-min")
    mill.begin("switches")
    assert mill.step == "already"

    mill.pressed.clear()
    mill.look(8)
    assert (mill.step, (mill.running or {})["tripped"]) == ("answer", False)
    assert "Betätigt ihn gerade jemand, meldet er sich umgekehrt." in mill.hint()
    mill.pressed.add("x-min")
    mill.look(8)
    # Gefragt ist jetzt nach dem Gegenteil.
    assert (mill.step, (mill.running or {})["tripped"]) == ("answer", True)
    assert "Betätigt ihn gerade niemand" in mill.hint()

    mill.pressed.clear()
    mill.look(8)
    mill.begin("switches", "switch.x.min")
    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven" and mill.fixes == {}


def test_a_wrong_answer_to_it_never_comes_to_rest(mill: Mill) -> None:
    """Niemand drückt ihn, und er behauptet es. Dann wartet der Service vergeblich darauf, dass er
    losgelassen wird, und ins Profil kommt davon nichts."""
    mill.done_before("switches")
    mill.pressed.add("x-min")
    mill.begin("switches")
    mill.pressed.clear()
    mill.look(8)

    mill.answer("switch.x.min", "inverted")
    assert mill.step == "clear" and mill.fixes == {}
    mill.look(40)

    assert mill.step == "clear" and mill.fixes == {}
    assert "war er schon beim Beginnen ausgelöst" in mill.hint()
    mill.begin("switches", "switch.x.min")
    mill.press("x-min")
    assert mill.state("switch.x.min") == "proven"


def test_nor_does_one_at_a_free_terminal(mill: Mill) -> None:
    """X minus hängt als Öffner an 24. Weil ihn beim Beginnen schon jemand hielt, sah er aus wie ein
    Schließer, und danach stand da für immer „wieder loslassen“."""
    mill.done_before("switches")
    mill.broken.add(1)
    mill.current[24] = False
    mill.begin("switches")
    mill.current[24] = True
    mill.look(8)
    mill.answer("switch.x.min", "this_switch")
    mill.look(40)

    assert mill.step == "clear" and mill.fixes == {}
    assert "ohne ihn zu berühren" in mill.hint()
    mill.begin("switches", "switch.x.min")
    mill.current[24] = False
    mill.look(8)
    mill.answer("switch.x.min", "this_switch")
    mill.current[24] = True
    mill.look()
    assert mill.fixes == {"axes.x.switches.min.input": 24}


def test_a_fault_may_take_longer_to_go(mill: Mill) -> None:
    """Ein Antrieb ohne Strom läuft erst nach einer Weile wieder. Von einem Finger redet da
    niemand."""
    mill.done_before("drives")
    mill.current[20] = True
    mill.begin("switches", "fault.x")
    mill.current[20] = False
    mill.look(8)
    mill.answer("fault.x", "this_switch")
    mill.look(40)

    assert mill.step == "clear" and "Sie liegt noch an." in mill.hint()
    mill.current[20] = True
    mill.look()
    assert mill.fixes == {"axes.x.drive.fault.input": 20}


def test_a_fault_the_wrong_way_round_is_told_in_its_own_words(mill: Mill) -> None:
    mill.done_before("drives")
    mill.current[4] = False  # Im Profil steht ein Öffner.
    mill.begin("switches", "fault.x")
    assert mill.step == "already" and "schon eine Störung an" in mill.hint()
    mill.current[4] = True
    mill.look(8)
    assert "Hat er gerade eine, meldet er sie umgekehrt." in mill.hint()
    mill.current[4] = False
    mill.look(8)
    assert "Läuft der Antrieb gerade ohne Störung, meldet er sie umgekehrt." in mill.hint()

    mill.answer("fault.x", "inverted")
    assert mill.fixes == {"axes.x.drive.fault.contact": "normally_open"}


def test_the_next_one_waits_until_this_one_is_released(tmp_path: Path) -> None:
    """# SAFETY: X minus und X plus sind Schließer an einem Eingang, im Profil stehen Öffner. Mit
    dem Loslassen von X minus galt X plus als nachgewiesen, mit der falschen Kontaktart (B-440)."""
    mill = Mill.with_card(tmp_path, axes__x__switches__max=closed(1))
    mill.done_before("switches")
    mill.current[1] = False
    mill.begin("switches")
    mill.current[1] = True  # Er drückt X minus.
    mill.look(7)
    mill.answer("switch.x.min", "inverted")
    assert _asked(mill) == ("switch.x.min", "clear") and mill.fixes == {}

    mill.current[1] = False
    mill.look()

    # Für beide gilt dieselbe Kontaktart, sonst wäre der Entwurf ungültig. X plus wartet auf ihn.
    assert mill.fixes == {
        "axes.x.switches.min.contact": "normally_open",
        "axes.x.switches.max.contact": "normally_open",
    }
    assert _asked(mill) == ("switch.x.home", "trip")
    assert mill.state("switch.x.max") == "open" and "switch.x.max" in mill.waits


@pytest.mark.parametrize("looks", [6, 7, 8])
def test_where_it_begins_anew_everything_is_from_one_look(mill: Mill, looks: int) -> None:
    """# SAFETY: Losgelassen in genau diesem Augenblick galt er als von Anfang an ausgelöst, und der
    nächste Druck bot „umgekehrt“ an (B-441)."""
    mill.done_before("switches")
    mill.begin("switches")
    mill.pressed |= {"x-min", "x-home"}
    mill.look(8)
    mill.pressed = {"x-min"}
    mill.look(looks)
    mill.pressed.clear()
    mill.look(10)
    if mill.step == "answer":
        # Er hat wirklich von hier aus gesehen losgelassen, und das fragt er.
        assert (mill.running or {})["tripped"] is False
        mill.begin("switches", "switch.x.min")
    assert mill.step == "trip"
    mill.press("x-min", times=8)
    assert mill.state("switch.x.min") == "proven"


@pytest.mark.parametrize("looks", range(4, 10))
def test_it_does_not_begin_anew_with_a_twitch(mill: Mill, looks: int) -> None:
    """Sonst gälte das Zucken als Ruhe, und danach meldete sich dort für immer etwas."""
    mill.done_before("switches")
    mill.begin("switches")
    mill.pressed |= {"x-min", "x-home"}
    mill.look(8)
    mill.pressed = {"x-home"}
    mill.look(looks)
    mill.current[20] = True
    mill.look(1)
    mill.current[20] = False
    mill.look(8)

    mill.press("x-min")

    assert mill.state("switch.x.min") == "proven"


@pytest.mark.parametrize("looks", [6, 7, 8])
def test_nor_does_a_wrong_contact_slip_through_there(mill: Mill, looks: int) -> None:
    """# SAFETY: Anders herum kam so einer bis zum Ende der Seite durch (B-441). Hielt er ihn genau
    dann, als es von vorn begann, zeigt es sich erst dort."""
    mill.done_before("drives")
    mill.current[1] = False
    mill.begin("switches", "switch.x.min")
    mill.current[1] = True
    mill.pressed.add("x-home")
    mill.look(8)
    mill.pressed.clear()
    mill.look(looks)
    mill.current[1] = False
    mill.look(10)
    for flows in (True, False):
        mill.current[1] = flows
        mill.look(8)
    assert mill.step == ("done" if looks > 6 else "answer")
    assert "Endschalter X minus" in mill.hint() or looks == 6
    mill.finish()

    assert mill.state("switch.x.min") == "open"


# ---- Am Ende einer Seite -------------------------------------------------------------------------


def test_the_estop_at_the_end_of_the_page_takes_no_proof_away(mill: Mill) -> None:
    """Die Störungsmeldungen aller Antriebe waren danach wieder offen, und niemand sagte
    warum (B-443)."""
    mill.done_before("drives")
    del mill.proofs["wire.11"]
    mill.begin("switches")
    mill.pull(11)
    assert mill.step == "done"

    _press_the_estop(mill)
    assert mill.step == "done" and (mill.running or {})["hint"] is None
    mill.finish()

    assert mill.pages["switches"] == "done"


def test_a_probe_that_is_put_away_is_told_before_it_counts(tmp_path: Path) -> None:
    """Er war geprüft und lag schon im Schrank. Am Ende fehlte sein Nachweis wortlos (B-443)."""
    feelers = {"probe": probe(closed(15)), "toolsetter": toolsetter(opened(16))}
    mill = Mill.with_card(tmp_path, **feelers)
    mill.done_before("probes")
    mill.begin("probes")
    mill.press("probe")
    mill.press("toolsetter")
    mill.pull(15)
    assert mill.step == "done" and (mill.running or {})["hint"] is None

    mill.broken.add(15)
    mill.look()
    assert "Es meldet sich aber noch: Taster." in mill.hint()
    assert "ausgesteckt" in mill.hint() and mill.state("switch.probe") == "proven"
    mill.broken.clear()
    mill.look()
    assert (mill.running or {})["hint"] is None
    mill.broken.add(15)
    mill.look()
    mill.finish()

    assert mill.state("switch.probe") == "open" and mill.state("switch.toolsetter") == "proven"


def test_a_correction_has_to_fit_what_is_at_rest_then(mill: Mill) -> None:
    """# SAFETY: Ein Finger beim Beginnen macht aus dem Öffner an 24 einen Schließer. Spätestens am
    Ende hält ihn niemand mehr, und dann passt die Berichtigung nicht."""
    mill.done_before("drives")
    mill.current[24] = False
    mill.begin("switches", "switch.x.min")
    mill.current[24] = True
    mill.look(8)
    assert (mill.running or {})["other_terminal"] == 24
    mill.current[24] = False  # Er drückt noch einmal, und es sieht aus wie Ruhe.
    mill.look()
    mill.answer("switch.x.min", "this_switch")
    assert mill.fixes["axes.x.switches.min.contact"] == "normally_open"
    assert mill.step == "done"

    mill.current[24] = True
    mill.look()
    assert "Es meldet sich aber noch: Endschalter X minus." in mill.hint()
    mill.finish()

    assert mill.fixes == {} and mill.state("switch.x.min") == "open"


def test_what_is_right_stays_at_the_end(mill: Mill) -> None:
    mill.done_before("drives")
    mill.current[24] = False
    mill.begin("switches", "switch.x.min")
    mill.current[24] = True
    mill.look(8)
    mill.answer("switch.x.min", "this_switch")
    mill.current[24] = False
    mill.look()
    assert mill.step == "done" and (mill.running or {})["hint"] is None
    mill.finish()

    assert mill.fixes == {
        "axes.x.switches.min.input": 24,
        "axes.x.switches.min.contact": "normally_open",
    }


def test_everything_on_one_terminal_is_looked_at(tmp_path: Path) -> None:
    """Auch an der kleinen Karte, wo sich die Endschalter einer Achse einen Eingang teilen."""
    mill = Mill.with_card(tmp_path, "7i96s")
    mill.done_before("drives")
    number = mill.profile.axes["x"].switches["min"].input
    names = [use.label for use in uses_by_input(mill.profile)[number]]
    assert names == ["Endschalter X minus", "Endschalter X plus"]
    mill.begin("switches", "switch.y.min")
    mill.press("y-min")
    mill.current[number] = False
    mill.look()

    assert "Endschalter X minus und Endschalter X plus." in mill.hint()
