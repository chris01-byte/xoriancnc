#!/usr/bin/env bash
# Fragt den Service an einem echten systemd, ob er der eingerichtete Dienst ist.
#
# SAFETY: Davon hängt ab, ob er fragt, welches Profil gilt (B-278). Alle anderen Tests stellen nur
# nach, was systemd ihm zeigt. Das Python aus dem ersten Argument muss den Service schon kennen.
set -euo pipefail

python="${1:-$(command -v python3)}"
question='import sys; from xoriand.app import _is_by_hand; sys.exit(_is_by_hand())'

expect() {  # expect ANTWORT UNIT BEFEHL…
  local wanted="$1" unit="$2" found=0
  shift 2
  sudo systemd-run --quiet --wait --collect --pipe --unit="$unit" \
    --setenv=LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" "$@" || found=$?
  if [[ "$found" != "$wanted" ]]; then
    printf '%s mit %s: erwartet %s, gefunden %s\n' "$unit" "$*" "$wanted" "$found" >&2
    exit 1
  fi
}

expect 0 xoriand.service "$python" -c "$question"
# Auch mit einer Shell davor, wie sie jemand mit „systemctl edit“ einrichtet.
expect 0 xoriand.service /bin/sh -c "'$python' -c '$question'; exit \$?"
expect 1 somebody-elses.service "$python" -c "$question"
if "$python" -c "$question"; then
  printf 'Von Hand gestartet, hält sich der Service für den Dienst.\n' >&2
  exit 1
fi
printf 'Der Service weiß, wann er der eingerichtete Dienst ist: %s\n' "$(systemctl --version | head -n 1)"
