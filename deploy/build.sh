#!/usr/bin/env bash
# Baut Service und Oberfläche und legt beides als root neben die laufende Fassung.
#
#   build.sh                                  baut
#   build.sh --check BENUTZER ORDNER [PROFIL] fragt die neue Fassung, ob sie mit dem Profil startet,
#                                             das BENUTZER unter ORDNER/.xoriancnc gespeichert hat
#   build.sh --swap                           tauscht die alte Fassung gegen die neue
#
# Wird von install.sh und update.sh aufgerufen.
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

[[ $EUID -eq 0 ]] || { printf 'build.sh: Bitte als root ausführen.\n' >&2; exit 1; }

if [[ "${1:-}" == --check || "${1:-}" == --swap ]]; then
  [[ -d "$new_environment" && -d "$new_interface" ]] \
    || { printf 'build.sh: Es gibt nichts Neues.\n' >&2; exit 1; }
fi

if [[ "${1:-}" == --check ]]; then
  user="$2" home="$3" profile="${4:-}"
  cd "$repository_root"
  exec runuser -u "$user" -- env HOME="$home" \
    "$new_environment/bin/python" -m xoriand --check ${profile:+--profile "$profile"}
fi

if [[ "${1:-}" == --swap ]]; then
  sync  # Fällt gleich danach der Strom aus, soll die neue Fassung ganz auf der Platte stehen.
  for place in .venv ui/dist; do
    rm -rf "$repository_root/$place.old"
    [[ ! -e "$repository_root/$place" ]] || mv "$repository_root/$place" "$repository_root/$place.old"
    mv "$repository_root/$place.new" "$repository_root/$place"
  done
  rm -rf "$repository_root/.venv.old" "$repository_root/ui/dist.old"
  exit 0
fi

id -u "$build_user" >/dev/null 2>&1 \
  || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$build_user"

chown -R root:root "$repository_root"
chmod -R go-w "$repository_root"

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
