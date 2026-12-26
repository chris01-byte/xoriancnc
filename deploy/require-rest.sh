#!/usr/bin/env bash
# Endet nur dann mit 0, wenn der laufende Service meldet, dass die Maschine ruht.
#
# SAFETY: Ein Neustart des Service darf keine Bewegung und keine Bearbeitung trennen, auch keine
# angehaltene. Erlaubt ist nur, was sicher ruht. Alles Unbekannte gilt als beschäftigt.
set -euo pipefail

health_url="${1:-http://127.0.0.1:8400/api/v1/health}"
curl_binary="${CURL_BIN:-curl}"
python_binary="${PYTHON_BIN:-python3}"

die() {
  printf 'require-rest.sh: %s\n' "$*" >&2
  exit 1
}

command -v "$curl_binary" >/dev/null 2>&1 || die "Voraussetzung fehlt: $curl_binary"
command -v "$python_binary" >/dev/null 2>&1 || die "Voraussetzung fehlt: $python_binary"

health_document="$("$curl_binary" --fail --silent --show-error --max-time 3 "$health_url")" \
  || die 'Der Machine-Service ist nicht bereit.'
activity="$("$python_binary" -c 'import json, sys; print(json.loads(sys.argv[1])["activity"])' "$health_document")" \
  || die 'Die Health-Antwort nennt nicht, was die Maschine tut.'
case "$activity" in
  idle|off|estop) ;;
  *) die "Die Maschine ist beschäftigt ($activity). Zuerst sicher stoppen." ;;
esac
