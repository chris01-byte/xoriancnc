#!/usr/bin/env bash
# Installiert XorianCNC als lokales Kiosk-System auf Ubuntu.
set -euo pipefail
umask 022  # Der Dienst muss lesen können, was hier entsteht.

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
service_user="${XORIAN_USER:-xorian}"
profile_path="${XORIAN_PROFILE:-$repository_root/profiles/sim.toml}"
data_directory=/var/lib/xoriancnc
old_data="/home/$service_user/.xoriancnc"
dry_run=false

usage() {
  printf 'Verwendung: %s [--dry-run]\n' "${0##*/}"
}

die() {
  printf 'install.sh: %s\n' "$*" >&2
  exit 1
}

run() {
  printf '+'
  printf ' %q' "$@"
  printf '\n'
  if [[ "$dry_run" == false ]]; then
    "$@"
  fi
}

require_command() {
  local command_name="$1"
  if command -v "$command_name" >/dev/null 2>&1; then
    printf 'CHECK %s: gefunden\n' "$command_name"
    return
  fi
  if [[ "$dry_run" == true ]]; then
    printf 'CHECK %s: fehlt (am Zielsystem erforderlich)\n' "$command_name"
    return
  fi
  die "Voraussetzung fehlt: $command_name"
}

find_chromium() {
  local candidate
  for candidate in chromium chromium-browser; do
    if command -v "$candidate" >/dev/null 2>&1; then
      command -v "$candidate"
      return
    fi
  done
  return 1
}

require_python_311() {
  local version major minor
  if ! command -v python3 >/dev/null 2>&1; then
    if [[ "$dry_run" == true ]]; then
      printf 'CHECK python3 >= 3.11: fehlt (am Zielsystem erforderlich)\n'
      return
    fi
    die 'Voraussetzung fehlt: python3 >= 3.11'
  fi
  version="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  IFS=. read -r major minor <<<"$version"
  if ((major > 3 || (major == 3 && minor >= 11))); then
    printf 'CHECK python3 >= 3.11: %s\n' "$version"
    return
  fi
  if [[ "$dry_run" == true ]]; then
    printf 'CHECK python3 >= 3.11: %s (am Zielsystem zu aktualisieren)\n' "$version"
    return
  fi
  die "Python 3.11 oder neuer erforderlich, gefunden: $version"
}

install_template() {
  local source="$1"
  local destination="$2"
  local chromium_binary="$3"
  if [[ "$dry_run" == true ]]; then
    printf '+ install template %q -> %q\n' "$source" "$destination"
    return
  fi
  local temporary
  temporary="$(mktemp)"
  sed \
    -e "s|@XORIAN_ROOT@|$repository_root|g" \
    -e "s|@XORIAN_USER@|$service_user|g" \
    -e "s|@XORIAN_PROFILE@|$profile_path|g" \
    -e "s|@CHROMIUM_BINARY@|$chromium_binary|g" \
    -e "s|@SERVICE_GROUPS@|$service_groups|g" \
    "$source" >"$temporary"
  install -m 0644 "$temporary" "$destination"
  rm -f "$temporary"
}

while (($# > 0)); do
  case "$1" in
    --dry-run)
      dry_run=true
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      usage >&2
      die "Unbekannte Option: $1"
      ;;
  esac
  shift
done

if [[ "$dry_run" == false && $EUID -ne 0 ]]; then
  die 'Bitte als root ausführen (zum Beispiel: sudo deploy/install.sh).'
fi

printf 'XorianCNC-Installation aus %s%s\n' "$repository_root" \
  "$([[ "$dry_run" == true ]] && printf ' (Trockenlauf)')"
require_command git
require_command linuxcnc
require_command node
require_command npm
require_command openssl
require_command curl
require_command xset
require_command unclutter
require_command systemctl
require_python_311

chromium_binary="$(find_chromium || true)"
if [[ -z "$chromium_binary" ]]; then
  if [[ "$dry_run" == true ]]; then
    printf 'CHECK Chromium: fehlt (am Zielsystem erforderlich)\n'
    chromium_binary=/usr/bin/chromium
  else
    die 'Voraussetzung fehlt: chromium oder chromium-browser'
  fi
else
  printf 'CHECK Chromium: %s\n' "$chromium_binary"
fi

if [[ "$dry_run" == false ]]; then
  # Git selbst zu fragen scheitert, solange der Ordner noch jemand anderem gehört als root.
  [[ -e "$repository_root/.git" ]] \
    || die 'install.sh muss innerhalb eines Git-Repositorys ausgeführt werden.'
  # Der Dienst sieht die Ordner der Benutzer nicht (ProtectHome).
  for path in "$repository_root" "$(realpath "$profile_path")"; do
    case "$path" in
      /home/*|/root/*|/run/user/*) die "$path liegt im Ordner eines Benutzers. Bitte nach /opt/xoriancnc." ;;
    esac
  done
  python3 -c 'import ensurepip' 2>/dev/null || die 'Voraussetzung fehlt: das Paket python3-venv'
  [[ -f /etc/gdm3/custom.conf ]] || die 'GDM-Konfiguration /etc/gdm3/custom.conf fehlt.'
  # SAFETY: Vielleicht läuft schon eine ältere Installation. Gefragt wird später noch einmal.
  "$script_directory/require-rest.sh" || die 'Abgebrochen, nichts ist geändert.'
fi

# Nicht jedes Paket von LinuxCNC legt die Gruppe realtime an. Die Rechte dafür gibt der Dienst selbst.
service_groups=dialout
if getent group realtime >/dev/null; then
  service_groups='realtime dialout'
fi
if ! id -u "$service_user" >/dev/null 2>&1; then
  run useradd --create-home --shell /bin/bash "$service_user"
fi
run usermod -aG "${service_groups// /,},video,render" "$service_user"
# Nur dieser Ordner gehört dem Dienst. Das Programm und seine Einstellungen gehören root (ADR-0028).
run install -d -m 0700 -o "$service_user" -g "$service_user" "$data_directory"
run install -d -m 0700 -o "$service_user" -g "$service_user" "$data_directory/chromium"
run install -d -m 0750 -o root -g "$service_user" /etc/xoriancnc

run "$script_directory/build.sh"
stored_in="$data_directory"
if [[ -d "$old_data" && ! -e "$data_directory/.xoriancnc" ]]; then
  stored_in="/home/$service_user"
fi
run "$script_directory/build.sh" --check "$service_user" "$stored_in" "$profile_path" \
  || die 'Die neue Fassung kann mit diesem Profil nicht starten. Am Dienst ist nichts geändert.'

# SAFETY: Das Bauen dauert Minuten, und so lange lässt sich eine ältere Installation bedienen, mit
# „Stopp" am Bildschirm. Ab hier steht die Maschine, denn der Dienst schaltet sie beim Beenden aus.
if [[ "$dry_run" == false ]]; then
  "$script_directory/require-rest.sh" || die 'Abgebrochen, die alte Fassung läuft weiter.'
fi
if systemctl cat xoriand.service >/dev/null 2>&1; then
  # Was auch immer danach scheitert, der Dienst kommt wieder.
  [[ "$dry_run" == true ]] || trap 'systemctl start xoriand.service xorian-kiosk.service || true' EXIT
  run systemctl stop xoriand.service
fi
if [[ "$stored_in" != "$data_directory" ]]; then
  # Profile, Nullpunkte, Werkzeuge und Programme, erst jetzt, sonst fehlte die letzte Änderung. Das
  # Original bleibt liegen. Bricht das Kopieren ab, beginnt der nächste Versuch von vorn.
  run rm -rf "$data_directory/.xoriancnc.new"
  run cp -a "$old_data" "$data_directory/.xoriancnc.new"
  run mv "$data_directory/.xoriancnc.new" "$data_directory/.xoriancnc"
fi
run "$script_directory/build.sh" --swap

# Der Kiosk zeigt nur die eigene Oberfläche. Chromium liest den ersten Ordner, als Snap den zweiten.
for directory in /etc/chromium/policies/managed /etc/chromium-browser/policies/managed; do
  run install -D -m 0644 "$script_directory/chromium/xoriancnc.json" "$directory/xoriancnc.json"
done

run install -d /etc/systemd/journald.conf.d
install_template "$script_directory/systemd/xoriand.service" /etc/systemd/system/xoriand.service "$chromium_binary"
install_template "$script_directory/systemd/xorian-kiosk.service" /etc/systemd/system/xorian-kiosk.service "$chromium_binary"
if [[ "$dry_run" == true ]]; then
  printf '+ install template %q -> %q\n' "$script_directory/journald/xoriancnc.conf" \
    /etc/systemd/journald.conf.d/xoriancnc.conf
else
  install -m 0644 "$script_directory/journald/xoriancnc.conf" /etc/systemd/journald.conf.d/xoriancnc.conf
fi

if [[ "$dry_run" == false && ! -e /etc/gdm3/custom.conf.xoriancnc-backup ]]; then
  run cp /etc/gdm3/custom.conf /etc/gdm3/custom.conf.xoriancnc-backup
fi
if [[ "$dry_run" == true ]]; then
  printf '+ backup and configure GDM autologin for %q\n' "$service_user"
else
  run python3 "$script_directory/configure-gdm-autologin.py" /etc/gdm3/custom.conf "$service_user"
fi

if [[ "$dry_run" == true ]]; then
  printf '+ write setup commit -> /etc/xoriancnc/setup-commit\n'
else
  git -C "$repository_root" rev-parse HEAD > /etc/xoriancnc/setup-commit
fi
run systemctl daemon-reload
run systemctl restart systemd-journald.service
run systemctl enable xoriand.service
run systemctl enable xorian-kiosk.service
trap - EXIT
run systemctl restart xoriand.service
run systemctl restart xorian-kiosk.service

printf 'Installation abgeschlossen. Vor dem Produktivbetrieb docs/service/kiosk-betrieb.md lesen.\n'
