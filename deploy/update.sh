#!/usr/bin/env bash
# Aktualisiert XorianCNC nur, während die Maschine nichts tut.
set -euo pipefail
umask 022

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
health_url="${XORIAN_HEALTH_URL:-http://127.0.0.1:8400/api/v1/health}"

die() {
  printf 'update.sh: %s\n' "$*" >&2
  exit 1
}

"$script_directory/require-rest.sh" "$health_url" || die 'Update abgebrochen.'

if [[ "$(id -u)" -ne 0 ]]; then
  die 'Bitte als root ausführen (zum Beispiel: sudo deploy/update.sh).'
fi
exec 9<"$repository_root"
flock --nonblock 9 || die 'Es läuft schon ein Update oder eine Installation.'

# Wie auch immer das hier endet, danach laufen beide Dienste, auch wenn sie jemand angehalten hat, weil
# require-rest.sh es verlangt. Was vom Tausch noch fehlt, holt xoriand.service beim Start nach.
start_both() {
  [[ ! -e /etc/systemd/system/xoriand.service ]] \
    || systemctl --no-block start xoriand.service xorian-kiosk.service || true
}
trap start_both EXIT
[[ -x "$repository_root/.venv/bin/python" ]] || die 'Virtuelle Umgebung fehlt; zuerst deploy/install.sh ausführen.'
command -v git >/dev/null 2>&1 || die 'Voraussetzung fehlt: git'
command -v npm >/dev/null 2>&1 || die 'Voraussetzung fehlt: npm'
service_user="$(systemctl show --property=User --value xoriand.service)"
# SAFETY: Nur die jetzige Unit holt beim Start nach, was nach einem Stromausfall vom Tausch noch fehlt.
if [[ -z "$service_user" ]] || ! grep -qs -- 'build.sh --finish' /etc/systemd/system/xoriand.service; then
  die 'Der Dienst xoriand ist nicht oder noch wie vor LP-8 eingerichtet; zuerst deploy/install.sh ausführen.'
fi

# Von sich aus wartet git nicht, bis alles auf der Platte ist. Fällt der Strom aus, ist sonst auch der
# Bestand von git selbst unbrauchbar. Wer eine Datei ausführen darf, ist nach dem Kopieren von einem
# Stick vielleicht anders. Geändert ist sie deshalb nicht.
in_repository() {
  git -C "$repository_root" -c core.fsync=all -c core.fileMode=false "$@"
}

# Fällt der Strom aus, während git die Dateien schreibt, oder ist die Platte voll, kommt der neue Stand
# nur halb an, und daran scheitert dann jedes weitere Update. Hier steht, von wo nach wo es ging, aber
# nur, wenn nichts von jemand anderem im Weg war.
half_pulled="$repository_root/.half-pulled"
undo_half_a_pull() {
  local before='' target='' head
  [[ -e "$half_pulled" ]] || return 0
  read -r before target < "$half_pulled" || true
  # Ist er nicht zu lesen, kam auch er nicht mehr auf die Platte. Dann hatte git noch nichts geschrieben.
  if [[ ! "$before $target" =~ ^[0-9a-f]{40,}\ [0-9a-f]{40,}$ ]]; then
    rm -f "$half_pulled"
    return 0
  fi
  head="$(in_repository rev-parse HEAD)" || return 1
  # Hat inzwischen jemand einen anderen Stand geholt, geht er den Vermerk nichts mehr an. Und ist der
  # neue ganz angekommen, blieb nur der Vermerk liegen.
  if [[ "$head" == "$before" ]] \
    || { [[ "$head" == "$target" ]] && ! with_pulled_files ADMT diff --quiet "$target"; }; then
    in_repository reset --quiet "$before" || return 1
    # Nur, was git selbst angefasst hat. Alles andere gehört jemand anderem. Zuerst das Neue: Wo jetzt
    # eine Datei liegt, war vorher vielleicht ein Ordner.
    with_pulled_files A rm || return 1
    with_pulled_files a restore --source="$before" || return 1
  fi
  sync  # Erst muss alles auf der Platte stehen, dann darf der Vermerk weg.
  rm -f "$half_pulled"
}
# with_pulled_files FILTER BEFEHL: ruft git für alle Dateien auf, in denen sich beide Stände so
# unterscheiden. A sind die, die erst der neue mitbringt, a alle anderen, ADMT alle zusammen.
with_pulled_files() {
  local filter="$1"
  shift
  local command=(git -c core.fileMode=false --literal-pathspecs "$@")
  [[ "$1" != rm ]] || command=(rm -f)  # In git selbst stehen sie nicht.
  in_repository diff --name-only -z --no-renames --diff-filter="$filter" "$before" "$target" \
    | (cd "$repository_root" && xargs -0 -r "${command[@]}" --)
}

bring_back() {
  trap '' HUP INT TERM  # Sonst bricht ein zweites Strg+C auch das hier ab.
  start_both
  undo_half_a_pull || true
}
trap bring_back EXIT
trap 'bring_back; exit 130' HUP INT TERM

# Nach einem Stromausfall findet git seine eigenen Sperren noch vor und gibt dann auf. Hat jemand von
# Hand mit „git pull“ geholt, sind auch Dateien von git leer, und daran scheitert jedes weitere Holen.
pgrep -x git >/dev/null \
  || find "$repository_root/.git" -type f \( -name '*.lock' -o -empty \) -delete || true
# see ABSCHNITT: sagt, wo in der Anleitung steht, was hilft, auch wenn sie hier selbst nicht ganz ankam.
see() {
  printf '%s\n' "Was hilft, steht in docs/service/kiosk-betrieb.md unter: $1. Dieselbe Seite im Netz:" \
    https://github.com/chris01-byte/xoriancnc/blob/claude/hopeful-maxwell-tedi6s/docs/service/kiosk-betrieb.md \
    'Gibt es sie dort nicht mehr, main statt claude/hopeful-maxwell-tedi6s einsetzen.'
}
exactly='Genau die Fassung von GitHub nehmen'
broken="Klagt git über $repository_root: $(see 'Git kann den Ordner nicht lesen')"
undo_half_a_pull \
  || die "Das letzte Update kam nur halb an und lässt sich nicht zurücknehmen. Ist die Platte voll?
$broken"
# SAFETY: Fiel der Strom aus, während jemand von Hand etwas holte, sind Skripte vielleicht leer. Ein leeres
# require-rest.sh hielte jede Maschine für ruhend, und ein leeres build.sh baute nichts und klagte nicht.
for script in "$script_directory"/*.sh; do
  [[ -s "$script" ]] \
    || die "$script ist leer, wie nach einem Stromausfall. $(see 'Nach einem Stromausfall mitten im Update')"
done

# Wer nur einen Zweig geklont hat (--single-branch, --depth), bekäme main nie zu sehen.
all_branches='+refs/heads/*:refs/remotes/origin/*'
if ! in_repository config --get-all remote.origin.fetch | grep -xF -- "$all_branches" >/dev/null; then
  in_repository config --add remote.origin.fetch "$all_branches" || true
  sync
fi
not_fetched="Der neue Stand ließ sich nicht holen, es bleibt bei der alten Fassung. Fehlt das Netz?
$broken"
# Ohne --prune gälte ein Zweig, den es nicht mehr gibt, für immer als unverändert.
if ! in_repository fetch --quiet --prune || ! before="$(in_repository rev-parse HEAD)" \
  || ! in_repository rev-parse --verify --quiet origin/main >/dev/null; then
  die "$not_fetched"
fi
branch="$(in_repository symbolic-ref --quiet --short HEAD || true)"
followed="$(in_repository rev-parse --abbrev-ref '@{upstream}' 2>/dev/null || true)"
target="$(in_repository rev-parse --verify --quiet '@{upstream}' || true)"
goes_over_to_main=false

# SAFETY: Mit einer Fassung von vor LP-8 öffnete der Kiosk eine Seite ohne Zugang und ohne „Stopp“.
main_is_new_enough() {
  in_repository cat-file -e origin/main:deploy/build.sh 2>/dev/null
}
# main_had SEIT COMMITS…: Hatte main genau den Inhalt eines dieser Stände, und zwar erst, seit es sich vom
# Stand SEIT getrennt hat? Ist SEIT leer, zählt alles. Nach dem Übernehmen heißen die Commits dort
# vielleicht anders, der Inhalt ist derselbe.
main_had() {
  local since="$1" contents
  shift
  contents="$(in_repository log --format=%T "$@" --)"
  # Mit „grep -q“ bräche git mittendrin ab, und das gälte als Nein.
  [[ -n "$contents" ]] \
    && in_repository log --format=%T origin/main ${since:+"^$since"} -- | grep -xF -- "$contents" >/dev/null
}
# Übernommen ist der Zweig auch, wenn erst ein neuerer Stand als der eingerichtete in main steckt. Was er
# selbst aus main geholt hat, zählt nicht. Und nimmt er nur zurück, was er getan hat, sieht er wieder so
# aus wie main, bevor er begann.
is_merged() {
  main_had "" -1 "$before" && return 0
  [[ -n "$target" ]] || return 1
  in_repository merge-base --is-ancestor "$target" origin/main \
    || main_had "$before" -1 "$target" || main_had "$before" "$before..$target" ^origin/main
}
# Was gibt es nur auf diesem Rechner? Ein Update darf nichts davon verwerfen.
own=""
if [[ -n "$target" ]] && ! main_had "" -1 "$before"; then
  own="$(in_repository log -n 5 --format='  %h %s' "$before" ^"$target" ^origin/main --)"
fi
# GitHub lässt einen übernommenen Zweig stehen. Ohne das hier bekäme die Maschine nie mehr etwas Neues,
# und ginge es auf ihm weiter, auch das, was noch niemand übernommen hat. Ein Zweig, der mit Absicht
# hinter main bleibt, gälte hier auch als übernommen. So einen gibt es nicht.
if [[ -n "$branch" && "$followed" != origin/main ]] && main_is_new_enough && is_merged; then
  followed=origin/main
  target="$(in_repository rev-parse origin/main)"
  goes_over_to_main=true
fi
if [[ -z "$target" ]]; then
  why="Den Zweig $branch, dem diese Installation folgt, gibt es auf GitHub nicht mehr."
  [[ -n "$branch" ]] || why='Diese Installation folgt keinem Zweig.'
  main_is_new_enough || die "$why Es bleibt bei der alten Fassung, in main steht nur eine noch ältere.
Der neue ist wohl der, der hier zuletzt geändert wurde: https://github.com/chris01-byte/xoriancnc/branches
$(see "$exactly")"
  die "$why Es bleibt bei der alten Fassung.
Um von jetzt an main zu folgen, eingeben:

sudo sh -c \"git -c safe.directory='*' -c core.fsync=all -C $repository_root switch -f -C main origin/main && sync\"

Das verwirft eigene Änderungen am Programm, und in main steht vielleicht eine etwas ältere Fassung als hier.
Danach das Update wiederholen."
fi
move=(merge --ff-only)
if in_repository merge-base --is-ancestor "$target" "$before"; then
  own=""  # Es gibt nichts Neues, und dann bleibt alles, wie es ist.
elif [[ "$goes_over_to_main" == true ]]; then
  move=(reset --quiet --keep)  # Wie merge, nur darf die Vorgeschichte eine andere sein.
fi
[[ -z "$own" ]] || die "Diese Installation enthält etwas, das es auf GitHub nicht oder nicht mehr gibt:
$own
Entweder hat es jemand auf diesem Rechner festgehalten (git commit), oder der Zweig hat auf GitHub neu
begonnen. Damit nichts verloren geht, bleibt es bei der alten Fassung. Wird es nicht mehr gebraucht:
$(see "$exactly")"
[[ "$goes_over_to_main" == false ]] \
  || printf 'Der Zweig %s ist in main übernommen. Diese Installation wechselt jetzt zu main.\n' "$branch"

in_repository update-index -q --refresh || true  # Sonst gilt als geändert, was nur jemand berührt hat.
if in_repository read-tree --dry-run -m -u "$before" "$target"; then
  printf '%s %s\n' "$before" "$target" > "$half_pulled"
  sync
fi
in_repository "${move[@]}" "$target" \
  || die "Die neue Fassung ließ sich nicht holen, es bleibt bei der alten. Den Grund nennt git oben.
Ist die Platte voll, zuerst Platz schaffen. Liegen eigene Dateien im Weg, sie woanders hin kopieren und
hier löschen. Danach das Update wiederholen. Sind es keine eigenen, sondern Reste eines Stromausfalls:
$(see "$exactly")"
sync  # Sonst sind nach einem Stromausfall auch die Skripte leer, mit denen der Bildschirm startet.
rm -f "$half_pulled"
if [[ "$goes_over_to_main" == true ]]; then
  # Erst jetzt. Nähme das nächste Update den Wechsel zurück, fände es sonst nicht mehr von dort nach main.
  in_repository branch --quiet --set-upstream-to=origin/main || true
  sync
fi
"$script_directory/build.sh"
"$script_directory/build.sh" --check "$service_user" /var/lib/xoriancnc \
  || die 'Die neue Fassung kann mit diesem Profil nicht starten. Es bleibt bei der alten.'
# SAFETY: Das Bauen dauert Minuten, und so lange lässt sich die Maschine bedienen. Bis hier läuft
# die alte Fassung, mit ihrer eigenen Oberfläche und mit „Stopp" am Bildschirm.
"$script_directory/require-rest.sh" "$health_url" || die 'Update abgebrochen, es bleibt bei der alten Fassung.'
systemctl stop xoriand.service
# Ein Kiosk von vor LP-8 startet den Dienst wieder, sobald er selbst neu startet.
systemctl stop xorian-kiosk.service || true
"$script_directory/build.sh" --commit
"$script_directory/build.sh" --finish
systemctl restart xoriand.service
systemctl restart xorian-kiosk.service || printf 'update.sh: Der Kiosk startet nicht.\n' >&2

ready=true
"$script_directory/wait-for-health.sh" "$health_url" 60 || ready=false
# install.sh merkt sich, aus welchem Stand es Dienste und Regeln eingerichtet hat.
setup_commit="$(cat /etc/xoriancnc/setup-commit 2>/dev/null || true)"
git -C "$repository_root" diff --quiet "$setup_commit" HEAD -- \
  deploy/systemd deploy/journald deploy/logind deploy/chromium 2>/dev/null \
  || printf 'Die Einrichtung des Rechners hat sich geändert: Jetzt noch install.sh ausführen.\n'
[[ "$ready" == true ]] \
  || die 'Die neue Fassung läuft, aber die Steuerung ist nicht bereit. Der Bildschirm nennt die Ursache.'
printf 'Update abgeschlossen.\n'
[[ "$followed" == origin/main ]] \
  || printf 'Diese Installation folgt dem Zweig %s. Dort liegt auch, was noch nicht in main übernommen ist.\n' "$branch"
