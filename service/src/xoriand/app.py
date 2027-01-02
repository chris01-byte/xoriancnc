"""Zusammenbau und Lebenszyklus des zustandsgeprüften Machine-Service."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import resource
import signal
import sys
import tempfile
import time
from collections.abc import Callable, Coroutine, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, TypeVar, cast

from api.access_key import (
    AccessKeyError,
    default_access_directory,
    load_or_create_key,
    operator_link,
    read_key,
    write_start_page,
)
from api.network_access import DEFAULT_CONFIGURATION, load_network_access
from api.schemas import ApiSchemaValidator
from api.status_stream import LOCAL_URL, StatusWebSocketServer
from config.profile import (
    MachineIdentity,
    MachineProfile,
    ProfileValidationError,
    load_profile,
)
from core.backup import decide, finish_restore, unpack, write_backup
from core.commands import MachineCommandService, accepted_response, rejected_response
from core.configuration import default_runtime_directory
from core.errors import CommandRejectedError, SimulatorRuntimeError, plain_reason
from core.events import new_event
from core.machine_data import (
    MachineFacts,
    TakenOver,
    facts_about,
    folder_of,
    give_another_name,
    older_data_for,
    take_over,
)
from core.operation_log import FaultLog, OperationLog, Severity, default_log_directory, record
from core.preview.service import PreviewService
from core.profile_manager import (
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
    profile_name_of,
)
from core.program_store import ProgramStore
from core.simulator import SimulatorRuntime
from core.state_machine import (
    OUTDATED_AFTER_SECONDS,
    ControlState,
    RejectionReason,
    check_restart,
)
from core.sticks import Sticks
from core.tool_table import ToolTableError, ToolTableStore
from xoriand.backups import ServiceBackups, stored_origin, told
from xoriand.lifesign import give_lifesigns
from xoriand.release import RELEASE_FILE, failed_update, release_of

_LOGGER = logging.getLogger("xoriand.supervisor")
_Result = TypeVar("_Result")

# So heißt der Platzhalter, solange niemand weiß, welches Profil gilt.
_UNKNOWN_PROFILE = "unbekannt"
_UNKNOWN_MACHINE = MachineIdentity("", is_simulated=False)

_STREAM = Path("-")

# So heißt der eingerichtete Dienst (deploy/system), und hier steht, zu welchem dieser Prozess
# gehört.
_OWN_UNIT = "xoriand.service"
_CONTROL_GROUPS = Path("/proc/self/cgroup")

# Der Server schließt überzählige Verbindungen erst nach einem Takt. Bis dahin braucht jede eine
# Dateinummer, und die üblichen 1024 reichten nicht.
_OPEN_FILES = 4096

# Länger hält eine klemmende Platte die Steuerung nicht auf.
_WAITS_FOR_THE_DISK_SECONDS = 1.0
# Vor einem Neustart sieht der Service nach, ob noch feststeht, was gilt. Die Datei vom Start liest
# er dabei vielleicht zweimal, und jedes Mal wartet er auf sie.
_LOOKS_AGAIN_FOR_SECONDS = 10.0
_NOBODY_KNOWS_WHAT_COUNTS = (
    "Ob das Profil noch gelten soll, ließ sich nicht feststellen, denn die Festplatte antwortet "
    "nicht. „Steuerung neu starten“ versucht es noch einmal."
)


async def run_service(
    profile_path: Path | None,
    runtime_directory: Path | None = None,
    ui_directory: Path | None = None,
    lan_access_config_path: Path = DEFAULT_CONFIGURATION,
    *,
    is_by_hand: bool = False,
    starter_socket: Path | None = None,
    screen_group: str | None = None,
) -> bool:
    """Starte API und UI, danach im Hintergrund die Steuerung. Melde am Ende, ob der Service gleich
    noch einmal starten soll.

    ``profile_path`` ist die genannte Profildatei. ``is_by_hand`` heißt, dass jemand den Service
    selbst gestartet hat und nicht als eingerichteten Dienst. Mit ``starter_socket`` gehört LinuxCNC
    einem anderen Konto. Die Startseite darf auch ``screen_group`` lesen: Darunter läuft das Fenster
    am Rechner (ADR-0033).
    """
    # Zuerst das: Danach ist schon etwas davon geöffnet.
    restored, problem = _finish_restore(_data_root())
    operation_log = OperationLog(default_log_directory())
    operation_log.start()
    try:
        if problem is not None:
            record("state", "error", problem)
        return await _run_with_log(
            operation_log,
            profile_path,
            runtime_directory,
            ui_directory,
            lan_access_config_path,
            is_by_hand,
            starter_socket,
            screen_group,
            restored,
        )
    finally:
        operation_log.close()


def _finish_restore(root: Path) -> tuple[Mapping[str, str] | None, str | None]:
    """Tausche die Daten, falls jemand eine Sicherung zurückspielt. Nenne sie und was schiefging.

    SAFETY: Whatever happens, the service has to start. Without it the machine has no screen that
    says what is wrong.
    """
    try:
        return finish_restore(root), None
    except OSError as error:
        return None, f"Die Sicherung ließ sich nicht zurückspielen. {plain_reason(error)}"


async def _run_with_log(
    operation_log: OperationLog,
    profile_path: Path | None,
    runtime_directory: Path | None,
    ui_directory: Path | None,
    lan_access_config_path: Path,
    is_by_hand: bool,
    starter_socket: Path | None,
    screen_group: str | None,
    restored: Mapping[str, str] | None,
) -> bool:
    profile_store = ProfileStore(program_file=_default_profile_path(), is_by_hand=is_by_hand)
    profile = _active_profile(profile_store, profile_path)
    selected_ui_directory = _resolve_ui_directory(ui_directory)
    access_directory = default_access_directory()
    access_key = load_or_create_key(access_directory)
    schema_validator = ApiSchemaValidator()
    program_store = ProgramStore()
    preview_service = PreviewService()
    supervisor = RuntimeSupervisor(
        profile,
        runtime_directory=runtime_directory,
        program_store=program_store,
        preview_service=preview_service,
        look_again=partial(_active_profile, profile_store, profile_path),
        is_settled=lambda: not profile_store.what_is_undecided(profile_path),
        starter_socket=starter_socket,
    )
    if restored is not None:
        supervisor.tell_what_is_restored(restored)
    failed = failed_update(_places(RELEASE_FILE))
    if failed is not None:
        supervisor.tell_that_the_update_failed(failed)
    profile_manager = ProfileManager(profile_store, supervisor)
    release = release_of(_places(RELEASE_FILE))
    stop_requested, begins_anew = asyncio.Event(), asyncio.Event()

    def start_again() -> None:
        begins_anew.set()
        stop_requested.set()

    backups = ServiceBackups(_data_root(), release, supervisor, profile_store, start_again)
    server = StatusWebSocketServer(
        supervisor,
        schema_validator,
        command_handler=supervisor,
        access_key=access_key,
        open_network=lambda: load_network_access(lan_access_config_path),
        program_store=program_store,
        program_service=supervisor,
        profile_manager=profile_manager,
        operation_log=operation_log,
        static_directory=selected_ui_directory,
        release=release,
        # Mit einem eigenen Ordner für die Laufdateien lägen die Daten an zwei Orten. Das gibt es
        # nur beim Entwickeln.
        backups=backups if runtime_directory is None else None,
        sticks=Sticks(),
    )

    def end_if_the_machine_is_off() -> None:
        if supervisor.may_end_now():
            stop_requested.set()

    _install_signal_handlers(
        asyncio.get_running_loop(), stop_requested.set, end_if_the_machine_is_off
    )
    lifesigns = asyncio.create_task(give_lifesigns())
    try:
        # SAFETY: The port comes first. A second service fails here, before its LinuxCNC start
        # script could terminate the LinuxCNC of the first one.
        await server.start()
        try:
            start_page = write_start_page(
                access_directory, server.address, access_key, screen_group
            )
            record("access", "info", f"Startseite für ein Browserfenster am Rechner: {start_page}")
        except AccessKeyError as error:
            # SAFETY: A full disk must not cost the machine its screen.
            record("access", "error", str(error))
        active_name = profile.runtime_name
        applies = f"Es gilt das Profil „{active_name}“."
        if profile_path is not None and profile_path.stem != active_name:
            applies = f"Achtung: Es gilt das zuletzt aktivierte Profil „{active_name}“, "
            applies += f"nicht „{profile_path.stem}“."
        if profile.obstacle is not None:
            applies = f"Die Steuerung startet nicht. {profile.obstacle}"
        link = operator_link(server.address, access_key)
        _tell_whoever_started(f"Oberfläche öffnen: {link}", applies)
        supervisor.start()
        await stop_requested.wait()
    finally:
        await server.close()
        await preview_service.close()
        lifesigns.cancel()
    return begins_anew.is_set()


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI-Argumente und gib einen für Shells geeigneten Exit-Code zurück."""
    parser = argparse.ArgumentParser(description="Start the XorianCNC Machine-Service.")
    parser.add_argument(
        "--profile",
        type=Path,
        help="Machine profile for the very first start (default: profiles/sim.toml). Afterwards "
        "the profile that was activated last applies. If this file then says something else, the "
        "control stays off until somebody decides.",
    )
    parser.add_argument(
        "--generate-only",
        action="store_true",
        help="Generate INI/HAL files without starting LinuxCNC or accessing hardware.",
    )
    parser.add_argument(
        "--runtime-directory",
        type=Path,
        help="Directory for the runtime files, with one folder for each profile (default: "
        "~/.xoriancnc/runtime). Zero points and tools go into one folder for each machine below "
        "machines/ there (default: ~/.xoriancnc/machines). With --generate-only the files go there "
        "directly.",
    )
    parser.add_argument(
        "--ui-directory",
        type=Path,
        help="Directory containing the production UI build (default: ui/dist).",
    )
    parser.add_argument(
        "--lan-access-config",
        type=Path,
        default=DEFAULT_CONFIGURATION,
        help="Lets other devices watch, if it exists (default: %(default)s).",
    )
    parser.add_argument(
        "--starter-socket",
        type=Path,
        help="LinuxCNC belongs to another account, and this socket leads to its starter (default: "
        "the service starts LinuxCNC itself).",
    )
    parser.add_argument(
        "--screen-group",
        help="Group that may read the start page as well, for the window on this computer.",
    )
    parser.add_argument(
        "--show-link",
        action="store_true",
        help="Print the address that lets a browser on this computer operate the machine.",
    )
    parser.add_argument(
        "--backup",
        type=Path,
        metavar="FILE",
        help="Write everything that has been set up into this file.",
    )
    parser.add_argument(
        "--restore-check",
        type=Path,
        metavar="FILE",
        help="Say what would change if this backup were restored. Changes nothing.",
    )
    parser.add_argument(
        "--restore-now",
        action="store_true",
        help="Restore the backup that was checked last. Only while the service does not run.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Say whether this version could start with the stored profile. Changes nothing.",
    )
    arguments = parser.parse_args(argv)
    # Nichts davon geht andere Konten dieses Rechners etwas an, auch nicht, was LinuxCNC anlegt.
    os.umask(0o077)
    try:
        if arguments.show_link:
            print(operator_link(LOCAL_URL, read_key(default_access_directory())))
            return 0
        if arguments.check:
            _check(arguments.profile)
            return 0
        if arguments.backup or arguments.restore_check or arguments.restore_now:
            _handle_backup(arguments.backup, arguments.restore_check)
            return 0
        if arguments.generate_only:
            profile_path = arguments.profile or _default_profile_path()
            _generate_only(profile_path, arguments.runtime_directory)
            return 0
        _allow_open_files(_OPEN_FILES)
        begins_anew = asyncio.run(
            run_service(
                arguments.profile,
                arguments.runtime_directory,
                arguments.ui_directory,
                arguments.lan_access_config,
                is_by_hand=_is_by_hand(),
                starter_socket=arguments.starter_socket,
                screen_group=arguments.screen_group,
            )
        )
        if begins_anew:
            # Derselbe Prozess, also dieselbe Nummer: systemd bemerkt davon nichts.
            os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])
    except (
        ProfileStoreError,
        ProfileValidationError,
        AccessKeyError,
        SimulatorRuntimeError,
        ToolTableError,
    ) as error:
        print(f"xoriand: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        # Meist ist der Port belegt, weil schon ein Service läuft.
        print(f"xoriand: Der Service konnte nicht starten: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


def _is_by_hand() -> bool:
    """Melde, ob jemand den Service selbst gestartet hat und nicht als eingerichteten Dienst.

    SAFETY: Not only at a terminal. Whoever named the simulator with „nohup“, in a script or with
    „systemd-run“ moved the real machine without a word (B-278). systemd keeps every process of a
    service in the control group of its unit, also behind a shell.
    """
    try:
        groups = _CONTROL_GROUPS.read_text(encoding="utf-8")
    except OSError:
        return True
    units = re.split(r"[/\n]", groups)
    # Below the slice of an account anybody can give a unit of their own that name.
    return _OWN_UNIT not in units or "user.slice" in units


def _active_profile(store: ProfileStore, first: Path | None) -> MachineProfile:
    """Lade das aktive Profil. Gilt es nicht mehr, fehlt es oder steht nicht fest, ob es noch gilt,
    bleibt nur die Steuerung aus.

    SAFETY: Without the service the machine has no screen that says what is wrong, and nobody could
    choose another profile. The placeholder moves nothing, its control never starts.
    """
    name, question, machine = _UNKNOWN_PROFILE, None, _UNKNOWN_MACHINE
    try:
        name = store.initialize(first)
        question = store.open_question()
        profile = load_profile(store.path_for(name))
        machine = profile.identity
        if question is None:
            return profile
        if store.asks_only_by_hand:
            moved = ", also mit der echten Maschine" if profile.controller_board else ""
            question += f" Ohne „--profile“ startet sie gleich mit „{name}“{moved}."
        failure: Exception = ProfileStoreError(question, reason="confirmation_required")
        obstacle, question = question, None
    except ProfileStoreError as error:
        failure = error
        obstacle = f"{error} Unter „Konfiguration“ das richtige Profil aktivieren."
        if name != _UNKNOWN_PROFILE:
            obstacle = f"Das aktive Profil „{name}“ lässt sich nicht laden. {obstacle}"
    except ProfileValidationError as error:
        if name == _UNKNOWN_PROFILE and not store.list():
            raise  # Beim ersten Start genannt und unfertig: Das merkt, wer ihn eingibt.
        failure = error
        obstacle = (
            f"Das Maschinenprofil „{name}“ gilt nicht. Unter „Konfiguration“ eine Kopie "
            f"berichtigen und aktivieren.\n{error}"
        )
        if name == _UNKNOWN_PROFILE:
            obstacle = (
                "Es ist noch kein Profil aktiviert. Die Datei berichtigen und die Steuerung neu "
                "starten. Im Entwurf unter „Konfiguration“ stehen noch die Werte von davor.\n"
                f"{error}"
            )
    try:
        placeholder = load_profile(_default_profile_path())
    except ProfileValidationError:
        raise failure from None
    return replace(
        placeholder,
        runtime_name=name,
        source_path=store.root / f"{name}.toml",
        obstacle=obstacle if question is None else f"{obstacle}\n{question}",
        stands_for=store.machine_in_force or machine,
    )


def _tell_whoever_started(*lines: str) -> None:
    """Zeige die Adresse mit dem Schlüssel, aber nur jemandem, der am Terminal sitzt.

    SAFETY: In the system journal everybody who may read it could operate the machine with it.
    """
    if sys.stdout.isatty():
        print("", *lines, "", sep="\n", flush=True)


def _handle_backup(target: Path | None, source: Path | None) -> None:
    """Sichere alles oder spiele etwas zurück, während der Service nicht läuft."""
    store = ProfileStore(program_file=_default_profile_path())
    root = _data_root()
    origin, folder = stored_origin(store, release_of(_places(RELEASE_FILE)))
    if target is not None:
        # „-“ ist die Standardausgabe. So schreibt root die Datei, und lesen darf die Daten nur
        # dieses Konto.
        with sys.stdout.buffer if target == _STREAM else target.open("wb") as file:
            write_backup(root, file, origin)
    elif source is not None:
        with sys.stdin.buffer if source == _STREAM else source.open("rb") as file:
            restoration = unpack(file, root, origin.active_profile, folder)
        print(*told(restoration), sep="\n")
    else:
        kept = decide(root, origin)
        finish_restore(root)
        print(f"Zurückgespielt. Der Stand davor liegt in {kept}.")


def _check(first_profile: Path | None) -> None:
    """Sage, ob diese Fassung mit dem gespeicherten Profil starten kann, etwa vor einem Update."""
    store = ProfileStore(program_file=_default_profile_path())
    active = store.remembered_name()
    path = first_profile or _default_profile_path()
    if active is None:
        profile_name_of(path)  # Lieber jetzt ablehnen, als später ohne Profil dastehen.
    profile = load_profile(path if active is None else store.path_for(active))
    tools = ToolTableStore(_data_directory_to_read(profile))
    with tempfile.TemporaryDirectory() as directory:
        SimulatorRuntime(profile, Path(directory), tool_table_store=tools).generate()
    print(f"Das Profil „{profile.runtime_name}“ passt zu dieser Fassung.")
    if active is not None:
        for reason in store.what_is_undecided(first_profile):
            print(f"{reason} Die Steuerung startet erst, wenn unter „Konfiguration“ eines gilt.")
        return
    instead = store.what_counts_instead_of(first_profile)
    if instead is not None:
        print(instead)
    elif profile.warnings:
        print("Die Steuerung startet erst, wenn unter „Konfiguration“ jede Warnung bestätigt ist.")
        _print_warnings(profile)


def _data_directory_to_read(profile: MachineProfile) -> Path:
    """Nenne, wo die Daten dieser Maschine liegen. Vor dem ersten Start dieser Fassung ist das noch
    der Ordner des Profils."""
    folder = folder_of(profile.identity, _data_root())
    return older_data_for(folder, default_runtime_directory(profile)) or folder


def _data_root() -> Path:
    return Path.home() / ".xoriancnc"


def _generate_only(profile_path: Path, runtime_directory: Path | None = None) -> None:
    """Erzeuge überprüfbare Dateien, ohne LinuxCNC oder Mesa zu starten."""
    profile = load_profile(profile_path)
    selected_runtime_directory = runtime_directory or default_runtime_directory(profile)
    tool_table_store = ToolTableStore(runtime_directory or _data_directory_to_read(profile))
    generated = SimulatorRuntime(
        profile,
        runtime_directory=selected_runtime_directory,
        tool_table_store=tool_table_store,
    ).generate()
    print(f"INI: {generated.ini_path}")
    print(f"HAL: {generated.hal_path}")
    _print_warnings(profile)


def _print_warnings(profile: MachineProfile) -> None:
    for warning in profile.warnings:
        print(f"Warnung: {warning.message}")


def _allow_open_files(count: int) -> None:
    """Hebe die Grenze der Dateinummern an, soweit das System es erlaubt."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = count if hard == resource.RLIM_INFINITY else min(count, hard)
    if soft != resource.RLIM_INFINITY and soft < wanted:
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))


def _default_profile_path() -> Path:
    return next(
        (path for path in _places("profiles", "sim.toml") if path.is_file()),
        Path("profiles", "sim.toml"),
    )


def _places(*parts: str) -> Iterator[Path]:
    """Nenne die Orte, an denen etwas liegen kann: hier und dort, wo das Programm liegt."""
    with suppress(OSError):  # Diesen Ordner darf vielleicht jemand anders nicht betreten.
        here = Path.cwd().joinpath(*parts)
        here.stat()
        yield here
    yield Path(__file__).resolve().parents[3].joinpath(*parts)


def _resolve_ui_directory(ui_directory: Path | None) -> Path:
    """Finde den produzierten Vite-Build oder brich vor dem LinuxCNC-Start klar ab."""
    if ui_directory is not None:
        candidate = ui_directory.expanduser()
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
        message = f"In {candidate} liegt keine gebaute Oberfläche."
        raise SimulatorRuntimeError(message)
    for candidate in _places("ui", "dist"):
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
    message = (
        "Die gebaute Oberfläche fehlt. Zuerst „npm --prefix ui ci“ und „npm --prefix ui run build“ "
        "ausführen."
    )
    raise SimulatorRuntimeError(message)


@dataclass
class _RuntimeSession:
    """Ein laufendes Profil mit seinem LinuxCNC-Adapter und Command-Service."""

    profile: MachineProfile
    runtime: SimulatorRuntime
    commands: MachineCommandService


class RuntimeSupervisor:
    """Hält genau eine Steuerung und startet, erneuert oder wechselt sie im Hintergrund.

    Es läuft immer höchstens ein solcher Vorgang. Der Service antwortet währenddessen weiter und
    zeigt den Stand der Sitzung, die gerade startet.
    """

    def __init__(
        self,
        profile: MachineProfile,
        *,
        runtime_directory: Path | None,
        program_store: ProgramStore,
        preview_service: PreviewService,
        look_again: Callable[[], MachineProfile] | None = None,
        is_settled: Callable[[], bool] = lambda: True,
        starter_socket: Path | None = None,
    ) -> None:
        """``look_again`` nennt vor einem Neustart, welches Profil jetzt gilt. Gefragt wird es nur,
        wenn es bisher keines gab oder ``is_settled`` nicht sagt, dass es noch feststeht.
        ``starter_socket``: siehe ``SimulatorRuntime``."""
        self._starter_socket = starter_socket
        self._look_again = look_again or (lambda: profile)
        self._is_settled = is_settled
        self._configured_runtime_directory = runtime_directory
        self._program_store = program_store
        self._preview_service = preview_service
        self._left_over: list[dict[str, object]] = []
        """Ereignisse, die zu keiner laufenden Sitzung gehören."""
        self._session = self._new_session(profile)
        self._transition: asyncio.Task[None] | None = None
        self._activation: dict[str, object] | None = None
        self._observed: dict[str, str] = {}
        self._faults = FaultLog(_LOGGER)
        self._closing = False

    # ---- Vorgänge im Hintergrund -------------------------------------------------------------

    def start(self) -> None:
        """Beginne mit dem Start der Steuerung. Den Stand zeigt der Status."""
        self._begin(self._bring_up(self._session))

    def activate_profile(
        self,
        name: str,
        profile: MachineProfile,
        on_ready: Callable[[], object],
        on_failed: Callable[[], object],
    ) -> ProfileActivationResult:
        """Beginne den Wechsel auf ein geprüftes Profil, aber nur bei ausgeschalteter Maschine."""
        refusal = self.refusal()
        if refusal is not None:
            return ProfileActivationResult(name, "rejected", *refusal)
        try:
            candidate = self._new_session(profile)
            with tempfile.TemporaryDirectory() as directory:
                candidate.runtime.generate(Path(directory))
        except Exception as error:
            _LOGGER.exception("Die Konfiguration für %s ließ sich nicht erzeugen.", name)
            # Was der Service selbst bemängelt, etwa an der Datei von root, kann jemand beheben.
            cause = f" {error}" if isinstance(error, SimulatorRuntimeError) else ""
            return ProfileActivationResult(
                name,
                "rejected",
                "internal_error",
                f"Die Konfiguration ließ sich nicht erzeugen.{cause} Das aktive Profil läuft "
                "weiter.",
            )
        self._set_activation(name, "starting")
        self._begin(self._switch(name, candidate, on_ready, on_failed))
        return ProfileActivationResult(name, "accepted")

    def refusal(self) -> tuple[str, str] | None:
        """Sage mit Grund und Meldung, warum gerade kein Wechsel geht.

        SAFETY: A running power stage must never be reconfigured or restarted.
        """
        is_old = time.monotonic() - self.measured_at > OUTDATED_AFTER_SECONDS
        if self._session.commands.is_saving_tools:
            # SAFETY: Both profiles may be stands of one machine and share its table. The new
            # control would begin with the old lengths while the screen shows the new ones.
            return "busy", "Gerade wird die Werkzeugtabelle gespeichert."
        try:
            # SAFETY: With another profile the outputs may mean something else. A spindle could
            # start while somebody still pulls wires (B-435).
            self._session.commands.setup.proofs.require_nobody_inside("Ein Profil zu aktivieren")
        except CommandRejectedError as error:
            return error.reason, str(error.message)
        return _activation_blocker(
            {} if is_old else self.snapshot(), in_transition=self._in_transition
        )

    @property
    def profile(self) -> MachineProfile:
        """Nenne das Profil, das gerade gilt."""
        return self._session.profile

    def goes_on(self) -> None:
        """Nimm wieder Kommandos an: Aus dem Ende, das ``may_end_now`` erlaubt hat, wird nichts."""
        self._closing = False

    def may_end_now(self) -> bool:
        """Sage, ob der Service enden darf, weil die Maschine aus ist, und nimm dann nichts mehr an.

        SAFETY: Looking and locking are one step. Whoever asks from outside, like an update, always
        sees what was true a moment ago, and in that moment somebody may have switched on.
        """
        refusal = self.refusal()
        if refusal is not None:
            text = f"Der Service sollte enden, läuft aber weiter: {refusal[1]}"
            record("control", "warning", text)
            return False
        self._closing = True
        record("control", "info", "Der Service endet, weil ihn jemand darum bittet.")
        return True

    @property
    def activating(self) -> str | None:
        """Nenne das Profil, auf das die Steuerung gerade wechselt."""
        activation = self._activation
        if activation is None or activation["state"] != "starting":
            return None
        return str(activation["name"])

    @property
    def uses_a_card(self) -> bool:
        """Melde, ob die Steuerung gerade mit einer Karte spricht."""
        is_running = self._in_transition or self._control_state != "failed"
        return is_running and self._session.profile.has_card

    def _restart(self, command_id: str) -> dict[str, object]:
        """Beantworte ``control.restart``: neue Steuerung, gleiches Profil."""
        state: ControlState = "starting" if self._in_transition else self._control_state
        reason = check_restart(state)
        if reason is not None:
            return rejected_response(command_id, reason, _RESTART_REJECTIONS[reason])
        self._begin(self._renew(self._session))
        return accepted_response(command_id)

    def _begin(self, transition: Coroutine[object, object, object]) -> None:
        async def run() -> None:
            try:
                await transition
            except Exception:
                _LOGGER.exception("Der Wechsel der Steuerung ist unerwartet gescheitert.")
                activation = self._activation
                if activation is not None and activation["state"] == "starting":
                    self._set_activation(
                        str(activation["name"]), "failed", "Unerwarteter Fehler, siehe Protokoll."
                    )

        self._transition = asyncio.get_running_loop().create_task(run())

    @property
    def _in_transition(self) -> bool:
        return self._transition is not None and not self._transition.done()

    @property
    def _control_state(self) -> ControlState:
        return self._session.runtime.control_state

    async def _bring_up(self, session: _RuntimeSession) -> bool:
        """Starte die Steuerung der Sitzung. Warum es scheitert, steht danach in der Sitzung."""
        if self._closing:
            return False
        try:
            await _in_own_thread(session.runtime.start)
        except SimulatorRuntimeError:
            return False
        return True

    async def _take_down(self, session: _RuntimeSession) -> None:
        """Beende die Steuerung der Sitzung. Danach ist von ihr nichts mehr übrig."""
        # SAFETY: The machine process stops all motion and switches off before LinuxCNC ends.
        await _in_own_thread(session.runtime.stop)
        # Ihre letzten Ereignisse holt sonst niemand mehr ab.
        self._left_over += session.commands.last_events()

    async def _replace(self, previous: _RuntimeSession, session: _RuntimeSession) -> bool:
        await self._take_down(previous)
        return await self._bring_up(session)

    async def _renew(self, previous: _RuntimeSession) -> None:
        """Starte dasselbe Profil neu.

        SAFETY: The same one, even if the store names another meanwhile. Nobody has confirmed that
        one. Only if it never ran, somebody may have corrected the cause, as the screen asked for
        (B-228). And if it is not settled any more what is in force, nothing starts. Neither if
        nobody can tell: After one second it went on with the old values (B-274).
        """
        profile = previous.profile
        had_none = profile.obstacle is not None
        looking = _in_own_thread(partial(self._what_counts_now, profile))
        try:
            profile = await asyncio.wait_for(looking, _LOOKS_AGAIN_FOR_SECONDS)
        except TimeoutError:
            profile = replace(profile, obstacle=_NOBODY_KNOWS_WHAT_COUNTS)
        self._session = self._new_session(profile)
        self._session.commands.setup.go_on_from(previous.commands.setup)
        ready = await self._replace(previous, self._session)
        activation = self._activation
        if ready and had_none:
            self._set_activation(profile.runtime_name, "ready")
        elif ready and activation is not None and activation["state"] == "failed":
            # Jetzt läuft das vorherige Profil wieder. „Keine Steuerung aktiv" wäre falsch.
            self._set_activation(
                str(activation["name"]), "rolled_back", cast(str | None, activation["message"])
            )

    def _what_counts_now(self, profile: MachineProfile) -> MachineProfile:
        if profile.obstacle is None:
            with suppress(ProfileStoreError):  # Dann nennt ``look_again`` den Grund.
                if self._is_settled():
                    return profile
        return self._look_again()

    async def _switch(
        self,
        name: str,
        candidate: _RuntimeSession,
        on_ready: Callable[[], object],
        on_failed: Callable[[], object],
    ) -> None:
        """Wechsle auf den Kandidaten und bei Misserfolg zurück zum vorherigen Profil."""
        previous = self._session
        self._session = candidate
        if await self._replace(previous, candidate):
            try:
                # Im Thread: Es wartet auf einen Entwurf, der gerade gespeichert wird.
                await asyncio.to_thread(on_ready)
            except ProfileStoreError as error:
                self._set_activation(
                    name, "ready", f"Das Profil läuft, ist aber nicht als aktiv vermerkt: {error}"
                )
                return
            self._set_activation(name, "ready")
            return
        if self._closing:
            return  # Welches gelten soll, fragt dann der nächste Start.
        failure = candidate.runtime.control_failure
        cause = failure.summary if failure is not None else "Der Start wurde abgebrochen."
        self._session = self._new_session(previous.profile)
        recovered = await self._replace(candidate, self._session)
        with suppress(TimeoutError):  # Klemmt die Platte, fragt eben der nächste Start.
            await asyncio.wait_for(_in_own_thread(on_failed), _WAITS_FOR_THE_DISK_SECONDS)
        self._set_activation(name, "rolled_back" if recovered else "failed", cause)

    def _set_activation(self, name: str, state: str, message: str | None = None) -> None:
        self._activation = {"name": name, "state": state, "message": message}
        severity, text = _ACTIVATION_LOG[state]
        severity = "error" if message is not None else severity
        text = text.format(name=name)
        record("profile", severity, text, state=state, message=message)
        if state != "starting":
            # SAFETY: Somebody who has left „Konfiguration“ meanwhile learns only here which profile
            # the machine runs with (B-246).
            told = f"{text} {message}" if message is not None else text
            self._left_over.append(new_event("message", severity, told))

    # ---- Was API-Server und Oberfläche sehen ---------------------------------------------------

    @property
    def measured_at(self) -> float:
        """Nenne die Zeit, von der die Werte in ``snapshot`` sind."""
        return self._session.runtime.measured_at

    def snapshot(self) -> dict[str, object]:
        """Liefere den Status der aktuellen Sitzung, ohne Steuerung mit Platzhaltern.

        Was sich nicht lesen lässt, fehlt.
        """
        snapshot = self._session.commands.snapshot()
        snapshot["profile_activation"] = self._activation
        if self._in_transition:
            # Erst wenn der Vorgang ganz fertig ist, samt Aufräumen nach einem Fehlschlag, nimmt
            # die Aufsicht den nächsten Auftrag an. Bis dahin heißt der Zustand „startet".
            snapshot["activity"] = "starting"
            if "link" in snapshot:
                link = cast(Mapping[str, object], snapshot["link"])
                snapshot["link"] = {**link, "linuxcnc": "starting", "linuxcnc_failure": None}
        return snapshot

    async def execute(
        self, command: Mapping[str, object], client_id: str, arrived_at: float
    ) -> dict[str, object]:
        """Führe ein Kommando aus. ``control.restart`` richtet sich an die Aufsicht selbst."""
        if self._closing:
            return rejected_response(str(command.get("id")), "control_failed", _IS_ENDING)
        if command.get("action") == "control.restart":
            return self._restart(str(command.get("id")))
        return await self._session.commands.execute(command, client_id, arrived_at)

    async def client_disconnected(self, client_id: str) -> None:
        """Beende einem getrennten Client zugeordnete Jogs der aktiven Sitzung."""
        await self._session.commands.client_disconnected(client_id)

    async def close(self) -> None:
        """Halte die Maschine an und beende die Steuerung, auch mitten in einem Vorgang."""
        self._closing = True
        await self._take_down(self._session)
        if self._transition is not None:
            await asyncio.gather(self._transition, return_exceptions=True)

    def program_source_changed(self, name: str) -> None:
        """Ein gespeichertes Programm ist neu, geändert oder gelöscht."""
        self._session.commands.programs.source_changed(name)

    def loaded_program(self) -> bytes | None:
        """Liefere den Text der Laufkopie."""
        copy = self._session.commands.programs.copy
        return None if copy is None else copy.content

    async def loaded_program_preview(self) -> Path:
        """Rechne die Vorschau der Laufkopie."""
        return (await self._session.commands.programs.preview()).document

    async def draft_preview(
        self, name: str, text: str, max_deviation_mm: float, *, has_paths: bool = True
    ) -> Path:
        """Rechne die Vorschau eines noch nicht gespeicherten Textes."""
        programs = self._session.commands.programs
        preview = await programs.preview_draft(name, text, max_deviation_mm)
        return preview.document if has_paths else preview.head

    async def stored_program_preview(self, name: str, max_deviation_mm: float) -> Path:
        """Rechne die Vorschau eines gespeicherten Programms vom jetzigen Stand der Maschine aus."""
        programs = self._session.commands.programs
        return (await programs.preview_stored(name, max_deviation_mm)).document

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere alle neuen Ereignisse der aktiven Sitzung."""
        left_over, self._left_over = self._left_over, []
        events = [*left_over, *self._session.commands.drain_events()]
        try:
            self._log_changes()
        except Exception as error:
            # Ein unlesbarer Status darf keine Meldung aufhalten, die schon vorliegt.
            self._faults.report("Der Zustand der Maschine ließ sich nicht beobachten", error)
        return events

    def _log_changes(self) -> None:
        """Halte Zustandswechsel fest. Der API-Server ruft das alle 0,1 s auf, auch ohne Client."""
        observed = _observed_state(self.snapshot())
        if self._closing and observed["Steuerung"] == _CONTROL_NAMES["failed"]:
            observed["Steuerung"] = "beendet"  # So ist es gewollt, ausgefallen ist nichts.
        for name, value in observed.items():
            before = self._observed.get(name)
            if before is not None and before != value:
                record("state", "info", f"{name}: {before} → {value}", before=before, after=value)
        self._observed.update(observed)

    def machines(self, profile: MachineProfile) -> tuple[MachineFacts, MachineFacts]:
        """Nenne die Maschine, die das Profil beschreibt, und die, die gerade gilt."""
        now = self._session.profile
        return self._facts_about(profile), self._facts_about(now)

    def is_the_same_machine(self, profile: MachineProfile) -> None:
        """Lass die Daten der jetzigen Maschine auch unter dem Namen aus dem Profil gelten."""
        known, new = self._session.profile.identity, profile.identity
        give_another_name(known, new, self._data_root)
        text = f"Die Maschine „{known.name}“ heißt jetzt „{new.name}“. Ihre Daten gelten weiter."
        record("profile", "info", text, before=known.name, after=new.name)

    def _facts_about(self, profile: MachineProfile) -> MachineFacts:
        folder = self._data_directory_for(profile)
        old = self._runtime_directory_for(profile), self._configured_runtime_directory
        facts = facts_about(profile.identity, older_data_for(folder, *old) or folder)
        return replace(facts, folder=folder)

    def _new_session(self, profile: MachineProfile) -> _RuntimeSession:
        runtime_directory = self._runtime_directory_for(profile)
        data_directory = self._data_directory_for(profile)
        if profile.obstacle is None:
            try:
                taken = take_over(
                    data_directory, runtime_directory, self._configured_runtime_directory
                )
                if taken is not None:
                    self._report_taken_over(taken, data_directory)
            except OSError as error:
                # SAFETY: Only the control stays off. Without its zero points and tools the machine
                # would look as if nobody had ever set one.
                text = "Nullpunkte und Werkzeuge ließen sich nicht in den neuen Ordner übernehmen."
                where = f" ({error.filename})" if error.filename else ""
                profile = replace(profile, obstacle=f"{text} {plain_reason(error)}{where}")
        tool_table_store = ToolTableStore(data_directory)
        runtime = SimulatorRuntime(
            profile,
            runtime_directory=runtime_directory,
            data_directory=data_directory,
            tool_table_store=tool_table_store,
            starter_socket=self._starter_socket,
        )
        commands = MachineCommandService(
            runtime,
            profile,
            self._program_store,
            self._preview_service,
            tool_table_store=tool_table_store,
        )
        return _RuntimeSession(profile=profile, runtime=runtime, commands=commands)

    def tell_what_is_restored(self, note: Mapping[str, str]) -> None:
        """Sage, aus welcher Sicherung jetzt alles stammt, auch dem, der nicht dabei war."""
        at = datetime.fromisoformat(note["created_at"]).astimezone()
        told = (
            f"Profile, Nullpunkte, Werkzeuge und Programme stammen jetzt aus der Sicherung vom "
            f"{at:%d.%m.%Y, %H:%M} Uhr. Der Startdialog fragt nach jedem Nullpunkt. Auch die "
            f"Werkzeuglängen sind von damals. Der Stand davor liegt in {note['kept_as']}."
        )
        record("state", "warning", told, **note)
        self._left_over.append(new_event("message", "warning", told))

    def tell_that_the_update_failed(self, told: str) -> None:
        """Sage, warum hier noch die Version von vorher läuft."""
        record("state", "warning", told)
        self._left_over.append(new_event("message", "warning", told))

    def _report_taken_over(self, taken: TakenOver, target: Path) -> None:
        """Sage, woher die Nullpunkte und Werkzeuge kommen.

        SAFETY: Replacing what was in force until yesterday is nothing for the log alone (B-309).
        """
        text = f"Nullpunkte und Werkzeuge aus {taken.source} übernommen."
        record("state", "info", text, source=str(taken.source), target=str(target))
        if taken.before is not None:
            told = (
                "Seit dem letzten Mal hat eine ältere Fassung der Steuerung gearbeitet. Jetzt "
                "gelten ihre Nullpunkte und Werkzeuge, und der Startdialog fragt nach jedem. Die "
                f"davor liegen in {taken.before}."
            )
            self._left_over.append(new_event("message", "warning", told))

    def _runtime_directory_for(self, profile: MachineProfile) -> Path:
        configured = self._configured_runtime_directory
        if configured is None:
            return default_runtime_directory(profile)
        return configured / profile.runtime_name

    def _data_directory_for(self, profile: MachineProfile) -> Path:
        # SAFETY: One folder for each machine, whatever the profile is called. With one for each
        # profile a copy with another speed began without zero points and tools (B-30), with one for
        # all it had those of another machine (B-231).
        return folder_of(profile.identity, self._data_root)

    @property
    def _data_root(self) -> Path:
        return self._configured_runtime_directory or _data_root()


async def _in_own_thread(work: Callable[[], _Result]) -> _Result:
    """Führe ``work`` aus, ohne die Ereignisschleife aufzuhalten.

    SAFETY: Never in the threads of ``asyncio.to_thread``. They may all be waiting for a hanging
    disk, and the machine would go on moving after the end of the service.
    """
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="control")
    try:
        return await asyncio.get_running_loop().run_in_executor(executor, work)
    finally:
        executor.shutdown(wait=False)


_ACTIVATION_LOG: Mapping[str, tuple[Severity, str]] = {
    "starting": ("info", "Profil {name} wird aktiviert."),
    "ready": ("info", "Profil {name} ist aktiv."),
    "rolled_back": ("error", "Profil {name} startet nicht, das vorherige läuft wieder."),
    "failed": ("error", "Profil {name} startet nicht, und keine Steuerung ist aktiv."),
}


def _observed_state(snapshot: Mapping[str, object]) -> dict[str, str]:
    """Fasse zusammen, wessen Wechsel ins Protokoll gehören. Unlesbares fehlt."""
    link = cast(Mapping[str, object], snapshot["link"])
    observed = {"Steuerung": _CONTROL_NAMES[str(link["linuxcnc"])]}
    if link["linuxcnc"] != "connected":
        return observed  # alles Übrige sind nur Platzhalter
    observed |= {
        name: text_of(snapshot[field])
        for name, (field, text_of) in _OBSERVED_FIELDS.items()
        if field in snapshot
    }
    return observed


def _homed_text(homed: Any) -> str:
    return "".join(axis.upper() for axis, done in homed.items() if done) or "keine"


def _program_text(program: Any) -> str:
    state = _PROGRAM_STATE_NAMES[program["state"]]
    return " ".join(part for part in (program["name"], state) if part)


# Dieselben Namen wie in der Oberfläche.
_CONTROL_NAMES = {"starting": "startet", "connected": "bereit", "failed": "ausgefallen"}
_ACTIVITY_NAMES = {
    "starting": "Steuerung startet",
    "failed": "Störung",
    "estop": "Not-Aus",
    "off": "Maschine aus",
    "tool_change": "Werkzeugwechsel",
    "homing": "Referenzfahrt",
    "probing": "Antasten",
    "jogging": "Joggen",
    "setup": "Einrichtbetrieb",
    "program_paused": "Pause",
    "program": "Programm läuft",
    "moving": "Vorgang läuft",
    "idle": "Bereit",
}
_PROGRAM_STATE_NAMES = {
    "none": "keins",
    "loaded": "geladen",
    "active": "aktiv",
    "finished": "fertig",
    "aborted": "abgebrochen",
    "failed": "gestört",
}


_OBSERVED_FIELDS: Mapping[str, tuple[str, Callable[[Any], str]]] = {
    "Tätigkeit": ("activity", _ACTIVITY_NAMES.__getitem__),
    "Referenziert": ("homed", _homed_text),
    "Freigabekette": ("release", lambda release: "frei" if release["granted"] else "aus"),
    "Programm": ("program", _program_text),
}


_IS_ENDING = "Der Service endet gerade."
_RESTART_REJECTIONS: Mapping[RejectionReason, str] = {
    "busy": "Die Steuerung startet bereits.",
    "wrong_mode": "Die Steuerung läuft. Ein Neustart ist nur nach einem Ausfall möglich.",
}


def _activation_blocker(
    snapshot: Mapping[str, object], *, in_transition: bool = False
) -> tuple[str, str] | None:
    """Prüfe die Sicherheitsvorbedingungen vor jedem Profilwechsel."""
    if in_transition:
        return "busy", "Die Steuerung startet gerade. Bitte warten, bis sie bereit ist."
    # SAFETY: Whatever the machine does while it is switched on, a program included, never loses
    # its LinuxCNC runtime.
    if "activity" not in snapshot:
        return "wrong_mode", "Ob die Maschine ausgeschaltet ist, lässt sich gerade nicht lesen."
    if snapshot["activity"] not in {"estop", "off", "failed"}:
        return "wrong_mode", "Aktivierung ist nur bei ausgeschalteter Maschine zulässig."
    return None


def _install_signal_handlers(
    loop: asyncio.AbstractEventLoop,
    end: Callable[[], None],
    end_if_the_machine_is_off: Callable[[], None],
) -> None:
    handlers = {signal.SIGINT: end, signal.SIGTERM: end, signal.SIGUSR1: end_if_the_machine_is_off}
    for number, handler in handlers.items():
        loop.add_signal_handler(number, handler)
