"""Ganze Inbetriebnahmen an zufälligen Fräsen: Wer tut, was der Bildschirm sagt, hat am Ende das
richtige Profil, und nichts gilt als nachgewiesen, was nicht geschehen ist (ADR-0042)."""

from __future__ import annotations

from pathlib import Path
from random import Random

import pytest

from tests.commissioning_world import Person, any_job, what_is_wrong, what_nobody_did

RUNS = 40


@pytest.mark.parametrize("seed", range(RUNS))
def test_whoever_does_what_the_screen_says_gets_the_right_profile(
    tmp_path: Path, seed: int
) -> None:
    """# SAFETY: Im Plan stimmen bis zu drei Dinge nicht, und niemand weiß es. Bei jedem zweiten
    Lauf drückt außerdem jemand den Not-Aus, hört mittendrin auf oder greift zu früh nach einem
    Schalter. Keine Achse fährt dabei in ihren Anschlag, und jeder Entwurf gilt."""
    dice = Random(seed)
    job = any_job(dice, tmp_path)
    person = Person(job.profile, job.world, dice, mixes_up=job.mixes_up)
    person.disturbance = float(seed % 2)

    profile = person.set_up()

    story = "\n".join([*job.mistakes, *person.story])
    assert what_is_wrong(profile, job.world) == [], story
    assert what_nobody_did(person.mill, job.world) == [], story
