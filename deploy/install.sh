#!/usr/bin/env bash
# Installiert XorianCNC als lokales Kiosk-System auf Ubuntu.
set -euo pipefail
umask 022  # Der Dienst muss lesen können, was hier entsteht.

script_directory="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(CDPATH='' cd -- "$script_directory/.." && pwd)"
data_directory=/var/lib/xoriancnc
units=/etc/systemd/system
dry_run=false

# Nennt eine Angabe aus dem Dienst, der schon eingerichtet ist.
named_by_the_service() {
  sed -n "s|^$1\([^ ]*\).*|\1|p" "$units/xoriand.service" 2>/dev/null || true
}

service_user="${XORIAN_USER:-$(named_by_the_service User=)}"
service_user="${service_user:-xorian}"
# SAFETY: Wer nach einem Update noch einmal installiert, nennt sein Profil nicht mehr. Stünde danach
# der Simulator im Dienst, bliebe es still beim alten Profil, wenn jemand später seine Datei
# berichtigt (B-279).
profile_path="${XORIAN_PROFILE:-}"
if [[ -z "$profile_path" ]]; then
  profile_path="$(named_by_the_service 'ExecStart=.* --profile ')"
  profile_path="${profile_path:-$repository_root/profiles/sim.toml}"
  # Lag das Programm damals in einem anderen Ordner, zählt dieselbe Datei im neuen.
  moved_to="$repository_root${profile_path#"$(named_by_the_service WorkingDirectory=)"}"
  [[ ! -f "$moved_to" ]] || profile_path="$moved_to"
fi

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

# Wie auch immer das hier endet, danach laufen beide Dienste, auch die einer älteren Installation und
# auch wenn sie jemand dafür angehalten hat.
bring_back() {
  trap '' HUP INT TERM  # Sonst bricht ein zweites Strg+C auch das hier ab.
  rm -rf "$data_directory/.xoriancnc.new" || true
  systemctl daemon-reload || true
  if [[ -e "$units/xoriand.service" ]]; then
    systemctl --no-block start xoriand.service xorian-kiosk.service || true
  fi
}

if [[ "$dry_run" == false ]]; then
  [[ "$(id -u)" -eq 0 ]] || die 'Bitte als root ausführen (zum Beispiel: sudo deploy/install.sh).'
  command -v flock >/dev/null 2>&1 || die 'Voraussetzung fehlt: flock'
  exec 9<"$repository_root"
  flock --nonblock 9 || die 'Es läuft schon ein Update oder eine Installation.'
  # Vor jeder weiteren Prüfung: Vielleicht hat jemand beide Dienste dafür angehalten.
  trap bring_back EXIT
  trap 'bring_back; exit 130' HUP INT TERM
fi

printf 'XorianCNC-Installation aus %s%s\n' "$repository_root" \
  "$([[ "$dry_run" == true ]] && printf ' (Trockenlauf)')"
printf 'Profildatei: %s\n' "$profile_path"
require_command git
require_command linuxcnc
require_command node
require_command npm
require_command openssl
require_command curl
require_command xset
require_command unclutter
require_command systemctl
require_command flock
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
  unreadable="Den Ordner nicht umbenennen und nicht löschen, darin liegt das Programm, mit dem die
Maschine läuft. Was hilft, steht in docs/service/kiosk-betrieb.md unter:
Git kann den Ordner nicht lesen. Dieselbe Seite im Netz:
https://github.com/chris01-byte/xoriancnc/blob/claude/hopeful-maxwell-tedi6s/docs/service/kiosk-betrieb.md
Gibt es sie dort nicht mehr, main statt claude/hopeful-maxwell-tedi6s einsetzen."
  # Git selbst zu fragen scheitert, solange der Ordner noch jemand anderem gehört als root.
  [[ -e "$repository_root/.git" ]] || die "In $repository_root fehlt .git. $unreadable"
  # Der Dienst sieht die Ordner der Benutzer nicht (ProtectHome).
  belongs_to_somebody() {
    case "$1" in
      /home/*|/root/*|/run/user/*) return 0 ;;
    esac
    return 1
  }
  ! belongs_to_somebody "$repository_root" \
    || die "$repository_root liegt im Ordner eines Benutzers. Bitte nach /opt/xoriancnc."
  # Im Ordner profiles liegt vielleicht nur ein Verweis darauf.
  profile_file="$(realpath -m "$profile_path")"
  ! belongs_to_somebody "$profile_file" \
    || die "$profile_file liegt im Ordner eines Benutzers, und den sieht der Dienst nicht. Die Datei nach
$repository_root/profiles verschieben und sie dann einmal nennen:
sudo env XORIAN_PROFILE=$repository_root/profiles/${profile_file##*/} $script_directory/install.sh"
  python3 -c 'import ensurepip' 2>/dev/null || die 'Voraussetzung fehlt: das Paket python3-venv'
  [[ -f /etc/gdm3/custom.conf ]] || die 'GDM-Konfiguration /etc/gdm3/custom.conf fehlt.'
  # Von einem Stick kopiert, fehlt den Skripten vielleicht das Recht dazu. Der Kiosk startete dann nie.
  chmod a+x "$script_directory"/*.sh
  # SAFETY: Fiel beim Holen der Strom aus, sind Dateien leer. Aus einer leeren Vorlage würde eine Unit,
  # die systemd für gesperrt hält, und ohne die nächste Frage gälte jede Maschine als ruhend.
  # Wem der Ordner gehört, ordnet erst build.sh.
  incomplete="$(git -c safe.directory='*' -c core.fileMode=false -C "$repository_root" \
    diff --name-only HEAD -- deploy)" \
    || die "Git kann $repository_root nicht lesen. $unreadable"
  # „git restore“ scheitert, solange nach einem Stromausfall noch die Sperre von git daliegt.
  [[ -z "$incomplete" ]] \
    || die "Diese Dateien sind geändert oder nach einem Stromausfall unvollständig:
$incomplete
Nach einem Stromausfall holt sie dieser Befehl zurück:
sudo git -c safe.directory='*' -C '$repository_root' archive HEAD deploy | sudo tar -x -C '$repository_root' && sync
Eigene Änderungen an den Units gehören in systemctl edit."
  [[ ! -s "$repository_root/.half-pulled" ]] \
    || die 'Das letzte Update kam nur halb an. Zuerst update.sh ausführen.'
  # SAFETY: Vielleicht läuft schon eine ältere Installation. Gefragt wird später noch einmal.
  "$script_directory/require-rest.sh" || die 'Abgebrochen, nichts ist geändert.'
  sync  # Was gerade erst geholt wurde, wäre nach einem Stromausfall sonst leer.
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

# SAFETY: Welche Nullpunkte und Werkzeuge gelten, sagt allein der eingerichtete Dienst. Arbeitet er
# noch im alten Ordner, ist eine Kopie von einem früheren Versuch veraltet, so neu sie auch aussieht.
stored_in="$data_directory"
if [[ -e "$units/xoriand.service" ]]; then
  stored_in="$(named_by_the_service Environment=HOME=)"
elif [[ ! -e "$data_directory/.xoriancnc" ]]; then
  stored_in="/home/$service_user"
fi
[[ -d "$stored_in/.xoriancnc" ]] || stored_in="$data_directory"
run "$script_directory/build.sh" --check "$service_user" "$stored_in" "$profile_path" \
  || die 'Die neue Fassung kann mit diesem Profil nicht starten. Am Dienst ist nichts geändert.'

# Was scheitern kann, kommt zuerst. Bis hierher merkt eine laufende Fassung nichts davon.
if [[ "$dry_run" == true ]]; then
  printf '+ backup and configure GDM autologin for %q\n' "$service_user"
else
  if [[ ! -e /etc/gdm3/custom.conf.xoriancnc-backup ]]; then
    run cp /etc/gdm3/custom.conf /etc/gdm3/custom.conf.xoriancnc-backup
  fi
  run python3 "$script_directory/configure-gdm-autologin.py" /etc/gdm3/custom.conf "$service_user"
fi
# Der Kiosk zeigt nur die eigene Oberfläche. Chromium liest den ersten Ordner, als Snap den zweiten.
for directory in /etc/chromium/policies/managed /etc/chromium-browser/policies/managed; do
  run install -D -m 0644 "$script_directory/chromium/xoriancnc.json" "$directory/xoriancnc.json"
done
run install -D -m 0644 "$script_directory/journald/xoriancnc.conf" \
  /etc/systemd/journald.conf.d/xoriancnc.conf
run systemctl restart systemd-journald.service
# SAFETY: Meldet sich das Konto des Kiosks ab, räumt logind sonst den Speicher von LinuxCNC mit weg.
run install -D -m 0644 "$script_directory/logind/xoriancnc.conf" \
  /etc/systemd/logind.conf.d/xoriancnc.conf
run systemctl reload systemd-logind.service \
  || printf 'install.sh: Bitte den Rechner danach einmal neu starten.\n' >&2
for unit in xorian-kiosk.service xoriand.service; do
  install_template "$script_directory/systemd/$unit" "$units/$unit.new"
done

if [[ "$dry_run" == false && "$stored_in" != "$data_directory" ]]; then
  needed="$(($(du -sm "$stored_in/.xoriancnc" | cut -f 1) + 100))"
  free="$(($(df -m --output=avail "$data_directory" | tail -n 1)))"
  ((free >= needed)) \
    || die "Für die Übernahme der Daten fehlt Platz: Nötig sind $needed MB, frei sind $free MB."
fi

# SAFETY: Das Bauen dauert Minuten, und so lange lässt sich eine ältere Installation bedienen, mit
# „Stopp" am Bildschirm. Ab hier steht die Maschine, denn der Dienst schaltet sie beim Beenden aus.
if [[ "$dry_run" == false ]]; then
  "$script_directory/require-rest.sh" || die 'Abgebrochen, es bleibt bei der alten Fassung.'
fi
if [[ -e "$units/xoriand.service" ]]; then
  run systemctl stop xoriand.service
  # Ein Kiosk von vor LP-8 startet den Dienst wieder, sobald er selbst neu startet.
  run systemctl stop xorian-kiosk.service || true
fi
if [[ "$stored_in" != "$data_directory" ]]; then
  # Profile, Nullpunkte, Werkzeuge und Programme, erst jetzt, sonst fehlte die letzte Änderung. Das
  # Original bleibt liegen, und auch eine Kopie von einem früheren Versuch.
  run rm -rf "$data_directory/.xoriancnc.new"
  run cp -a "$stored_in/.xoriancnc" "$data_directory/.xoriancnc.new"
  run mv -T --backup=numbered "$data_directory/.xoriancnc.new" "$data_directory/.xoriancnc"
fi
# Ab hier gilt die neue Fassung, auch nach einem Stromausfall. Der Dienst kommt nach dem Kiosk, denn er
# sagt, welche Daten gelten. Was dann noch fehlt, holt er beim Start nach (build.sh --finish).
run "$script_directory/build.sh" --commit
run mv "$units/xorian-kiosk.service.new" "$units/xorian-kiosk.service"
run mv "$units/xoriand.service.new" "$units/xoriand.service"
run "$script_directory/build.sh" --finish
run systemctl daemon-reload
run systemctl enable xoriand.service xorian-kiosk.service
if [[ "$dry_run" == true ]]; then
  printf '+ write setup commit -> /etc/xoriancnc/setup-commit\n'
else
  git -C "$repository_root" rev-parse HEAD > /etc/xoriancnc/setup-commit
fi
run systemctl restart xoriand.service
run systemctl restart xorian-kiosk.service

printf 'Installation abgeschlossen. Vor dem Produktivbetrieb docs/service/kiosk-betrieb.md lesen.\n'
