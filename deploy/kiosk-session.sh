#!/usr/bin/env bash
# Bereitet eine X11-Kiosksitzung vor und ersetzt sich anschließend durch Chromium.
#
# Chromium öffnet nicht die Oberfläche selbst, sondern die Startseite des Service. Sie bringt den
# Zugangsschlüssel mit (ADR-0028). Auf der Kommandozeile könnte ihn jedes Konto des Rechners lesen.
set -euo pipefail

: "${XORIAN_CHROMIUM:?XORIAN_CHROMIUM muss auf Chromium zeigen}"
: "${XORIAN_START_PAGE:?XORIAN_START_PAGE muss auf die Startseite des Service zeigen}"

for ((attempt = 0; attempt < 100; attempt += 1)); do
  [[ -r "$XORIAN_START_PAGE" ]] && break
  sleep 0.1
done
[[ -r "$XORIAN_START_PAGE" ]] || {
  printf 'kiosk-session.sh: %s fehlt oder ist nicht lesbar.\n' "$XORIAN_START_PAGE" >&2
  exit 1
}

if command -v xset >/dev/null 2>&1; then
  xset s off || true
  xset s noblank || true
  xset -dpms || true
fi

if command -v unclutter >/dev/null 2>&1; then
  unclutter --timeout 0.5 --jitter 5 --ignore-scrolling >/dev/null 2>&1 &
fi

# SAFETY: Without --disable-pinch two fingers can zoom until „Stopp“ is off the screen.
exec "$XORIAN_CHROMIUM" \
  --kiosk \
  --disable-pinch \
  --no-first-run \
  --no-default-browser-check \
  --disable-session-crashed-bubble \
  --disable-infobars \
  --hide-scrollbars \
  --user-data-dir=/var/lib/xoriancnc/chromium \
  --app="file://$XORIAN_START_PAGE"
