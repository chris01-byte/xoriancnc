"""Ein Aufzeichner ohne Interpreter: Der Test ruft ihn so auf, wie LinuxCNC es täte."""

from __future__ import annotations

from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

from core.preview.job import Dynamics, StartState
from core.preview.program_text import MARK, ProgramText
from core.preview.recorder import Limits, Recorder
from tests.preview_double import MM

_HERE = (0.0, 0.0, 0.0)


class View:
    """Ein Interpreter, der genau dort steht, wo die Aufzeichnung ihn vermutet."""

    def __init__(self) -> None:
        self.recorder: Recorder | None = None
        self.in_inches = False
        self.told_position: Sequence[float] | None = None
        self.told_offset: Sequence[float] = (0.0, 0.0, 0.0)
        self.moved_to: Sequence[float] | None = None
        self.programmed: tuple[float, ...] | None = None
        """Nur bei Fräserradiuskorrektur: So steht es im Programm."""
        self.is_compensating = False
        self.turns: tuple[int, float] | None = None
        """So steht es um die Spindel, wenn die gemeldete Zeile noch die von vorher ist."""
        # So weit ist er doch daneben.
        self.position_error = self.tool_offset_error = (0.0, 0.0, 0.0)

    @property
    def position(self) -> tuple[float, ...]:
        assert self.recorder is not None
        return self._off(self.recorder._told_position(), self.position_error)

    @property
    def programmed_position(self) -> tuple[float, ...]:
        return self.programmed or self.position

    @property
    def spindle(self) -> tuple[int, float]:
        assert self.recorder is not None
        state = self.recorder._state
        return self.turns or (state.spindle, state.speed)

    @property
    def tool_offset(self) -> tuple[float, ...]:
        assert self.recorder is not None
        scale = MM if self.in_inches else 1.0
        offset = [value / scale for value in self.recorder._tool_offset]
        return self._off(offset, self.tool_offset_error)

    @staticmethod
    def _off(truth: Sequence[float], error: Sequence[float]) -> tuple[float, ...]:
        return tuple(value + wrong for value, wrong in zip(truth, error, strict=True))

    def tell_position(self, _line: int, position: Sequence[float]) -> None:
        self.told_position = position

    def tell_tool_offset(self, offset: Sequence[float]) -> None:
        self.told_offset = offset

    def move_to(self, position: Sequence[float]) -> None:
        self.moved_to = position

    def forget_earlier_values(self) -> None:
        pass


def make_recorder(**options: Any) -> Recorder:
    """Ein Aufzeichner, der bei (0, 0, 0) steht und schon beim Programm ist."""
    view = options.pop("view", None) or View()
    arguments: dict[str, Any] = {
        "start": StartState(),
        "tools": {},
        "dynamics": Dynamics((50.0, 50.0, 25.0), (200.0, 200.0, 100.0)),
        "max_deviation_mm": 0.05,
        "parameter_file": "",
        "text": ProgramText(b"G64 P0.01"),
        "view": view,
        "limits": Limits(),
        "deadline": float("inf"),
        **options,
    }
    recorder = view.recorder = Recorder(**arguments)
    begin_line(recorder, 0)
    # Was beim Start gilt, bekommt der Interpreter noch vor der ersten Zeile des Programms.
    recorder.set_g92_offset(*(value / MM for value in arguments["start"].offsets.g92), *(0.0,) * 6)
    recorder.straight_traverse(*(0.0,) * 9)
    begin_line(recorder, 1)
    recorder.set_feed_rate(3000.0 / MM)
    return recorder


def choose_system(recorder: Recorder, system: int, origin: Sequence[float] = _HERE) -> None:
    """Wechsle das Nullpunktsystem. Dabei nennt LinuxCNC auch die Verschiebung noch einmal, obwohl
    sich an ihr nichts ändert. So ist es am echten gemessen."""
    recorder.set_g5x_offset(system, *inches(*origin), *(0.0,) * 6)
    recorder.set_g92_offset(*inches(*recorder._g92), *(0.0,) * 6)
    recorder.set_xy_rotation(0.0)


def begin_line(recorder: Recorder, number: int, **codes: Any) -> None:
    """Beginne eine Zeile so, wie LinuxCNC es meldet. Eine Marke zählt nur, wo eine steht."""
    recorder.next_line(state_of(number, **codes))
    recorder.message(MARK)


def state_of(number: int, **codes: Any) -> SimpleNamespace:
    """Was LinuxCNC zu Beginn einer Zeile über sich sagt."""
    state = {"motion_mode": 10, "path_mode": 640, "feed_mode": 940, "speed": 0.0}
    state |= {"distance_mode": 900, "spindle": 5, "spindle_mode": 970} | codes
    # An erster Stelle steht bei LinuxCNC keiner, sondern die Nummer der Zeile.
    gcodes = (number, state["motion_mode"], state.pop("spindle_mode"))
    return SimpleNamespace(sequence_number=number, gcodes=gcodes, **state)


def inches(*values: float) -> tuple[float, ...]:
    """In dieser Einheit nennt der Interpreter alle Längen."""
    return tuple(value / MM for value in values)


def arc_to(recorder: Recorder, end: Sequence[float], center: Sequence[float], turns: int) -> None:
    """Bogen in der aktiven Ebene: Ende und Mitte in ihren beiden Achsen, dann die dritte."""
    recorder.arc_feed(*inches(end[0], end[1], *center), turns, end[2] / MM, *(0.0,) * 6)
