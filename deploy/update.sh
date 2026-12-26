#!/usr/bin/env bash
# Aktualisiert XorianCNC nur, während die Maschine nichts tut.
set -euo pipefail
umask 022

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
health_url="${XORIAN_HEALTH_URL:-http://127.0.0.1:8400/api/v1/health}"

die() {
  printf 'update.sh: %s\n' "$*" >&2
  exit 1
}

"$script_directory/require-rest.sh" "$health_url" || die 'Update abgebrochen.'

if [[ "$(id -u)" -ne 0 ]]; then
  die 'Bitte als root ausführen (zum Beispiel: sudo deploy/update.sh).'
fi
[[ -x "$repository_root/.venv/bin/python" ]] || die 'Virtuelle Umgebung fehlt; zuerst deploy/install.sh ausführen.'
command -v git >/dev/null 2>&1 || die 'Voraussetzung fehlt: git'
command -v npm >/dev/null 2>&1 || die 'Voraussetzung fehlt: npm'
service_user="$(systemctl show --property=User --value xoriand.service)"
[[ -n "$service_user" ]] || die 'Der Dienst xoriand ist nicht eingerichtet; zuerst deploy/install.sh ausführen.'
exec 9<"$repository_root"
flock --nonblock 9 || die 'Es läuft schon ein Update oder eine Installation.'

# Wie auch immer das hier endet, danach laufen beide Dienste, auch wenn sie jemand für das Update
# angehalten hat. Was vom Tausch noch fehlt, holt xoriand.service beim Start nach.
trap 'systemctl --no-block start xoriand.service xorian-kiosk.service || true' EXIT

git -C "$repository_root" pull --ff-only
"$script_directory/build.sh"
"$script_directory/build.sh" --check "$service_user" /var/lib/xoriancnc \
  || die 'Die neue Fassung kann mit diesem Profil nicht starten. Es bleibt bei der alten.'
# SAFETY: Das Bauen dauert Minuten, und so lange lässt sich die Maschine bedienen. Bis hier läuft
# die alte Fassung, mit ihrer eigenen Oberfläche und mit „Stopp" am Bildschirm.
"$script_directory/require-rest.sh" "$health_url" || die 'Update abgebrochen, es bleibt bei der alten Fassung.'
systemctl stop xoriand.service
# Ein Kiosk von vor LP-8 startet den Dienst wieder, sobald er selbst neu startet.
systemctl stop xorian-kiosk.service || true
"$script_directory/build.sh" --commit
"$script_directory/build.sh" --finish
systemctl restart xoriand.service
systemctl restart xorian-kiosk.service || printf 'update.sh: Der Kiosk startet nicht.\n' >&2

ready=true
"$script_directory/wait-for-health.sh" "$health_url" 60 || ready=false
# install.sh merkt sich, aus welchem Stand es Dienste und Regeln eingerichtet hat.
setup_commit="$(cat /etc/xoriancnc/setup-commit 2>/dev/null || true)"
git -C "$repository_root" diff --quiet "$setup_commit" HEAD -- \
  deploy/systemd deploy/journald deploy/chromium 2>/dev/null \
  || printf 'Die Einrichtung des Rechners hat sich geändert: Jetzt noch install.sh ausführen.\n'
[[ "$ready" == true ]] \
  || die 'Die neue Fassung läuft, aber die Steuerung ist nicht bereit. Der Bildschirm nennt die Ursache.'
printf 'Update abgeschlossen.\n'
