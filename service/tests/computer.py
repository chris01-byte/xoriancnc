"""Ein Rechner aus Attrappen, auf dem install.sh, update.sh und build.sh wirklich laufen.

Echt sind die Skripte, die Units, git und alles, was umbenannt und kopiert wird. Attrappen sind
systemd und alles, was root oder ein Netz bräuchte. Jeder Schritt steht danach in
:attr:`Computer.steps`. An jedem kann der Strom ausfallen, jemand ``Strg+C`` drücken oder ein Befehl
scheitern.

Fällt der Strom aus, ist jede Datei leer, die seit dem letzten ``sync`` geschrieben wurde. So war es
auf einem echten ext4. Nur git wartet von selbst, bis sein Bestand auf der Platte steht.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

Disturbance = Literal["power failure", "lucky power failure", "Ctrl+C", "failure"]
"""Wer ``Strg+C`` drückt, drückt es oft mehrmals. Es trifft deshalb auch jeden weiteren Schritt.
Mit Glück steht bei einem Stromausfall schon alles auf der Platte."""

_MOVED: Final = ("/etc/", "/var/lib/xoriancnc", "/home/", "/run/xoriancnc")
"""Diese Ordner liegen hier im Ordner des Tests."""

_REAL: Final = ("cp", "mv", "rm", "touch", "install")
_PRETENDED: Final = (
    *("id", "chown", "useradd", "usermod", "runuser", "systemctl", "sync"),
    *("git", "npm", "node", "python3", "curl", "df", "pgrep"),
    *("linuxcnc", "openssl", "xset", "unclutter", "chromium"),
)

_WRITTEN_BY: Final = {
    **{f"GIT_{role}_NAME": "Test" for role in ("AUTHOR", "COMMITTER")},
    **{f"GIT_{role}_EMAIL": "test@example.invalid" for role in ("AUTHOR", "COMMITTER")},
}

_COMMAND: Final = r"""#!/usr/bin/env bash
computer=@COMPUTER@
program="$computer/opt/xoriancnc"
name="${0##*/}"
PATH="${PATH#*:}"  # Ab hier die echten Befehle.

# Alles außer dem Bestand von git, mit Weg. Benennt jemand eine Datei um, bleibt sie dieselbe.
files() {
  find "$computer"/{etc,opt,var} -name .git -prune -o -type f -printf '%i:%T@:%s %p\n'
}
settle() { files | cut -d ' ' -f 1 > "$computer/on-disk"; }
lose_what_is_not_on_the_disk() {
  files | while read -r file path; do
    grep -qxF "$file" "$computer/on-disk" || : > "$path"
  done
}

# Diese beiden ruft nur der Test auf. Sie sind keine Schritte.
case "$name" in
  settle) settle; exit ;;
  lose) lose_what_is_not_on_the_disk; exit ;;
esac

# Was ein Befehl hinterlässt, der mittendrin aufhört.
stop_halfway() {
  case "$step" in
    "cp -a "*) mkdir -p "${!#}" ;;
    *" merge "*|*" --keep "*)
      # Ist ihm etwas im Weg, fängt git gar nicht erst an.
      git -C "$program" read-tree --dry-run -m -u HEAD "${!#}" 2>/dev/null || return 0
      git -C "$program" diff --name-only --no-renames HEAD "${!#}" | while read -r file; do
        mkdir -p "$(dirname "$program/$file")"
        : > "$program/$file"
      done
      ;;
  esac
}

step="$name $*"
printf '%s\n' "${step//$'\n'/ }" >> "$computer/steps"
mapfile -t steps < "$computer/steps"
if [[ -e "$computer/disturbance" ]]; then
  { read -r where; read -r kind; } < "$computer/disturbance"
  is_here=false
  # shellcheck disable=SC2053
  if [[ "${#steps[@]}" == "$where" || "$step" == $where ]]; then
    is_here=true
    stop_halfway "$@"
  fi
  if [[ "$kind" == Ctrl+C ]] && ((${#steps[@]} >= where)); then
    kill -INT 0
  elif [[ "$is_here" == true ]]; then
    case "$kind" in
      *"power failure")
        [[ "$step" != *@(" merge "|" --keep ")* ]] || printf DIRC > "$program/.git/index.lock"
        [[ "$kind" == lucky* ]] || lose_what_is_not_on_the_disk
        kill -KILL 0
        ;;
      failure) exit 1 ;;
      *) echo "Unbekannte Störung: $kind" >&2; kill -KILL 0 ;;
    esac
  fi
fi
if [[ -e "$computer/failing" ]]; then
  read -r pattern < "$computer/failing"
  if [[ "$step" == $pattern ]]; then
    stop_halfway "$@"
    exit 1
  fi
fi

value() { sed -n "s/^$1=//p" "$computer/loaded/$2" 2>/dev/null | head -n 1; }

begin_service() {
  [[ ! -e "$computer/service" ]] || return 0
  local before home
  before="$(value ExecStartPre xoriand.service)"
  # shellcheck disable=SC2086
  if [[ -n "$before" ]]; then PATH="$computer/bin:$PATH" ${before#-+} || true; fi
  home="$(value Environment=HOME xoriand.service)"
  [[ -x "$program/.venv/bin/python" && -e "$program/ui/dist/version" ]] || return 1
  mkdir -p "$home/.xoriancnc"
  printf '%s\n' "$(< "$program/.venv/version")" "$(< "$program/ui/dist/version")" "$home" \
    > "$computer/service"
}

control() {
  [[ "$1" != --no-block ]] || shift
  local verb="$1" unit
  shift
  case "$verb" in
    daemon-reload)
      rm -rf "$computer/loaded"
      cp -r "$computer/etc/systemd/system" "$computer/loaded"
      ;;
    show)
      case "$*" in
        *ActiveState*) if [[ -e "$computer/service" ]]; then echo active; else echo inactive; fi ;;
        *User*) value User xoriand.service ;;
      esac
      ;;
    enable) for unit in "$@"; do touch "$computer/enabled-$unit"; done ;;
    stop|start|restart)
      for unit in "$@"; do
        [[ "$unit" != systemd-journald.service ]] || continue
        [[ -e "$computer/loaded/$unit" ]] \
          || cp "$computer/etc/systemd/system/$unit" "$computer/loaded/" 2>/dev/null || return 5
        if [[ "$unit" == xoriand.service ]]; then
          [[ "$verb" == start ]] || rm -f "$computer/service"
          [[ "$verb" == stop ]] || begin_service
        else
          [[ "$verb" == start ]] || rm -f "$computer/kiosk"
          if [[ "$verb" != stop ]]; then
            [[ "$(value Wants "$unit")" != xoriand.service ]] || begin_service
            touch "$computer/kiosk"
          fi
        fi
      done
      ;;
  esac
}

case "$name" in
  id) if [[ "$*" == -u ]]; then echo 0; else echo 1000; fi ;;
  systemctl) control "$@" ;;
  runuser) shift 3; PATH="$computer/bin:$PATH" exec "$@" ;;
  curl)
    [[ -e "$computer/service" ]] || exit 7
    cat "$computer/health"
    ;;
  install)
    arguments=()
    while (($# > 0)); do
      case "$1" in
        -o|-g) shift 2 ;;
        *) arguments+=("$1"); shift ;;
      esac
    done
    install "${arguments[@]}"
    ;;
  npm)
    if [[ "$*" == *"run build" ]]; then
      mkdir -p "$2/dist"
      cp "$2/../version" "$2/dist/version"
      [[ ! -e "$computer/health-after-build" ]] \
        || cp "$computer/health-after-build" "$computer/health"
    fi
    ;;
  python3)
    if [[ "$1 $2" == "-m venv" ]]; then
      folder="${!#}"
      mkdir -p "$folder/bin"
      cp "$program/version" "$folder/version"
      cp "$computer/python" "$folder/bin/python"
      printf '#!%s/bin/python\n' "$folder" > "$folder/bin/xoriand"
      printf 'command = %s\n' "$folder" > "$folder/pyvenv.cfg"
    else
      exec python3 "$@"
    fi
    ;;
  df)
    place=program
    [[ "${!#}" == "$program"* ]] || place=data
    printf 'Avail\n%8s\n' "$(cat "$computer/free-for-$place" 2>/dev/null || echo 9999)"
    ;;
  pgrep) [[ -e "$computer/git-runs" ]] ;;
  sync) settle ;;
  chown) rm -f "$computer/belongs-to-somebody" ;;
  git)
    # Fremden Ordnern traut git nur, wenn man es ihm sagt. Auf den Rechnern von GitHub steht das
    # schon in den Einstellungen, hier nur für die Gegenstelle. Die liegt in Wirklichkeit im Netz.
    export GIT_CONFIG_SYSTEM=/dev/null GIT_CONFIG_GLOBAL="$computer/gitconfig"
    [[ ! -e "$computer/belongs-to-somebody" ]] || export GIT_TEST_ASSUME_DIFFERENT_OWNER=1
    exec git "$@"
    ;;
  cp|mv|rm|touch) exec "$name" "$@" ;;
esac
"""

_PYTHON: Final = r"""#!/usr/bin/env bash
# Das Python einer Fassung. Es kennt nur den Probelauf.
computer=@COMPUTER@
if [[ "$*" == "-m xoriand --check"* ]]; then
  printf '%s\n' "check $HOME $*" >> "$computer/steps"
  [[ ! -e "$computer/unfit" ]] || exit 2
fi
"""

_OLD_SERVICE: Final = """[Service]
User=xorian
WorkingDirectory=@PLACE@
Environment=HOME=@HOME@
ExecStart=@PROGRAM@/.venv/bin/python -m xoriand --profile @PLACE@/profiles/sim.toml \
--lan-access-config x
"""
_OLD_KIOSK: Final = """[Unit]
Wants=xoriand.service
After=xoriand.service
"""


@dataclass(frozen=True)
class Service:
    """Der laufende Dienst: seine Fassung, die seiner Oberfläche und wo seine Daten liegen."""

    program: str
    interface: str
    home: Path


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if old in text:
        path.write_text(text.replace(old, new), encoding="utf-8")


class Computer:
    """Ein Rechner, auf dem das Repository unter ``/opt/xoriancnc`` liegt."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.program = folder / "opt/xoriancnc"
        self.data = folder / "var/lib/xoriancnc"
        self.old_home = folder / "home/xorian"
        self._branch = "main"
        self._path = f"{folder}/bin:{os.environ['PATH']}"

    @classmethod
    def assemble(cls, folder: Path, repository_root: Path) -> Computer:
        """Baue einen neuen, auf dem noch nichts eingerichtet ist."""
        computer = cls(folder)
        for place in ("bin", "etc/systemd/system", "etc/gdm3", "loaded", "var/lib", "home/xorian"):
            (folder / place).mkdir(parents=True)
        cls._write(folder / "etc/gdm3/custom.conf", "[daemon]")
        shutil.copytree(
            repository_root / "deploy",
            computer.program / "deploy",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        for path in computer.program.rglob("*"):
            if path.suffix in {".sh", ".service"}:
                for place in _MOVED:
                    _replace(path, place, f"{folder}{place}")
        cls._write(computer.program / "profiles/sim.toml", "")
        cls._write(computer.program / "version", "new")
        shutil.copy(repository_root / ".gitignore", computer.program)
        computer._begin_repository()
        (computer.program / "ui").mkdir()
        # Bis git 2.45 zählt der Weg so, wie er dasteht, danach nur ein ganzer.
        origins = "".join(f"directory = {way}/origin.git\n" for way in ("../..", folder))
        cls._write(folder / "gitconfig", f"[safe]\n{origins}")
        for name, text in {"command": _COMMAND, "python": _PYTHON}.items():
            cls._write(folder / name, text.replace("@COMPUTER@", str(folder)))
            (folder / name).chmod(0o755)
        for name in (*_REAL, *_PRETENDED, "settle", "lose"):
            (folder / "bin" / name).symlink_to("../command")
        computer.says("idle")
        return computer

    def copy(self, folder: Path) -> Computer:
        """Baue noch einen in genau demselben Zustand."""
        shutil.copytree(self.folder, folder, symlinks=True)
        for path in folder.rglob("*"):
            in_git = {".git", "origin.git"} & set(path.relative_to(folder).parts)
            if path.is_file() and not path.is_symlink() and not in_git:
                _replace(path, str(self.folder), str(folder))
        copied = Computer(folder)
        copied._branch = self._branch
        # In den Skripten steht der Ordner, und für git wären sie deshalb geändert.
        scripts = copied.git("ls-files", "deploy").split()
        copied.git("update-index", "--assume-unchanged", *scripts)
        return copied

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{text}\n", encoding="utf-8")

    def git(self, *arguments: str, place: str = "opt/xoriancnc") -> str:
        """Rufe git auf, ohne dass es unter den Schritten steht."""
        return subprocess.run(
            ["git", "-C", str(self.folder / place), *arguments],
            check=True,
            capture_output=True,
            text=True,
            env={"PATH": os.environ["PATH"], "HOME": str(self.folder), **_WRITTEN_BY},
        ).stdout

    def _begin_repository(self) -> None:
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("add", ".")
        self.git("commit", "--quiet", "--message=new")
        self.git("clone", "--quiet", "--bare", "opt/xoriancnc", "origin.git", place=".")
        # Mit einem Weg von hier aus gilt das auch in jeder Kopie.
        self.git("remote", "add", "origin", "../../origin.git")
        self.git("fetch", "--quiet", "origin")
        self.git("branch", "--quiet", "--set-upstream-to=origin/main")

    # ---- Vorgeschichte -----------------------------------------------------------------------

    def is_cloned_with(self, option: str) -> None:
        """Lege den Bestand von git neu an, so wie ``git clone`` mit dieser Angabe."""
        address = f"file://{self.folder}/origin.git"  # Aus einem Ordner klont git sonst alles.
        only = ("--no-checkout", "--branch", self._branch, option)
        self.git("clone", "--quiet", *only, address, "elsewhere", place=".")
        shutil.rmtree(self.program / ".git")
        (self.folder / "elsewhere/.git").rename(self.program / ".git")
        (self.folder / "elsewhere").rmdir()
        self.git("reset", "--quiet")

    def follows(self, branch: str) -> None:
        """Lege diese Fassung auf einen eigenen Zweig. Auf ``main`` steht die davor, noch ohne
        ``build.sh``."""

        def commit(name: str, *parents: str) -> str:
            tree = self.git("write-tree").strip()
            return self.git("commit-tree", tree, *parents, "-m", name).strip()

        self.git("rm", "--quiet", "--cached", "deploy/build.sh")
        old = commit("old")
        self.git("add", "deploy/build.sh")
        new = commit("new", "-p", old)
        self.git("branch", "--quiet", "--move", branch)
        self.git("update-ref", "HEAD", new)
        self.git("push", "--quiet", "--force", "origin", f"{old}:refs/heads/main", branch)
        self.git("branch", "--quiet", f"--set-upstream-to=origin/{branch}")
        self._branch = branch

    def is_merged(self, how: Literal["merge", "squash", "fast forward", "with more"]) -> str:
        """Übernimm den eigenen Zweig in ``main``. Er bleibt stehen, das tut GitHub auch.

        ``with more``: Auf ``main`` war schon etwas anderes dazugekommen. Zurück kommt der Name.
        """
        self.git("clone", "--quiet", "--branch", self._branch, "origin.git", "elsewhere", place=".")
        if how == "with more":
            self._write(self.folder / "elsewhere/more", "more")
            self.git("add", ".", place="elsewhere")
        parents = ["-p", "origin/main", *(["-p", "HEAD"] if how == "merge" else [])]
        tree = self.git("write-tree", place="elsewhere").strip()
        merged = self.git("commit-tree", tree, *parents, "-m", "merged", place="elsewhere").strip()
        merged = "HEAD" if how == "fast forward" else merged
        self.git("push", "--quiet", "origin", f"{merged}:refs/heads/main", place="elsewhere")
        shutil.rmtree(self.folder / "elsewhere")
        merged_branch, self._branch = self._branch, "main"
        return merged_branch

    def begins_anew(self, branch: str) -> None:
        """Lass den Zweig an der Gegenstelle dort beginnen, wo ``main`` gerade steht."""
        self.git("update-ref", f"refs/heads/{branch}", "refs/heads/main", place="origin.git")

    def takes_over_main(self, branch: str) -> None:
        """Übernimm ``main`` in den Zweig, wie der Knopf „Update branch“ auf GitHub."""
        self.git("clone", "--quiet", "--branch", branch, "origin.git", "elsewhere", place=".")
        ours = ("--strategy-option=ours", "--message=main taken over")
        self.git("merge", "--quiet", *ours, "origin/main", place="elsewhere")
        self.git("push", "--quiet", "origin", branch, place="elsewhere")
        shutil.rmtree(self.folder / "elsewhere")

    def takes_back(self, branch: str) -> None:
        """Nimm auf dem Zweig das Letzte zurück. Danach steht dort wieder, was davor stand."""
        self.git("clone", "--quiet", "--branch", branch, "origin.git", "elsewhere", place=".")
        self.git("revert", "--no-edit", "HEAD", place="elsewhere")
        self.git("push", "--quiet", "origin", branch, place="elsewhere")
        shutil.rmtree(self.folder / "elsewhere")

    def has_commit_of_its_own(self) -> Path:
        """Halte auf dem Rechner etwas fest, das es auf GitHub nicht gibt."""
        mine = self.program / "profiles/mine.toml"
        self._write(mine, "mine")
        self.git("add", str(mine))
        self.git("commit", "--quiet", "--message=my own mill")
        return mine

    def loses_branch(self, branch: str) -> None:
        """Lösche ihn an der Gegenstelle."""
        self.git("update-ref", "-d", f"refs/heads/{branch}", place="origin.git")

    def has_version(self, version: str) -> None:
        """Lege eine gebaute Fassung an ihren Platz."""
        self._write(self.program / ".venv/version", version)
        self._write(self.program / "ui/dist/version", version)
        python = self.program / ".venv/bin/python"
        python.parent.mkdir()
        shutil.copy(self.folder / "python", python)

    def has_installation_from_before(self, place: Path | None = None) -> None:
        """Richte den Rechner so ein, wie es install.sh vor LP-8 tat, und schalte ihn ein.

        ``place`` ist der Ordner, in dem das Programm damals lag, wenn es ein anderer war.
        """
        self.has_version("old")
        units = self.folder / "etc/systemd/system"
        service = _OLD_SERVICE.replace("@HOME@", str(self.old_home))
        service = service.replace("@PROGRAM@", str(self.program))
        service = service.replace("@PLACE@", str(place or self.program))
        (units / "xoriand.service").write_text(service, encoding="utf-8")
        (units / "xorian-kiosk.service").write_text(_OLD_KIOSK, encoding="utf-8")
        for unit in ("xoriand.service", "xorian-kiosk.service"):
            (self.folder / f"enabled-{unit}").touch()
        self.switch_on()

    def publish(
        self,
        version: str,
        *changed: Path,
        turns_into_a_file: str | None = None,
        branch: str | None = None,
    ) -> None:
        """Veröffentliche eine Fassung: ``version`` und ``changed`` sind anders, eine kommt dazu.

        In ``changed`` steht am Ende eine Zeile mehr. ``turns_into_a_file`` war vorher ein Ordner.
        """
        branch = branch or self._branch
        self.git("clone", "--quiet", "--branch", branch, "origin.git", "elsewhere", place=".")
        for name in ("version", f"profiles/{version}.toml"):
            self._write(self.folder / "elsewhere" / name, version)
        for path in changed:
            with (self.folder / "elsewhere" / path.relative_to(self.program)).open("a") as file:
                file.write("# Neu\n")
        if turns_into_a_file is not None:
            shutil.rmtree(self.folder / "elsewhere" / turns_into_a_file)
            self._write(self.folder / "elsewhere" / turns_into_a_file, version)
        self.git("add", ".", place="elsewhere")
        self.git("commit", "--quiet", f"--message={version}", place="elsewhere")
        self.git("push", "--quiet", "origin", branch, place="elsewhere")
        shutil.rmtree(self.folder / "elsewhere")

    def pull_halfway(self, *, committed: bool) -> None:
        """Hole die neue Fassung so weit wie git, bevor der Strom ausfiel. Der Vermerk liegt da."""
        self.git("fetch", "--quiet")
        before, target = (self.git("rev-parse", name).strip() for name in ("HEAD", "@{upstream}"))
        self.git("merge", "--quiet", "--ff-only", target)
        if not committed:
            self.git("reset", "--quiet", "--soft", before)
        self._write(self.program / ".half-pulled", f"{before} {target}")

    # ---- Was der Service sagt und tut --------------------------------------------------------

    def says(
        self, activity: str | None, *, spindle_turns: bool = False, later: bool = False
    ) -> None:
        """Lege fest, was der laufende Service meldet, auf Wunsch erst nach dem Bauen."""
        health = {"v": 1, "linuxcnc": "connected", "activity": activity}
        health["spindle_turns"] = spindle_turns
        name = "health-after-build" if later else "health"
        self._write(self.folder / name, json.dumps(health))

    @property
    def service(self) -> Service | None:
        """Der laufende Dienst."""
        try:
            program, interface, home = (self.folder / "service").read_text("utf-8").splitlines()
        except FileNotFoundError:
            return None
        return Service(program, interface, Path(home))

    @property
    def has_window(self) -> bool:
        """Ob am Bildschirm ein Fenster steht."""
        return (self.folder / "kiosk").exists()

    @property
    def zero_point(self) -> str | None:
        """Der Nullpunkt, mit dem der Dienst gerade arbeitet."""
        assert self.service is not None
        path = self.service.home / ".xoriancnc/zero"
        return path.read_text("utf-8").strip() if path.exists() else None

    @zero_point.setter
    def zero_point(self, value: str) -> None:
        assert self.service is not None
        self._write(self.service.home / ".xoriancnc/zero", value)

    # ---- Was geschieht -----------------------------------------------------------------------

    def run(
        self, script: str, *arguments: str, **given: object
    ) -> subprocess.CompletedProcess[str]:
        """Führe ein Skript aus ``deploy`` aus, so wie root es täte. ``given`` steht im Umfeld."""
        # Seit dem letzten ist so viel Zeit vergangen, dass alles auf der Platte steht.
        self._call("settle")
        (self.folder / "steps").write_text("", encoding="utf-8")
        environment = {"PATH": self._path, "HOME": str(self.folder), "LANG": "C.UTF-8"}
        environment |= {name: str(value) for name, value in given.items()}
        return subprocess.run(
            # Läuft der Test im Hintergrund, erbt er sonst taube Ohren für ``Strg+C``.
            ["env", "--default-signal", "bash", str(self.program / "deploy" / script), *arguments],
            check=False,
            capture_output=True,
            text=True,
            env=environment,
            start_new_session=True,
            timeout=60,
        )

    def types(self, command: str) -> None:
        """Gib ein, was eine Meldung oder die Anleitung nennt, so als wäre man schon root."""
        command = command.replace("sudo ", "")
        if str(self.folder) not in command:
            command = command.replace("/opt/", f"{self.folder}/opt/")
        address = "https://github.com/chris01-byte/xoriancnc.git"
        command = command.replace(address, f"{self.folder}/origin.git")
        environment = {"PATH": self._path, "HOME": str(self.folder), "LANG": "C.UTF-8"}
        subprocess.run(["bash", "-ec", command], check=True, env=environment, cwd="/")

    @property
    def steps(self) -> list[str]:
        """Alle Befehle des letzten Skripts, die etwas verändern oder jemanden fragen."""
        return (self.folder / "steps").read_text("utf-8").splitlines()

    def systemctl(self, *arguments: str) -> int:
        """Rufe systemctl auf, so wie ein Mensch am Terminal."""
        return self._call("systemctl", *arguments)

    def _call(self, name: str, *arguments: str) -> int:
        command = [str(self.folder / "bin" / name), *arguments]
        return subprocess.run(command, check=False, env={"PATH": self._path}).returncode

    def loses_power(self) -> None:
        """Lass den Strom ausfallen, ein paar Sekunden nach dem letzten Skript, und schalte ein."""
        self._call("lose")
        self.switch_on()

    def switch_on(self) -> None:
        """Starte den Rechner. Danach läuft, was eingerichtet ist."""
        self.disturb(0, None)
        self.fails(None)
        for name in ("service", "kiosk"):
            (self.folder / name).unlink(missing_ok=True)
        self.systemctl("daemon-reload")
        for unit in ("xoriand.service", "xorian-kiosk.service"):
            if (self.folder / f"enabled-{unit}").exists():
                self.systemctl("start", unit)

    def disturb(self, step: int | str, kind: Disturbance | None) -> None:
        """Störe das nächste Skript bei diesem Schritt, nach seiner Nummer oder einem Muster."""
        place = self.folder / "disturbance"
        if kind is None:
            place.unlink(missing_ok=True)
        else:
            self._write(place, f"{step}\n{kind}")

    def fails(self, pattern: str | None) -> None:
        """Lass jeden Befehl scheitern, auf den das Muster passt."""
        place = self.folder / "failing"
        if pattern is None:
            place.unlink(missing_ok=True)
        else:
            self._write(place, pattern)

    def has_free(self, mebibytes: int, place: Literal["program", "data"]) -> None:
        """Lege fest, wie viel Platz dafür auf der Platte noch frei ist."""
        self._write(self.folder / f"free-for-{place}", str(mebibytes))

    def does_not_fit(self) -> None:
        """Lass den Probelauf der neuen Fassung scheitern."""
        (self.folder / "unfit").touch()
