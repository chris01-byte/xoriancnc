#!/usr/bin/env bash
# Endet nur dann mit 0, wenn die Maschine sicher ruht: Der Service meldet es, oder der Dienst ist
# angehalten. Mit ihm endet auch LinuxCNC.
#
# SAFETY: Ein Neustart des Service darf keine Bewegung und keine Bearbeitung trennen, auch keine
# angehaltene. Erlaubt ist nur, was sicher ruht. Alles Unbekannte gilt als beschäftigt.
set -euo pipefail

health_url="${1:-http://127.0.0.1:8400/api/v1/health}"
curl_binary="${CURL_BIN:-curl}"
python_binary="${PYTHON_BIN:-python3}"
systemctl_binary="${SYSTEMCTL_BIN:-systemctl}"

die() {
  printf 'require-rest.sh: %s\n' "$*" >&2
  exit 1
}

command -v "$curl_binary" >/dev/null 2>&1 || die "Voraussetzung fehlt: $curl_binary"
command -v "$python_binary" >/dev/null 2>&1 || die "Voraussetzung fehlt: $python_binary"

way_out='Steht die Maschine wirklich und auch die Spindel, beide Dienste anhalten (systemctl stop xorian-kiosk.service xoriand.service) und noch einmal beginnen. Danach laufen sie wieder.'

# Auch 503 ist eine Antwort: Sie sagt, dass die Steuerung fehlt. Ein Proxy hat hier nichts zu suchen.
if ! health_document="$("$curl_binary" --noproxy '*' --silent --show-error --max-time 3 "$health_url")"; then
  case "$("$systemctl_binary" show --property=ActiveState --value xoriand.service 2>/dev/null || true)" in
    inactive|failed) exit 0 ;;
  esac
  die "Der Machine-Service antwortet nicht. $way_out"
fi
state="$("$python_binary" -c 'import json, sys
health = json.loads(sys.argv[1])
state = health["activity"] or health["linuxcnc"]
rests = state in ("idle", "off", "estop")
print("spindle" if rests and health["spindle_turns"] else state)' "$health_document" 2>/dev/null)" \
  || die "Der laufende Service sagt nicht, ob die Maschine ruht. $way_out"
case "$state" in
  idle|off|estop) ;;
  spindle) die 'Die Spindel dreht sich. Zuerst ausschalten und warten, bis sie steht.' ;;
  starting) die 'Die Steuerung startet gerade. Bitte gleich noch einmal versuchen.' ;;
  failed) die "Die Steuerung ist ausgefallen. $way_out" ;;
  connected) die 'Was die Maschine tut, ist gerade nicht zu lesen.' ;;
  *) die "Die Maschine ist beschäftigt ($state). Zuerst sicher stoppen." ;;
esac
