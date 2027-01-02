#!/usr/bin/env bash
# Richtet XorianCNC auf einem Ubuntu 26.04 ein:
#
#   sudo apt install -y git
#   git clone https://github.com/chris01-byte/xoriancnc.git
#   sudo xoriancnc/deploy/install.sh
#
# Alles Weitere tut das Werkzeug daneben. Es läuft beliebig oft.
set -euo pipefail

folder="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if [[ "$(id -u)" -ne 0 ]]; then
  printf 'Das braucht Rechte am System: sudo %s\n' "$0" >&2
  exit 1
fi
command -v python3 >/dev/null 2>&1 || apt-get install --yes python3
exec python3 "$folder/xoriancnc" install "$@"
