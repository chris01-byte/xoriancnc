"""Was die Inbetriebnahme am Profil berichtigt: Jeder Entwurf daraus gilt, und keine Berichtigung
überlebt, worauf sie beruht (ADR-0042)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from config.profile_check import check_profile
from core.commissioning.corrections import corrected, with_what_follows
from core.commissioning.proof import Correction, Fix
from core.errors import CommandRejectedError
from tests.commissioning_bench import Mill
from tests.mesa_profiles import closed, load, opened, probe


@pytest.fixture
def mill(tmp_path: Path) -> Mill:
    return Mill.with_card(tmp_path)


def _refusal(call: Callable[[], object]) -> tuple[str, str]:
    with pytest.raises(CommandRejectedError) as refused:
        call()
    return refused.value.reason, str(refused.value.message)


def _document(mill: Mill) -> list[Mapping[str, Any]]:
    return list(mill.commissioning.document()["corrections"])  # type: ignore[call-overload]


def _issues(mill: Mill) -> list[str]:
    """Nenne, was die Prüfung am Entwurf mit allen Berichtigungen bemängelt."""
    fixes = [Fix(one["path"], one["value"], one["before"], one["text"]) for one in _document(mill)]
    issues, _ = check_profile(corrected(mill.profile, fixes))
    return [str(issue) for issue in issues]


# ---- Platz machen --------------------------------------------------------------------------------


def _find(mill: Mill, proof: str, name: str) -> None:
    """Verlangt ist ``proof``, betätigt wird, was laut Profil ``name`` heißt."""
    assert (mill.running or {})["proof"] == proof
    mill.press(name)
    mill.answer(proof, "this_switch")


def test_what_was_skipped_makes_room(mill: Mill) -> None:
    """Der Referenzschalter von Y hängt an der Klemme der Störungsmeldung, und die lässt sich an
    diesem Antrieb nicht auslösen. Danach standen beide an 8, und der Entwurf war ungültig
    (B-448)."""
    mill.done_before("switches")
    mill.begin("switches")
    for name in ("x-min", "x-max", "x-home", "x-fault", "y-min", "y-max"):
        mill.press(name)
    _find(mill, "switch.y.home", "y-fault")
    mill.skip("fault.y", "Der Antrieb hat keinen Testknopf.")
    mill.look()

    assert mill.fixes == {"axes.y.switches.home.input": 8, "axes.y.drive.fault.input": 7}
    assert _issues(mill) == []
    (_, room) = _document(mill)
    assert (room["proof"], room["before"]) == ("switch.y.home", 8)
    assert room["text"] == (
        "Störungsmeldung Y: Eingang 7 statt 8, vermutlich vertauscht. Ob es stimmt, zeigt sich, "
        "wenn er selbst an der Reihe ist."
    )
    # Verworfen wird beides zusammen.
    mill.finish()
    mill.commissioning.discard("switch.y.home", "a")
    assert mill.fixes == {}


def test_what_is_still_to_come_is_asked_all_the_same(mill: Mill) -> None:
    """Drei sind im Kreis vertauscht. Jeder wird gefragt, und ein Entwurf genügt."""
    mill.done_before("switches")
    mill.begin("switches")
    mill.press("x-min")
    mill.press("x-max")
    for proof, name in (
        ("switch.x.home", "x-fault"),
        ("fault.x", "y-home"),
    ):
        _find(mill, proof, name)
    assert _issues(mill) == [], "Auch wenn er jetzt schon den Entwurf will."
    mill.press("y-min")
    mill.press("y-max")
    _find(mill, "switch.y.home", "x-home")

    assert mill.fixes == {
        "axes.x.switches.home.input": 4,
        "axes.x.drive.fault.input": 7,
        "axes.y.switches.home.input": 3,
    }
    assert _issues(mill) == []


def test_everything_that_hangs_together_makes_room_together(tmp_path: Path) -> None:
    """Der Not-Aus hängt an der Klemme, an der laut Plan zwei Endschalter in Reihe liegen."""
    mill = Mill.with_card(tmp_path, axes__x__switches__max=closed(1))
    fixes = with_what_follows(
        mill.profile, [("estop", Fix("safety.estop_feedback.input", 1, 0, "Not-Aus."))]
    )

    assert {fix.path: fix.value for _, fix in fixes} == {
        "safety.estop_feedback.input": 1,
        "axes.x.switches.min.input": 0,
        "axes.x.switches.max.input": 0,
    }
    assert {proof for proof, _ in fixes} == {"estop"}


def test_who_may_share_stays_where_he_is(mill: Mill) -> None:
    """Zwei Endschalter dürfen in Reihe an einem Eingang hängen."""
    found = [("switch.x.min", Fix("axes.x.switches.min.input", 5, 1, ""))]

    assert list(with_what_follows(mill.profile, found)) == found


def test_a_shared_terminal_needs_the_same_contact(tmp_path: Path) -> None:
    mill = Mill.with_card(tmp_path, axes__y__switches__min=opened(5))
    found = [("switch.x.min", Fix("axes.x.switches.min.input", 5, 1, ""))]

    _, (proof, room) = with_what_follows(mill.profile, found)
    assert (proof, room.path, room.value) == ("switch.x.min", "axes.y.switches.min.input", 1)


def test_nobody_gets_a_terminal_that_is_taken(mill: Mill) -> None:
    """Die alte Klemme des einen hat schon ein anderer. Dann bleibt die, die übrig ist."""
    found = [
        ("switch.x.home", Fix("axes.x.switches.home.input", 4, 3, "")),
        ("switch.y.home", Fix("axes.y.switches.home.input", 3, 7, "")),
    ]
    after = {fix.path: fix.value for _, fix in with_what_follows(mill.profile, found)}

    assert after["axes.x.drive.fault.input"] == 7
    issues, _ = check_profile(
        corrected(mill.profile, [fix for _, fix in with_what_follows(mill.profile, found)])
    )
    assert list(issues) == []


def test_two_that_make_room_go_to_two_terminals(mill: Mill) -> None:
    found = [
        ("switch.x.home", Fix("axes.x.switches.home.input", 4, 3, "")),
        ("switch.y.home", Fix("axes.y.switches.home.input", 8, 7, "")),
        ("switch.z.home", Fix("axes.z.switches.home.input", 3, 11, "")),
        ("switch.z.min", Fix("axes.z.switches.min.input", 7, 9, "")),
    ]
    after = {fix.path: fix.value for _, fix in with_what_follows(mill.profile, found)}

    assert {after["axes.x.drive.fault.input"], after["axes.y.drive.fault.input"]} == {9, 11}


def test_two_that_claim_one_terminal_are_left_to_the_check(mill: Mill) -> None:
    """Hier widersprechen sich zwei Antworten. Das sagt die Prüfung des Entwurfs."""
    found = [
        ("switch.x.home", Fix("axes.x.switches.home.input", 20, 3, "")),
        ("switch.y.home", Fix("axes.y.switches.home.input", 20, 7, "")),
    ]

    assert list(with_what_follows(mill.profile, found)) == found


def test_what_is_not_about_a_terminal_needs_no_room(mill: Mill) -> None:
    found = [("direction.x", Fix("axes.x.drive.reverse", True, False, ""))]
    assert list(with_what_follows(mill.profile, found)) == found


# ---- Was wartet ----------------------------------------------------------------------------------


def test_every_answer_of_the_page_gives_a_valid_draft(tmp_path: Path) -> None:
    """Der Taster hängt an der Klemme eines Referenzschalters, und der Not-Aus an der des Tasters.
    Beides zeigt sich auf Seiten, die weit auseinanderliegen."""
    mill = Mill.with_card(tmp_path, probe=probe(closed(15)))
    mill.done_before("switches")
    mill.begin("switches", "switch.x.home")
    _find(mill, "switch.x.home", "probe")

    assert mill.fixes == {"axes.x.switches.home.input": 15, "probe.input.input": 3}
    assert _issues(mill) == []


# ---- Worauf sie beruhen --------------------------------------------------------------------------


def _swap_the_ends(mill: Mill) -> None:
    mill.drive("x")
    mill.begin("homing", "stop.x.max")
    mill.drive_onto("x", 1.0, "x-min")
    mill.answer("stop.x.max", "as_shown")
    assert set(mill.fixes) == {"axes.x.switches.min.input", "axes.x.switches.max.input"}
    mill.finish()
    mill.pressed.clear()
    mill.look()


@pytest.mark.parametrize("how", ["reversed", "doubted", "discarded", "at the next switch"])
def test_in_doubt_about_the_direction_the_ends_are_open_again(mill: Mill, how: str) -> None:
    """# SAFETY: Der Antrieb lief verkehrt, die Enden stimmten, und er sagte trotzdem „Ja, wie der
    Pfeil“. Danach kam „Andersherum“ dazu. Mit beidem zusammen waren die Enden im neuen Profil
    vertauscht (B-444)."""
    mill.done_before("spindle")
    _swap_the_ends(mill)
    if how == "discarded":
        mill.commissioning.discard("direction.x", "a")
    elif how == "at the next switch":
        mill.drive("x")
        mill.begin("homing", "stop.x.home")
        mill.drive_onto("x", 1.0, "x-home", goes_off=False)
        mill.answer("stop.x.home", "reversed")
    else:
        mill.drive("x")
        mill.begin("direction", "direction.x")
    if how == "reversed":
        mill.drive("x", 1.0)
        mill.answer("direction.x", "reversed")

    turned = {"axes.x.drive.reverse": True}
    assert mill.fixes == (turned if how in {"reversed", "at the next switch"} else {})
    assert mill.state("direction.x") == "open"


def test_another_axis_keeps_what_was_found(mill: Mill) -> None:
    mill.done_before("spindle")
    _swap_the_ends(mill)
    mill.commissioning.discard("direction.y", "a")

    assert len(mill.fixes) == 2


def test_a_correction_lapses_with_a_value_it_would_change(tmp_path: Path, mill: Mill) -> None:
    """Jemand nimmt inzwischen unter „Angaben“ einen der beiden Endschalter heraus. Danach stand auf
    keiner Seite der Inbetriebnahme noch etwas (B-445)."""
    mill.done_before("spindle")
    _swap_the_ends(mill)
    other = Mill(load(tmp_path, axes__x__switches__min=None), mill.proofs, mill.corrections)

    assert other.fixes == {} and other.waits == set()
    assert other.state("stop.x.max") == "open"
    other.drive("x")
    other.begin("homing")
    assert (other.running or {})["proof"] == "stop.x.max"


@pytest.mark.parametrize(
    ("path", "before"),
    [
        ("axes.x.drive.fault.input", 5),
        ("axes.q.drive.reverse", False),
        ("probe.input.input", 15),
        ("axes.x.switches.min.contact", "normally_open"),
    ],
)
def test_only_what_still_stands_there_can_be_corrected(
    tmp_path: Path, path: str, before: float | str
) -> None:
    profile = load(tmp_path)
    basis = next(
        item.basis for item in Mill(profile).commissioning._items.values() if item.id == "estop"
    )
    fixes = (
        Fix("safety.estop_feedback.input", 4, 0, "Not-Aus: Eingang 4 statt 0."),
        Fix(path, 20, before, ""),
    )

    other = Mill(profile, {}, {"estop": Correction(fixes, basis)})

    assert other.fixes == {}


# ---- Enden, die sich nicht einfach tauschen lassen -----------------------------------------------


@pytest.mark.parametrize("is_shared", [False, True])
def test_the_reference_switch_goes_only_where_it_may_hang(tmp_path: Path, is_shared: bool) -> None:
    """X minus ist zugleich Referenzschalter, und X plus liegt vielleicht in Reihe mit Y plus. Nach
    dem Tausch hing die Referenz mit an Y, und das ist verboten (B-448). Sie bleibt, wo sie sich
    gezeigt hat, und X sucht sie nach der anderen Seite."""
    changes: dict[str, object] = {"axes__x__switches__home": closed(1)}
    if is_shared:
        changes["axes__y__switches__max"] = closed(2)
    mill = Mill.with_card(tmp_path, **changes)
    mill.done_before("homing")
    mill.drive("x")
    mill.begin("homing", "stop.x.max")
    mill.drive_onto("x", 1.0, "x-min")
    mill.answer("stop.x.max", "as_shown")

    assert mill.fixes == {
        "axes.x.switches.min.input": 2,
        "axes.x.switches.max.input": 1,
        "axes.x.homing.direction": "plus",
    }
    assert _issues(mill) == []


@pytest.mark.parametrize("is_shared", [False, True])
def test_z_goes_on_searching_upwards(tmp_path: Path, is_shared: bool) -> None:
    """# SAFETY: Nach unten steckte das Werkzeug zuerst im Tisch. Oben sitzt auch ein Schalter, und
    der kann beides sein. Nur wenn er mit einer anderen Achse zusammenhängt, geht das nicht, und
    dann warnt die Prüfung davor."""
    changes: dict[str, object] = {"axes__z__switches__home": closed(10)}
    if is_shared:
        changes["axes__y__switches__max"] = closed(9)
    mill = Mill.with_card(tmp_path, **changes)
    mill.done_before("homing")
    mill.drive("z")
    mill.begin("homing", "stop.z.min")
    mill.drive_onto("z", -1.0, "z-max")
    mill.answer("stop.z.min", "as_shown")

    ends = {"axes.z.switches.min.input": 10, "axes.z.switches.max.input": 9}
    up: dict[str, object] = {"axes.z.switches.home.input": 9}
    down: dict[str, object] = {"axes.z.homing.direction": "minus"}
    assert mill.fixes == {**ends, **(down if is_shared else up)}
    assert _issues(mill) == []


@pytest.mark.parametrize("home_is", ["proven", "found", "open"])
def test_with_the_ends_mixed_up_the_search_turns_round_too(tmp_path: Path, home_is: str) -> None:
    """Er steht hinter der Maschine und verwechselt die Enden von X. Der Referenzschalter hängt mit
    einem davon zusammen, und der Entwurf war danach ungültig: gesucht nach minus, angeschlossen mit
    X plus."""
    mill = Mill.with_card(tmp_path, axes__x__switches__home=closed(1))
    mill.done_before("switches")
    near = "x-min"  # So heißt der, an dem auch der Referenzschalter hängt.
    if home_is == "found":
        mill.broken.add(1)
        mill.current[24] = True

    def press_the_near_one() -> None:
        if home_is != "found":
            mill.press(near)
            return
        mill.current[24] = False
        mill.look(7)
        mill.current[24] = True
        mill.look()

    mill.begin("switches")
    mill.press("x-max")
    mill.answer("switch.x.min", "this_switch")
    press_the_near_one()
    mill.answer("switch.x.max", "this_switch")
    assert (mill.running or {})["proof"] == "switch.x.home"
    fixes: dict[str, object] = {"axes.x.switches.min.input": 2}
    if home_is == "found":
        press_the_near_one()
        mill.answer("switch.x.home", "this_switch")
        fixes |= {"axes.x.switches.max.input": 24, "axes.x.switches.home.input": 24}
    else:
        fixes |= {"axes.x.switches.max.input": 1}
    if home_is == "proven":
        press_the_near_one()
        assert mill.state("switch.x.home") == "proven"

    assert mill.fixes == {**fixes, "axes.x.homing.direction": "plus"}
    assert _issues(mill) == []


def test_where_the_reference_switch_has_shown_it_stays(mill: Mill) -> None:
    """X plus hängt mit ihm zusammen an 3, und im Plan steht 2. Beide haben sich dort gezeigt."""
    mill.done_before("switches")
    mill.begin("switches")
    mill.press("x-min")
    mill.press("x-home")
    mill.answer("switch.x.max", "this_switch")
    mill.press("x-home")
    assert mill.state("switch.x.home") == "proven"

    assert mill.fixes == {"axes.x.switches.max.input": 3, "axes.x.homing.direction": "plus"}
    assert _issues(mill) == []


def test_as_long_as_nobody_has_pressed_it_it_may_be_the_one_that_is_wrong(mill: Mill) -> None:
    """X plus hängt an der Klemme des Referenzschalters, und der ist noch nicht dran gewesen. Will
    jemand jetzt schon den Entwurf, ist er eher vertauscht, als dass er am anderen Ende säße."""
    found = [("switch.x.max", Fix("axes.x.switches.max.input", 3, 2, ""))]

    unknown = {fix.path: fix.value for _, fix in with_what_follows(mill.profile, found)}
    known = with_what_follows(mill.profile, found, {"axes.x.switches.home"})

    assert unknown == {"axes.x.switches.max.input": 3, "axes.x.switches.home.input": 2}
    assert {fix.path: fix.value for _, fix in known} == {
        "axes.x.switches.max.input": 3,
        "axes.x.homing.direction": "plus",
    }


# ---- Vom Endschalter weg -------------------------------------------------------------------------


@pytest.mark.parametrize("found", ["ends", "direction", "home", "other axis", None])
def test_nobody_is_sent_deeper_onto_a_switch(mill: Mill, found: str | None) -> None:
    """# SAFETY: Die Enden waren schon als vertauscht erkannt, und „Vom Endschalter wegfahren“ fuhr
    X trotzdem mit jedem Druck einen Millimeter tiefer hinein (B-447)."""
    mill.done_before("spindle")
    if found in {"ends", "other axis"}:
        _swap_the_ends(mill)
    elif found == "direction":
        mill.drive("x")
        mill.begin("direction", "direction.x")
        mill.drive("x", 1.0)
        mill.answer("direction.x", "reversed")
    elif found == "home":
        mill.drive("x")
        mill.begin("homing", "stop.x.home")
        mill.drive_onto("x", 1.0, "x-home", goes_off=False)
        mill.answer("stop.x.home", "as_shown")
        assert set(mill.fixes) == {"axes.x.homing.direction"}

    axis = "y" if found == "other axis" else "x"
    if found in {"ends", "direction"}:
        reason, message = _refusal(lambda: mill.commissioning.require_a_way_off("x"))
        assert reason == "not_available"
        assert "tiefer hinein" in message and "von Hand wegdrehen" in message
    else:
        mill.commissioning.require_a_way_off(axis)  # type: ignore[arg-type]
