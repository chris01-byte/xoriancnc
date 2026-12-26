#!/usr/bin/env bash
# Zeigt die Oberfläche in einer X11-Kiosksitzung und achtet darauf, dass das Fenster verbunden bleibt.
#
# Chromium öffnet nicht die Oberfläche selbst, sondern die Startseite des Service. Sie bringt den
# Zugangsschlüssel mit (ADR-0028). Auf der Kommandozeile könnte ihn jedes Konto des Rechners lesen.
set -euo pipefail

: "${XORIAN_CHROMIUM:?XORIAN_CHROMIUM muss auf Chromium zeigen}"
# Einrichtungen von vor LP-8 nennen keine Startseite.
start_page="${XORIAN_START_PAGE:-$HOME/.xoriancnc/access/start.html}"
service=http://127.0.0.1:8400
profile=/var/lib/xoriancnc/chromium

for ((attempt = 0; attempt < 100; attempt += 1)); do
  [[ -r "$start_page" ]] && break
  sleep 0.1
done
address="file://$start_page"
# Eine Fassung von vor LP-8 hat keine und braucht auch keinen Schlüssel. Jede andere sagt, was fehlt.
[[ -r "$start_page" ]] || address="$service/"

if command -v xset >/dev/null 2>&1; then
  xset s off || true
  xset s noblank || true
  xset -dpms || true
fi

trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
trap 'exit 1' HUP INT TERM

if command -v unclutter >/dev/null 2>&1; then
  unclutter --timeout 0.5 --jitter 5 --ignore-scrolling >/dev/null 2>&1 &
fi

# Chromium schreibt den Namen des Rechners an sein Profil. Heißt der inzwischen anders, hält es ihn für
# einen fremden Rechner und zeigt nur noch einen Hinweis. Hier gibt es aber immer nur dieses Fenster.
rm -f "$profile"/Singleton*

# SAFETY: Without --disable-pinch two fingers can zoom until „Stopp“ is off the screen.
"$XORIAN_CHROMIUM" \
  --kiosk \
  --disable-pinch \
  --no-first-run \
  --no-default-browser-check \
  --disable-session-crashed-bubble \
  --disable-infobars \
  --hide-scrollbars \
  --user-data-dir="$profile" \
  --app="$address" &
browser=$!

# SAFETY: A page that has crashed, or got stuck on an error page of the browser, has no „Stopp“. The
# service says how many windows could stop the machine. If there is none for 15 s this ends, and systemd
# opens a new one. Right after the start of the computer Chromium may need up to a minute.
watch_window() {
  local health missing=0 patience=12
  while sleep 5; do
    health="$(curl --noproxy '*' --silent --max-time 2 "$service/api/v1/health")" || health=''
    if [[ "$health" =~ \"operators\":\ *([0-9]+) ]]; then
      if ((BASH_REMATCH[1] > 0)); then
        missing=0 patience=3
      else
        missing=$((missing + 1))
      fi
    else
      missing=0  # Ohne Service versucht es die Seite selbst, bis er wieder da ist.
    fi
    if ((missing >= patience)); then
      printf 'kiosk-session.sh: Das Fenster ist nicht mehr verbunden und wird neu geöffnet.\n' >&2
      return
    fi
  done
}
watch_window &
wait -n "$browser" $! || true
exit 1
