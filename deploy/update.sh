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

if [[ $EUID -ne 0 ]]; then
  die 'Bitte als root ausführen (zum Beispiel: sudo deploy/update.sh).'
fi
[[ -x "$repository_root/.venv/bin/python" ]] || die 'Virtuelle Umgebung fehlt; zuerst deploy/install.sh ausführen.'
command -v git >/dev/null 2>&1 || die 'Voraussetzung fehlt: git'
command -v npm >/dev/null 2>&1 || die 'Voraussetzung fehlt: npm'
service_user="$(systemctl show --property=User --value xoriand.service)"
[[ -n "$service_user" ]] || die 'Der Dienst xoriand ist nicht eingerichtet; zuerst deploy/install.sh ausführen.'

git -C "$repository_root" pull --ff-only
"$script_directory/build.sh"
"$script_directory/build.sh" --check "$service_user" /var/lib/xoriancnc \
  || die 'Die neue Fassung kann mit diesem Profil nicht starten. Die alte läuft weiter.'
# SAFETY: Das Bauen dauert Minuten, und so lange lässt sich die Maschine bedienen. Bis hier läuft
# die alte Fassung, mit ihrer eigenen Oberfläche und mit „Stopp" am Bildschirm.
"$script_directory/require-rest.sh" "$health_url" || die 'Update abgebrochen, die alte Fassung läuft weiter.'
# Was auch immer danach scheitert, der Dienst kommt wieder.
trap 'systemctl start xoriand.service' EXIT
systemctl stop xoriand.service
"$script_directory/build.sh" --swap
trap - EXIT
systemctl start xoriand.service
systemctl restart xorian-kiosk.service || printf 'update.sh: Der Kiosk startet nicht.\n' >&2
"$script_directory/wait-for-health.sh" "$health_url" 60 \
  || die 'Die neue Fassung läuft, aber die Steuerung ist nicht bereit. Der Bildschirm nennt die Ursache.'
printf 'Update abgeschlossen.\n'
# install.sh merkt sich, aus welchem Stand es Dienste und Regeln eingerichtet hat.
setup_commit="$(cat /etc/xoriancnc/setup-commit 2>/dev/null || true)"
git -C "$repository_root" diff --quiet "$setup_commit" HEAD -- \
  deploy/systemd deploy/journald deploy/chromium 2>/dev/null \
  || printf 'Die Einrichtung des Rechners hat sich geändert: Jetzt noch install.sh ausführen.\n'
