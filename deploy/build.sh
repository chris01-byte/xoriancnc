#!/usr/bin/env bash
# Baut Service und Oberfläche und tauscht sie gegen die laufende Fassung.
#
#   build.sh                                  legt die neue Fassung als root neben die laufende
#   build.sh --check BENUTZER ORDNER [PROFIL] fragt die neue Fassung, ob sie mit dem Profil startet,
#                                             das BENUTZER unter ORDNER/.xoriancnc gespeichert hat
#   build.sh --commit                         legt fest, dass ab jetzt die neue Fassung gilt
#   build.sh --finish                         tauscht, was festgelegt ist, sonst nichts
#
# Aufgerufen wird das von install.sh und update.sh, --finish auch bei jedem Start des Dienstes. Hat
# update.sh etwas Neues geholt, ruft noch das alte update.sh diese Datei auf. Deshalb behält jeder
# dieser Aufrufe seinen Namen und seine Bedeutung.
#
# SAFETY: Whatever comes from other people, packages and their build scripts, runs only as a user
# that owns nothing. The result belongs to root. So neither the service nor one of these packages
# can change what root runs at the next update (B-37).
set -euo pipefail
umask 022  # Der Dienst muss lesen können, was hier entsteht.

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
build_user="${XORIAN_BUILD_USER:-xorian-build}"

new_environment="$repository_root/.venv.new"
new_interface="$repository_root/ui/dist.new"
# Gibt es diese Datei, ist die neue Fassung vollständig und geprüft und gilt, sobald sie getauscht ist.
committed="$repository_root/.committed"
needed_mb=500  # Gemessen waren es beim Bauen 360.

die() {
  printf 'build.sh: %s\n' "$*" >&2
  exit 1
}

# SAFETY: Fällt mitten im Tausch der Strom aus, fehlt vielleicht die alte Fassung, und die neue liegt
# noch daneben. Ohne das hier bliebe der Bildschirm der Maschine nach dem Einschalten schwarz.
finish() {
  [[ -e "$committed" ]] || return 0
  local place
  for place in "$repository_root/.venv" "$repository_root/ui/dist"; do
    [[ -e "$place.new" ]] || continue  # Dann ist sie schon an ihrem Platz.
    rm -rf "$place.old"
    [[ ! -e "$place" ]] || mv "$place" "$place.old"
    mv "$place.new" "$place"
  done
  sync
  rm -f "$committed"
  rm -rf "$repository_root/.venv.old" "$repository_root/ui/dist.old"
}

[[ "$(id -u)" -eq 0 ]] || die 'Bitte als root ausführen.'

case "${1:-}" in
  --check|--commit)
    [[ -d "$new_environment" && -d "$new_interface" ]] || die 'Es gibt nichts Neues.'
    ;;
esac
case "${1:-}" in
  --check)
    user="$2" home="$3" profile="${4:-}"
    cd "$repository_root"
    exec runuser -u "$user" -- env HOME="$home" \
      "$new_environment/bin/python" -m xoriand --check ${profile:+--profile "$profile"}
    ;;
  --commit)
    sync  # Erst muss alles Neue auf der Platte stehen, dann der Vermerk.
    touch "$committed"
    sync
    exit 0
    ;;
  --finish)
    finish
    exit 0
    ;;
  '')
    # SAFETY: Hier läuft vielleicht noch der alte Dienst. Ist von einem früheren Versuch noch gar nichts
    # getauscht, bleibt es dabei, sonst fände er nach dem nächsten Start das neue Programm vor. Fehlt das
    # alte schon, hat der Tausch begonnen, und ohne das neue gäbe es gar keines mehr.
    if [[ -d "$new_environment" && -d "$new_interface" ]] \
      && [[ -e "$repository_root/.venv" && -e "$repository_root/ui/dist" ]]; then
      rm -f "$committed"
    else
      finish
    fi
    ;;
  *) die "Unbekannte Option: $1" ;;
esac

# Auf voller Platte sichert auch der laufende Dienst nichts mehr.
free="$(($(df -m --output=avail "$repository_root" | tail -n 1)))"
((free >= needed_mb)) \
  || die "Zum Bauen fehlt Platz auf der Platte: Nötig sind $needed_mb MB, frei sind $free MB."

id -u "$build_user" >/dev/null 2>&1 \
  || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$build_user"

chown -R root:root "$repository_root"
chmod -R go-w "$repository_root"
# Mit strenger umask geklont, könnte der Dienst nichts davon lesen. In .git kann ein Zugangswort stehen.
find "$repository_root" -path "$repository_root/.git" -prune -o ! -type l -exec chmod go+rX {} +

work="$(mktemp -d /var/tmp/xorian-build.XXXXXX)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/source" "$work/home" "$work/wheels"
# Nur, was im Repository steht, nicht, was sonst noch herumliegt.
git -C "$repository_root" archive HEAD | tar -x -C "$work/source"
chown -R "$build_user:" "$work"

as_builder() {
  (cd "$work" && runuser -u "$build_user" -- env HOME="$work/home" "$@")
}

as_builder python3 -m venv "$work/builder"
as_builder "$work/builder/bin/python" -m pip wheel --quiet --wheel-dir "$work/wheels" \
  --constraint "$work/source/service/constraints.txt" "$work/source/service"
as_builder npm --prefix "$work/source/ui" ci --no-fund
as_builder npm --prefix "$work/source/ui" run build

# Ab hier läuft nichts mehr von dem, was gebaut wurde. Fertige Pakete packt pip nur aus, und zwar
# alle, auch wenn das System ein ähnliches mitbringt.
rm -rf "$new_environment" "$new_interface"
python3 -m venv --system-site-packages "$new_environment"
"$new_environment/bin/python" -m pip install --quiet --no-index --ignore-installed \
  --find-links "$work/wheels" xoriand
# In den Startzeilen steht noch der Ordner von eben. Nach dem Tausch gibt es ihn nicht mehr.
grep -rlIF "$new_environment" "$new_environment/bin" "$new_environment/pyvenv.cfg" \
  | xargs -r sed -i "s|$new_environment|$repository_root/.venv|g"
cp -r "$work/source/ui/dist" "$new_interface"
chown -R root:root "$new_environment" "$new_interface"
chmod -R go-w "$new_environment" "$new_interface"
