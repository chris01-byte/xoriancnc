"""Einzelne Angaben in einem Profil ändern, ohne den Rest anzufassen (ADR-0042)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from config import profile_text
from config.profile import ProfileValidationError, load_profile
from config.profile_text import EMPTY_PROFILE, ProfileTextError, changed, given

TEMPLATE = Path(__file__).parents[2] / "profiles" / "vorlage-mesa.toml"
SIMULATOR = TEMPLATE.with_name("sim.toml")
HEAD = "profile_version = 2\n\n"


def _closed(number: int) -> dict[str, object]:
    return {"input": number, "contact": "normally_closed"}


def _difference(before: str, after: str) -> tuple[list[str], list[str]]:
    """Nenne die Zeilen, die weg sind, und die neuen."""
    old, new = before.splitlines(), after.splitlines()
    return [line for line in old if line not in new], [line for line in new if line not in old]


def test_an_example_is_no_value() -> None:
    """# SAFETY: Sonst stünden im Assistenten Zahlen, die niemand gemessen hat."""
    found = given(TEMPLATE.read_text("utf-8")).values

    assert found["profile_version"] == 2
    assert found["machine"] == {}
    assert found["controller"] == {"type": "mesa"}
    assert found["axes"]["x"]["travel_min_mm"] == 0.0
    assert "travel_max_mm" not in found["axes"]["x"]
    assert found["axes"]["x"]["switches"] == {}
    assert found["axes"]["x"]["drive"] == {"type": "step_dir", "channel": 0}


def test_one_value_changes_one_line() -> None:
    text = TEMPLATE.read_text("utf-8")

    after = changed(text, [("axes.x.travel_max_mm", 412.5)])

    gone, new = _difference(text, after)
    assert gone == ["travel_max_mm = 400.0        # TODO gemessener Verfahrweg"]
    assert new == ["travel_max_mm = 412.5"]
    assert given(after).values["axes"]["x"]["travel_max_mm"] == 412.5


def test_a_confirmed_example_loses_its_mark_only() -> None:
    """Auch wer genau den Beispielwert braucht, hat ihn damit angegeben."""
    text = TEMPLATE.read_text("utf-8")
    after = changed(text, [("axes.y.drive.pulse_ns", 5000), ("axes.y.switches.min", _closed(5))])

    _, new = _difference(text, after)
    assert new == ["pulse_ns = 5000", 'min = { input = 5, contact = "normally_closed" }']
    assert given(after).values["axes"]["y"]["drive"]["pulse_ns"] == 5000
    assert "pulse_ns" not in given(after).values["axes"]["x"]["drive"], "danach hat niemand gefragt"


def test_half_an_answer_confirms_no_example() -> None:
    """# SAFETY: Wer die Klemme nennt, hat zum Kontakt daneben nichts gesagt."""
    text = TEMPLATE.read_text("utf-8")
    after = changed(text, [("axes.x.switches.min.input", 7)])

    assert given(after).values["axes"]["x"]["switches"] == {"min": {"input": 7}}


def test_other_comments_stay() -> None:
    text = f"{HEAD}[axes.x]\na = 1.0 # laut Typenschild TODO prüfen\nother = 2 # so gemessen\n"
    assert changed(text, [("axes.x.a", 3)]) == (
        f"{HEAD}[axes.x]\na = 3 # laut Typenschild\nother = 2 # so gemessen\n"
    )
    after = changed(text, [("axes.x.other", 3)])
    assert "other = 3 # so gemessen\n" in after and "TODO" in after


def test_sections_come_and_go() -> None:
    text = TEMPLATE.read_text("utf-8")
    after = changed(
        text,
        [
            ("axes.x.switches.home", None),
            ("axes.x.drive.enable", {"output": 4, "inverted": False}),
            ("coolant", None),
            ("parking", {"z_mm": -40, "max_tool_mm": 30}),
            ("probe", {"tool": 99, "input": _closed(15)}),
        ],
    )

    assert "coolant" not in after
    gone, new = _difference(text, after)
    assert 'home = { input = 3, contact = "normally_closed" } # TODO' in gone
    assert new == [
        "enable = { output = 4, inverted = false }",
        "[parking]",
        "z_mm = -40",
        "max_tool_mm = 30",
        "[probe]",
        "tool = 99",
        'input = { input = 15, contact = "normally_closed" }',
    ]
    # Der Hinweis über dem auskommentierten Taster steht noch da.
    assert "Taster in der Spindel und Messtaster auf dem Tisch" in after


def test_a_new_section_stays_above_the_next_heading() -> None:
    """Sonst stünde der Antrieb von X unter der Überschrift von Y."""
    text = f"{HEAD}[axes.x]\na = 1\n\n[axes.x.homing]\nb = 1\n\n# ---- Y ----\n\n[axes.y]\na = 2\n"
    after = changed(text, [("axes.x.drive", {"channel": 0}), ("axes.y.drive.channel", 1)])

    assert after == (
        f"{HEAD}[axes.x]\na = 1\n\n[axes.x.homing]\nb = 1\n\n[axes.x.drive]\nchannel = 0\n\n"
        "# ---- Y ----\n\n[axes.y]\na = 2\n\n[axes.y.drive]\nchannel = 1\n"
    )


def test_an_empty_profile_grows_to_a_whole_one(tmp_path: Path) -> None:
    """Vorbelegt ist nur, was für jede Fräse gilt. Alles andere nennt die Prüfung als fehlend."""
    assert given(EMPTY_PROFILE).values == {
        "profile_version": 2,
        "machine": {},
        "controller": {},
        "axes": {
            "x": {"homing": {"sequence": 1}},
            "y": {"homing": {"sequence": 1}},
            "z": {"travel_max_mm": 0.0, "homing": {"sequence": 0, "direction": "plus"}},
        },
        "spindle": {},
    }
    target = tomllib.loads(SIMULATOR.read_text("utf-8"))

    def leaves(values: dict[str, object], at: str = "") -> list[tuple[str, object]]:
        found = list[tuple[str, object]]()
        for name, value in values.items():
            if isinstance(value, dict) and "fault_texts" not in name:
                found += leaves(value, f"{at}{name}.")
            else:
                found.append((f"{at}{name}", value))
        return found

    text = EMPTY_PROFILE
    for change in leaves(target):
        text = changed(text, [change])
    assert tomllib.loads(text) == target
    path = tmp_path / "new.toml"
    path.write_text(text, "utf-8")
    assert load_profile(path).machine_name == "Simulator"
    assert changed(EMPTY_PROFILE, leaves(target)) == text, "einzeln oder zusammen ist gleich"


@pytest.mark.parametrize(
    ("text", "changes"),
    [
        # So schreibt es kaum jemand, und trotzdem stimmt jeder Wert.
        ('controller = { type = "mesa", ip = "1" }\n', [("controller.type", "sim")]),
        ("axes.x.a = 1\naxes.x.b = 2\n", [("axes.x.a", 3)]),
        ("[axes.x]\na = 1\n[spindle]\nr = 1\n[axes.y]\na = 2\n", [("axes.y.a", 3)]),
        ('[a]\n"0" = "x"\n', [("a.b", 1)]),
        ("[axes.x.switches.min]\ninput = 1\n", [("axes.x.switches.min", _closed(4))]),
    ],
)
def test_unusual_spellings_are_changed_right_or_not_at_all(
    text: str, changes: list[tuple[str, object]]
) -> None:
    """# SAFETY: Mit dem, was dort steht, fährt die Maschine."""
    text = HEAD + text
    target = tomllib.loads(text)
    for dotted, value in changes:
        *above, name = dotted.split(".")
        section = target
        for part in above:
            section = section[part]
        section[name] = value
    try:
        after = changed(text, changes)
    except ProfileTextError as error:
        assert "Expertenmodus" in str(error)
    else:
        assert tomllib.loads(after) == target


def test_nobody_gets_a_text_that_says_something_else(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Damit fährt die Maschine. Schreibt das fremde Werkzeug einmal etwas anderes als
    verlangt, merkt es der Service beim Zurücklesen."""
    text = SIMULATOR.read_text("utf-8")
    monkeypatch.setattr(profile_text, "_adapt", lambda *_: None)

    with pytest.raises(ProfileTextError, match="Im Expertenmodus geht es"):
        changed(text, [("axes.x.max_velocity_mm_min", 1234.0)])


def test_a_text_that_is_no_toml_says_so() -> None:
    for attempt in (lambda: given("[a\n"), lambda: changed("[a\n", [("a", 1)])):
        with pytest.raises(ProfileTextError, match="kein gültiges TOML"):
            attempt()


def test_a_mark_without_a_value_stays_and_is_named() -> None:
    """Was damit gemeint ist, weiß nur, wer es hingeschrieben hat."""
    text = '# TODO Endschalter tauschen\n\n[machine]\nname = "Fräse" # TODO\n'
    assert given(text).marked_lines == (1,)
    after = changed(text, [("machine.name", "Fräse")])
    assert given(after).marked_lines == (1,) and "# TODO Endschalter tauschen" in after


def test_an_older_profile_comes_out_in_todays_form(tmp_path: Path) -> None:
    """Der Assistent zeigt die heutigen Felder, also muss der Entwurf sie auch haben."""
    text = (
        '[machine]\nname = "Alt"\ntype = "mill"\nunits = "mm"\n\n[controller]\ntype = "sim"\n\n'
        + "".join(
            f"[axes.{name}]\ntravel_min_mm = {low}\ntravel_max_mm = {high}\n"
            "max_velocity_mm_min = 3000.0\nmax_accel_mm_s2 = 300.0\n\n"
            f'[axes.{name}.homing]\nsequence = 1\ndirection = "{side}"\nvelocity_mm_min = 600.0\n\n'
            for name, low, high, side in (
                ("x", 0.0, 400.0, "minus"),
                ("y", 0.0, 300.0, "minus"),
                ("z", -120.0, 0.0, "plus"),
            )
        )
        + "[spindle]\nrpm_min = 0.0\nrpm_max = 24000.0\n"
    )
    assert given(text).values["axes"]["x"]["homing"]["method"] == "switch"

    after = changed(text, [("machine.name", "Neu")])

    assert tomllib.loads(after)["profile_version"] == 2
    path = tmp_path / "new.toml"
    path.write_text(after, "utf-8")
    assert load_profile(path).machine_name == "Neu"


def test_a_card_from_the_first_version_has_to_begin_anew() -> None:
    with pytest.raises(ProfileTextError, match="aus der ersten Fassung"):
        given('[machine]\nname = "Alt"\n\n[controller]\ntype = "mesa"\n')


def test_nothing_runs_with_a_mark_in_it(tmp_path: Path) -> None:
    """# SAFETY: Auch nicht, wenn der Assistent schon alles andere eingetragen hat."""
    path = tmp_path / "half.toml"
    path.write_text(changed(TEMPLATE.read_text("utf-8"), [("machine.name", "Fräse")]), "utf-8")
    with pytest.raises(ProfileValidationError, match="Jedes TODO muss weg"):
        load_profile(path)
