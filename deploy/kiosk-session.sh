#!/usr/bin/env bash
# Bereitet eine X11-Kiosksitzung vor und ersetzt sich anschließend durch Chromium.
set -euo pipefail

: "${XORIAN_CHROMIUM:?XORIAN_CHROMIUM muss auf Chromium zeigen}"
: "${XORIAN_URL:=http://127.0.0.1:8400/}"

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
  --app="$XORIAN_URL"
