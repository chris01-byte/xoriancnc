#!/usr/bin/env bash
# Aktualisiert XorianCNC nur außerhalb eines laufenden oder fortsetzbaren Programmlaufs.
set -euo pipefail

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
service_user="${XORIAN_USER:-xorian}"
health_url="${XORIAN_HEALTH_URL:-http://127.0.0.1:8400/api/v1/health}"
curl_binary="${CURL_BIN:-curl}"
python_binary="${PYTHON_BIN:-python3}"
kiosk_stopped=false
update_complete=false

die() {
  printf 'update.sh: %s\n' "$*" >&2
  exit 1
}

restore_kiosk_on_failure() {
  if [[ "$kiosk_stopped" == true && "$update_complete" == false ]]; then
    printf 'update.sh: Starte Kiosk nach fehlgeschlagenem Update erneut.\n' >&2
    systemctl start xorian-kiosk.service || true
  fi
}

command -v "$curl_binary" >/dev/null 2>&1 || die "Voraussetzung fehlt: $curl_binary"
command -v "$python_binary" >/dev/null 2>&1 || die "Voraussetzung fehlt: $python_binary"

health_document="$("$curl_binary" --fail --silent --show-error --max-time 3 "$health_url")" \
  || die 'Update abgebrochen: Der Machine-Service ist nicht bereit.'
program_state="$("$python_binary" -c 'import json, sys; print(json.loads(sys.argv[1])["program_state"])' "$health_document")" \
  || die 'Update abgebrochen: Health-Antwort enthält keinen gültigen Programmzustand.'

case "$program_state" in
  running|paused|tool_change)
    # SAFETY: Ein Service-Neustart darf weder eine laufende noch eine fortsetzbare Bearbeitung trennen.
    die "Update verweigert: Programmzustand ist $program_state. Programm zuerst sicher stoppen."
    ;;
esac

if [[ $EUID -ne 0 ]]; then
  die 'Bitte als root ausführen (zum Beispiel: sudo deploy/update.sh).'
fi
[[ -x "$repository_root/.venv/bin/python" ]] || die 'Virtuelle Umgebung fehlt; zuerst deploy/install.sh ausführen.'
command -v git >/dev/null 2>&1 || die 'Voraussetzung fehlt: git'
command -v pnpm >/dev/null 2>&1 || die 'Voraussetzung fehlt: pnpm'

trap restore_kiosk_on_failure EXIT
systemctl stop xorian-kiosk.service
kiosk_stopped=true
git -C "$repository_root" pull --ff-only
runuser -u "$service_user" -- "$repository_root/.venv/bin/python" -m pip install --upgrade "$repository_root/service"
runuser -u "$service_user" -- pnpm --dir "$repository_root/ui" install --frozen-lockfile
runuser -u "$service_user" -- pnpm --dir "$repository_root/ui" build
systemctl restart xoriand.service
"$script_directory/wait-for-health.sh" "$health_url" 60
systemctl restart xorian-kiosk.service
update_complete=true
trap - EXIT
printf 'Update abgeschlossen.\n'
