"""Was von einem Stopp im Gedächtnis bleibt, falls er noch einmal kommt."""

from __future__ import annotations

import asyncio

from api.stop_memory import MAXIMUM_REMEMBERED, REMEMBERED_SECONDS, Stop, StopMemory

DONE = {"status": "accepted"}


def _stop(command_id: str = "a") -> Stop:
    return Stop("192.0.2.7", "program.stop", command_id)


def test_the_answer_is_known_for_a_while_and_then_forgotten() -> None:
    """# SAFETY: Wer heute mit derselben Kennung stoppt wie gestern, will heute anhalten."""
    now = 0.0

    async def scenario() -> None:
        nonlocal now
        memory = StopMemory(lambda: now)
        assert await memory.answer_to(_stop()) is None
        memory.remember(_stop()).set_result(DONE)
        now = REMEMBERED_SECONDS
        assert await memory.answer_to(_stop()) == DONE
        now += 0.1
        assert await memory.answer_to(_stop()) is None

    asyncio.run(scenario())


def test_only_the_latest_are_remembered() -> None:
    """Sonst wüchse der Speicher, solange der Service läuft."""

    async def scenario() -> None:
        memory = StopMemory()
        for number in range(MAXIMUM_REMEMBERED + 1):
            memory.remember(_stop(str(number))).set_result(DONE)
        assert await memory.answer_to(_stop("0")) is None
        assert await memory.answer_to(_stop("1")) == DONE

    asyncio.run(scenario())


def test_a_waiting_repetition_does_not_disturb_the_first_one() -> None:
    """Reißt die zweite Verbindung auch noch ab, geht der erste Stopp trotzdem zu Ende."""

    async def scenario() -> None:
        memory = StopMemory()
        answer = memory.remember(_stop())
        repetition = asyncio.create_task(memory.answer_to(_stop()))
        await asyncio.sleep(0)
        repetition.cancel()
        await asyncio.sleep(0)
        assert not answer.cancelled()

    asyncio.run(scenario())
