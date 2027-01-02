#!/bin/sh
# Hängt einen USB-Stick für den Service ein und wieder aus. Aufruf: usb-stick.sh add|remove sda1
#
# SAFETY: Auf einem Stick kann alles liegen. Ausgeführt wird davon nichts, und Rechte aus seinem
# Dateisystem gelten nicht.
set -eu
umask 022

folder="${XORIAN_USB_FOLDER:-/run/xoriancnc-usb}"  # Nur die Tests nehmen einen anderen.
device="/dev/$2"
place="$folder/$2"

case "$1" in
  add)
    mkdir -p "$place"
    label="$(lsblk --noheadings --output LABEL "$device" 2>/dev/null || true)"
    printf '%s\n' "$label" > "$place.label"
    options=nosuid,nodev,noexec,noatime
    # Auf FAT, exFAT und NTFS gibt es keine Besitzer. Dort gehört alles dem Service.
    case "$(lsblk --noheadings --output FSTYPE "$device")" in
      vfat|exfat|ntfs) options="$options,uid=$(id -u xorian),gid=$(id -g xorian),umask=0077" ;;
    esac
    # Ist er schreibgeschützt, geht wenigstens das Lesen.
    mount -o "$options" "$device" "$place" || mount -o "$options,ro" "$device" "$place" || {
      rm -rf "$place.label"
      rmdir "$place"
      exit 1
    }
    ;;
  remove)
    umount --lazy "$place" 2>/dev/null || true
    rm -f "$place.label"
    rmdir "$place" 2>/dev/null || true
    ;;
  *) exit 2 ;;
esac
