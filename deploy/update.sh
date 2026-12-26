#!/usr/bin/env bash
# Aktualisiert XorianCNC nur, während die Maschine nichts tut.
set -euo pipefail

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
health_url="${XORIAN_HEALTH_URL:-http://127.0.0.1:8400/api/v1/health}"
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

"$script_directory/require-rest.sh" "$health_url" || die 'Update abgebrochen.'

if [[ $EUID -ne 0 ]]; then
  die 'Bitte als root ausführen (zum Beispiel: sudo deploy/update.sh).'
fi
[[ -x "$repository_root/.venv/bin/python" ]] || die 'Virtuelle Umgebung fehlt; zuerst deploy/install.sh ausführen.'
command -v git >/dev/null 2>&1 || die 'Voraussetzung fehlt: git'
command -v npm >/dev/null 2>&1 || die 'Voraussetzung fehlt: npm'

trap restore_kiosk_on_failure EXIT
systemctl stop xorian-kiosk.service
kiosk_stopped=true
git -C "$repository_root" pull --ff-only
"$script_directory/build.sh"
# SAFETY: Das Bauen dauert Minuten, und bedienen lässt sich auch in einem anderen Fenster. Bis hier
# läuft noch die alte Fassung, mit ihrer eigenen Oberfläche.
"$script_directory/require-rest.sh" "$health_url" || die 'Update abgebrochen, die alte Fassung läuft weiter.'
"$script_directory/build.sh" --swap
systemctl restart xoriand.service
"$script_directory/wait-for-health.sh" "$health_url" 60
systemctl restart xorian-kiosk.service
update_complete=true
trap - EXIT
printf 'Update abgeschlossen.\n'
# install.sh merkt sich, aus welchem Stand es Dienste und Regeln eingerichtet hat.
setup_commit="$(cat /etc/xoriancnc/setup-commit 2>/dev/null || true)"
git -C "$repository_root" diff --quiet "$setup_commit" HEAD -- \
  deploy/systemd deploy/journald deploy/chromium 2>/dev/null \
  || printf 'Die Einrichtung des Rechners hat sich geändert: Jetzt noch install.sh ausführen.\n'
