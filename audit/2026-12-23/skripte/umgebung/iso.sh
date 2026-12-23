#!/bin/bash
# iso NAME BEFEHL: eigener IPC-, Netz-, PID- und Mount-Namensraum je LinuxCNC-Instanz
export ISO_NAME="$1" ISO_CMD="$2"
exec unshare -i -m -n -p --fork --kill-child bash -c '
mount --make-rprivate /
mount -t proc proc /opt/u2604/proc
mount -t tmpfs -o mode=1777 tmpfs /opt/u2604/tmp
mount -t tmpfs -o mode=1777 tmpfs /opt/u2604/dev/shm
chroot /opt/u2604 ip link set lo up; chroot /opt/u2604 ip addr add 10.9.9.9/32 dev lo
printf "%s\n" "$ISO_CMD" > /opt/u2604/tmp/cmd.sh; chmod 755 /opt/u2604/tmp/cmd.sh
chroot /opt/u2604 su - pruefer -c "mkdir -p /home/pruefer/iso/$ISO_NAME; export HOME=/home/pruefer/iso/$ISO_NAME PYTHONWARNINGS=ignore; cd /home/pruefer/xoriancnc; bash /tmp/cmd.sh"
'
