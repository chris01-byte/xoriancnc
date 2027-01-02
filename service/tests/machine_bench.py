"""Ein Maschinenprozess mit lauter Nachbildungen, alle an derselben Uhr.

Die Freigabekette verhält sich wie die Bausteine aus LinuxCNC 2.9.4. Ob sie am echten
Echtzeitteil wirkt, prüft ``test_release_chain.py``.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import PurePath

from api.schemas import ApiSchemaValidator
from core.machine.homing_watch import HomingRoom, HomingSample
from core.machine.probing import ProbeSetup
from core.machine.process import TICK_SECONDS, MachineProcess
from core.machine.release_chain import Timing
from core.state_machine import AXES
from tests.linuxcnc_double import ACCELERATIONS, INI, Block, LinuxCncDouble

HOMING_ROOMS = {
    axis: HomingRoom(
        at_the_switch_mm=25.0,
        to_the_switch_mm=425.0,
        same_point_mm=1.0,
        switch_at_mm=0.0,
        searches=-1,
    )
    for axis in AXES
}

PROGRAMS = PurePath("/programs")
PROGRAM = "/programs/part.ngc"


class Clock:
    """Eine Uhr, die nur beim Schlafen vergeht."""

    def __init__(self) -> None:
        self.now = 0.0
        self.on_sleep: Callable[[float], None] = lambda _now: None
        self._due: list[tuple[float, Callable[[], None]]] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        assert self.now < 300.0, "Der Maschinenprozess kommt nicht zum Ende."
        for item in [item for item in self._due if item[0] <= self.now]:
            self._due.remove(item)
            item[1]()
        self.on_sleep(self.now)

    def after(self, seconds: float, action: Callable[[], None]) -> None:
        self._due.append((self.now + seconds, action))

    def pass_time(self, seconds: float) -> None:
        """Ein Aufruf hält den Prozess auf, ohne dass er schläft."""
        self.now += seconds


class Chain:
    """Freigabekette mit den Eigenheiten von ``watchdog`` und ``oneshot`` aus LinuxCNC 2.9.4.

    Sie tastet jede Millisekunde ab. Ein Signal, das schneller hin und zurück wechselt, sieht sie
    nicht. Solange sie nicht scharf ist, achtet sie auch nicht auf das Lebenszeichen.
    """

    _SAMPLED_EVERY = 0.001

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._last_beat = float("-inf")
        self._seen_beat = float("-inf")
        self._watchdog_ok = False
        self._disarmed_since = float("-inf")
        self.armed = False
        self.arm_edges: list[bool] = []
        self.beats = 0
        self.fault: str | None = None
        self.broken = False
        self.frozen = False
        self.estop_chain_closed = True
        self.heartbeat_echo = False
        self.conditions: dict[str, bool] = {}
        """Was Karte und Antriebe melden, im Simulator nichts."""
        self.card_is_silent = False
        self.inputs: dict[str, bool] = {}
        self.probe_is_in = self.probe_may_be_in = False
        """Was der Maschinenprozess dem Echtzeitteil über den Taster sagt."""

    def tell_about_the_probe(self, *, is_in: bool, may_be_in: bool) -> None:
        self.probe_is_in, self.probe_may_be_in = is_in, may_be_in

    def condition(self, name: str) -> bool | None:
        return self.conditions.get(name)

    def beat(self) -> None:
        self._update()
        self.beats += 1
        if not self.frozen:
            self.heartbeat_echo = not self.heartbeat_echo
        if self._clock.now - self._last_beat >= self._SAMPLED_EVERY:
            self._seen_beat = self._clock.now
        self._last_beat = self._clock.now

    def arm(self, active: bool) -> None:
        self._update()
        if self.armed and not active:
            self._disarmed_since = self._clock.now
        if active and not self.armed:
            if self._clock.now - self._disarmed_since >= self._SAMPLED_EVERY:
                self._watchdog_ok = True
            self.arm_edges.append(True)
        self.armed = active

    def _age(self) -> float:
        return self._clock.now - self._seen_beat

    def _update(self) -> None:
        if self.armed and self._age() > 0.3 and self.fault not in {"stays_on", "rearms"}:
            self._watchdog_ok = False

    @property
    def heartbeat_seen(self) -> bool:
        return self.fault != "deaf" and self._age() < 0.15

    @property
    def braking(self) -> bool:
        return self.fault != "no_brake" and self._age() >= 0.15

    @property
    def released(self) -> bool:
        if self.broken:
            raise RuntimeError("HAL pin is gone")
        if self.fault == "bypassed":
            return True
        self._update()
        if self.fault == "rearms":
            return self.armed and self._watchdog_ok and self._age() < 0.3
        if not all(self.conditions.values()) and self.fault != "ignores":
            return False
        return self.fault != "dead" and self.armed and self._watchdog_ok


class Watch:
    """Prozessaufsicht mit einstellbarem Ergebnis."""

    def __init__(self) -> None:
        self.absent: tuple[str, ...] = ()
        self.ended_names: tuple[str, ...] = ()
        self.broken = False

    def find(self) -> tuple[str, ...]:
        return self.absent

    def ended(self) -> tuple[str, ...]:
        if self.broken:
            raise OSError("select failed")
        return self.ended_names


class Channel:
    """Kanal, der jede gesendete Nachricht gegen den Vertrag prüft."""

    def __init__(self) -> None:
        self._validator = ApiSchemaValidator()
        self._seen: set[object] = set()
        self.closed = False
        self.incoming: list[dict[str, object]] = []
        self.messages: list[dict[str, object]] = []
        self.broken: str | None = None

    def send(self, message: dict[str, object], *, droppable: bool = False) -> None:
        if self.broken == "send" and droppable:
            raise RuntimeError("cannot send")
        document = {"v": 1, **message}
        if message["type"] != "status" or self._is_new(message):
            self.validate(document)
        self.messages.append(document)

    def _is_new(self, status: Mapping[str, object]) -> bool:
        """Jeden Status zu prüfen kostete Minuten. Geprüft wird jede neue Lage."""
        machine = status["machine"]
        assert isinstance(machine, Mapping)
        lage = (
            status["activity"],
            *(machine[name] for name in ("machine_state", "mode", "active_wcs")),
            machine["program"]["state"],
            machine["program"]["line"] is None,
            machine["tool_change"] is None,
            machine["z_lock"] is None,
            machine["setup"] is None,
        )
        is_new = lage not in self._seen
        self._seen.add(lage)
        return is_new

    def validate(self, document: dict[str, object]) -> None:
        self._validator.validate_machine_process(document)

    def flush(self) -> None:
        return

    def receive(self) -> list[dict[str, object]]:
        if self.broken == "receive":
            raise ValueError("not JSON")
        messages, self.incoming = self.incoming, []
        return messages


class Tools:
    """Der Werkzeugwechsel im HAL, wie ihn LinuxCNC und der Generator anbieten."""

    def __init__(self, machine: LinuxCncDouble) -> None:
        self._machine = machine
        self._level = False
        self.is_deaf = False
        """Keine Bestätigung kommt an."""

    @property
    def requested_tool(self) -> int | None:
        return self._machine.requested_tool

    @property
    def tool_confirmed(self) -> bool:
        return self._machine.tool_confirmed

    def confirm_tool(self, active: bool) -> None:
        # Das Flipflop im Echtzeitteil: Nur die Flanke zählt, und nur während einer Anforderung.
        rises = active and not self._level and self._machine.requested_tool is not None
        if rises and not self.is_deaf:
            self._machine.tool_confirmed = True
        self._level = active


class Switches:
    """Die Referenzschalter, wie LinuxCNC sie im HAL zeigt."""

    def __init__(self, machine: LinuxCncDouble) -> None:
        self._machine = machine

    def home_switch_tripped(self, joint: int) -> bool:
        return self._machine.axes[joint].home_switch

    def homing(self, joint: int) -> HomingSample:
        axis = self._machine.axes[joint]
        # Beim Wegfahren, beim Suchen und beim Nachmessen, siehe core.machine.homing_watch.
        state = 5 if axis.leaving_since is not None else 7 if axis.searching else 0
        return HomingSample(
            12 if axis.measuring else state,
            self.home_switch_tripped(joint),
            axis.motor_offset,
            axis.position,
        )


class ZAxis:
    """Die Z-Sperre aus ``core.machine.z_lock`` und der Antrieb dahinter.

    Dass die Bausteine so rechnen, prüft ``test_z_lock.py``, und dass LinuxCNC ausgeschaltet die
    wirkliche Lage übernimmt, ``test_dry_run_live.py``.
    """

    COUNTS_FROM_MM = 7.25
    """Der Antrieb zählt von woanders. Um so viel verschiebt es eine Referenzfahrt."""

    def __init__(self, machine: LinuxCncDouble) -> None:
        self._machine = machine
        self._is_wanted = self._is_held = False
        self._place_mm = 0.0
        self.fault: str | None = None
        self.slips_mm = 0.0
        """So weit hat sie sich bewegt, obwohl sie festgehalten ist."""

    def look(self) -> None:
        """Rechne, was der Echtzeitteil seit dem letzten Mal getan hat."""
        machine, axis = self._machine, self._machine.axes[2]
        if self._is_held and machine.task_state != machine.STATE_ON:
            axis.position = self._place_mm
        turns = machine.spindle_speed > 0 and not machine._only_names_the_speed
        busy = abs(axis.position - self._place_mm) > 0.002 or turns
        self._is_held = (self._is_wanted and self.fault != "never") or (
            self._is_held and (busy or self.fault == "always")
        )
        if self.fault == "gone":
            self._is_held = False
        if not self._is_held:
            self._place_mm = axis.position

    def hold_z(self, active: bool) -> None:
        self.look()
        self._is_wanted = active
        self.look()

    @property
    def z_is_held(self) -> bool:
        self.look()
        return self._is_held

    @property
    def z_place_mm(self) -> float:
        self.look()
        return self._place_mm + self.slips_mm + self.COUNTS_FROM_MM


class Bench:
    """Prüfstand. ``ready``, ``enabled`` und ``homed`` führen Schritt für Schritt hin."""

    def __init__(
        self,
        by_hand: Collection[str] = (),
        *,
        resting_speed: float = 0.0,
        probe: ProbeSetup | None = None,
        fastest_mm_s: Sequence[float] = (50.0, 50.0, 25.0),
    ) -> None:
        """Die Achsen in ``by_hand`` haben keinen Referenzschalter. ``resting_speed`` ist nur hinter
        einem Relais nicht 0."""
        self.clock = Clock()
        self.chain = Chain(self.clock)
        self.machine = LinuxCncDouble(self.clock)
        self.machine.homes_where_it_stands = {AXES.index(axis) for axis in AXES if axis in by_hand}
        self.machine.pass_time = self.clock.pass_time
        self.machine.released = lambda: self.chain.released
        self.machine.braking = lambda: self.chain.braking
        self.machine.estop_chain_closed = lambda: self.chain.estop_chain_closed
        self.tools = Tools(self.machine)
        self.z_axis = ZAxis(self.machine)
        self.watch = Watch()
        self.channel = Channel()
        self.process = MachineProcess(
            self.machine,  # type: ignore[arg-type]
            self.chain,
            self.tools,
            Switches(self.machine),
            self.z_axis,
            self.watch,
            self.channel,
            INI,
            ACCELERATIONS,
            fastest_mm_s,
            {axis: room for axis, room in HOMING_ROOMS.items() if axis not in by_hand},
            Timing(0.3),
            resting_speed,
            probe,
            programs=PROGRAMS,
            clock=self.clock,
            sleep=self.clock.sleep,
        )
        self._commands = 0

    # ---- Zustände herstellen -----------------------------------------------------------------

    def ready(self) -> Bench:
        """Bringe den Prozess bis zur Bereitschaft."""
        self.process._wait_until_ready()
        self.process._prove_release_chain()
        self.chain.arm_edges.clear()
        self.run_for(2 * TICK_SECONDS)
        return self

    def enabled(self) -> Bench:
        """Schalte ein."""
        assert self.request("machine.enable")["status"] == "accepted"
        assert self.activity == "idle"
        self.machine.calls.clear()
        return self

    def homed(self) -> Bench:
        """Schalte ein und referenziere alle Achsen."""
        self.enabled()
        assert self.request("axis.home", axis="all")["status"] == "accepted"
        self.run_until("idle")
        assert self.machine.homed[:3] == (1, 1, 1)
        self.machine.calls.clear()
        return self

    def loaded(self, blocks: Sequence[Block]) -> Bench:
        """Lade ein Programm in eine eingeschaltete, referenzierte Maschine."""
        self.machine.programs[PROGRAM] = blocks
        response = self.request("program.load", name="part.ngc", path=PROGRAM)
        assert response["status"] == "accepted", response
        self.machine.calls.clear()
        return self

    # ---- Zeit --------------------------------------------------------------------------------

    def run_for(self, seconds: float) -> None:
        """Führe Takte aus. Ein noch nicht bereiter Prozess startet dabei ganz normal."""
        end = self.clock.now + seconds
        if not self.chain.beats:
            self.clock.after(seconds, self.process.request_stop)
            self.process.run(1)
            return
        while self.clock.now < end - 1e-9 and self.process.exit_code is None:
            self.process.tick()
            self.clock.sleep(TICK_SECONDS)

    def run_until(self, activity: str, seconds: float = 20.0) -> None:
        """Führe Takte aus, bis der Status diese Tätigkeit nennt."""
        end = self.clock.now + seconds
        while self.activity != activity:
            assert self.clock.now < end, f"nach {seconds:g} s {self.activity}, nicht {activity}"
            assert self.process.exit_code is None, "der Maschinenprozess hat sich beendet"
            self.run_for(TICK_SECONDS)

    def wait(self, condition: Callable[[], bool], seconds: float = 20.0) -> None:
        """Führe Takte aus, bis das gilt."""
        end = self.clock.now + seconds
        while not condition():
            assert self.clock.now < end, f"nach {seconds:g} s nicht eingetreten"
            assert self.process.exit_code is None, "der Maschinenprozess hat sich beendet"
            self.run_for(TICK_SECONDS)

    def run_until_exit(self) -> int | None:
        self.run_for(20.0)
        return self.process.exit_code

    # ---- Kommandos ---------------------------------------------------------------------------

    def send(self, name: str, /, *, age: float = 0.0, **params: object) -> str:
        """Schicke ein Kommando ab, ohne auf die Antwort zu warten."""
        if name == "program.start":
            # Wie nach einer Startprüfung von eben.
            params.setdefault("revision", self.revision)
            params.setdefault("checked_range", None)
            params.setdefault("tool_confirmed", False)
            params.setdefault("height_confirmed", False)
            params.setdefault("mode", "normal")
            params.setdefault("begin_at", None)
        if name == "axis.leave_limit":
            params.setdefault("is_proven", True)
        if name == "axis.home":
            params.setdefault("owner", "a")
        self._commands += 1
        command = {
            "v": 1,
            "type": "command",
            "id": f"c{self._commands}",
            "name": name,
            "params": params,
            "sent_at": self.clock.now - age,
        }
        self.channel.validate(command)
        self.channel.incoming.append(command)
        return str(command["id"])

    def answer(self, command_id: str, seconds: float = 5.0) -> dict[str, object]:
        """Warte wie der Service auf die Antwort."""
        end = self.clock.now + seconds
        while True:
            for response in self.sent("response"):
                if response["id"] == command_id:
                    return response
            assert self.clock.now < end, "keine Antwort"
            assert self.process.exit_code is None, "der Maschinenprozess hat sich beendet"
            self.run_for(TICK_SECONDS)

    def request(self, name: str, /, *, age: float = 0.0, **params: object) -> dict[str, object]:
        """Schicke ein Kommando ab und warte auf die Antwort."""
        return self.answer(self.send(name, age=age, **params))

    def zeroes(self, axis: str, wcs: str = "g54", position_mm: float = 0.0) -> dict[str, object]:
        """Setze den Nullpunkt so, dass die Achse hier ``position_mm`` hat."""
        return self.request("wcs.zero_axis", axis=axis, wcs=wcs, position_mm=position_mm)

    def hold_jog(self, seconds: float, axis: str = "x", owner: str = "a") -> None:
        """Erneuere einen Jog wie die Oberfläche alle 0,15 s."""
        end = self.clock.now + seconds
        while self.clock.now < end - 1e-9:
            self.send("jog.renew", owner=owner, axis=axis)
            self.run_for(min(0.16, end - self.clock.now))

    # ---- Was der Service sieht ---------------------------------------------------------------

    @property
    def revision(self) -> object:
        """Der Stand, auf den sich eine Startprüfung jetzt beriefe."""
        return self.process._operations.document()["revision"]

    def sent(self, kind: str) -> list[dict[str, object]]:
        return [message for message in self.channel.messages if message["type"] == kind]

    def events(self, name: str) -> list[object]:
        return [event["message"] for event in self.sent("event") if event["name"] == name]

    @property
    def status(self) -> dict[str, object]:
        return self.sent("status")[-1]

    @property
    def activity(self) -> object:
        return self.status["activity"]

    @property
    def activities(self) -> list[object]:
        """Alle gemeldeten Tätigkeiten in ihrer Reihenfolge, ohne Wiederholungen."""
        seen: list[object] = []
        for status in self.sent("status"):
            if not seen or seen[-1] != status["activity"]:
                seen.append(status["activity"])
        return seen

    @property
    def program(self) -> Mapping[str, object]:
        machine = self.status["machine"]
        assert isinstance(machine, Mapping)
        return machine["program"]  # type: ignore[no-any-return]

    def failure(self) -> str:
        (cause,) = self.events("control_failed")
        return str(cause)

    @property
    def x(self) -> float:
        return self.machine.axes[0].position

    @property
    def commands(self) -> list[object]:
        """Nur die Namen der Kommandos, die LinuxCNC bekam."""
        return [call[0] for call in self.machine.calls]

    def break_part(self, part: str) -> None:
        """Lass einen Teil des Taktes scheitern."""
        if part in {"receive", "send"}:
            self.channel.broken = part
        elif part == "ended":
            self.watch.broken = True
        elif part == "poll":
            self.machine.unreadable = 10_000
        elif part == "released":
            self.chain.broken = True
        else:
            self.machine.refused.add("set_optional_stop")
