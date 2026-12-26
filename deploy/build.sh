#!/usr/bin/env bash
# Baut Service und Oberfläche und legt beides als root neben die laufende Fassung. Erst
# "build.sh --swap" tauscht sie aus. Wird von install.sh und update.sh aufgerufen.
#
# SAFETY: Whatever comes from other people, packages and their build scripts, runs only as a user
# that owns nothing. The result belongs to root. So neither the service nor one of these packages
# can change what root runs at the next update (B-37).
set -euo pipefail

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
build_user="${XORIAN_BUILD_USER:-xorian-build}"

new_environment="$repository_root/.venv.new"
new_interface="$repository_root/ui/dist.new"

[[ $EUID -eq 0 ]] || { printf 'build.sh: Bitte als root ausführen.\n' >&2; exit 1; }

if [[ "${1:-}" == --swap ]]; then
  [[ -d "$new_environment" && -d "$new_interface" ]] \
    || { printf 'build.sh: Es gibt nichts Neues.\n' >&2; exit 1; }
  rm -rf "$repository_root/.venv" "$repository_root/ui/dist"
  mv "$new_environment" "$repository_root/.venv"
  mv "$new_interface" "$repository_root/ui/dist"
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
  "$work/source/service"
as_builder npm --prefix "$work/source/ui" ci --no-fund
as_builder npm --prefix "$work/source/ui" run build

# Ab hier läuft nichts mehr von dem, was gebaut wurde. Fertige Pakete packt pip nur aus, und zwar
# alle, auch wenn das System ein ähnliches mitbringt.
rm -rf "$new_environment" "$new_interface"
python3 -m venv --system-site-packages "$new_environment"
"$new_environment/bin/python" -m pip install --quiet --no-index --ignore-installed \
  --find-links "$work/wheels" xoriand
cp -r "$work/source/ui/dist" "$new_interface"
chown -R root:root "$new_environment" "$new_interface"
chmod -R go-w "$new_environment" "$new_interface"
