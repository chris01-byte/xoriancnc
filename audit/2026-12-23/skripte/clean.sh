#!/bin/bash
# Räumt Reste eines LinuxCNC-Laufs des Benutzers pruefer weg (Konzept Abschnitt 5)
pkill -9 -u pruefer -f "linuxcncsvr|milltask|rtapi_app|halui|bin/linuxcnc|bin/io|xoriand" 2>/dev/null
sleep 0.5; rm -f /tmp/linuxcnc.lock /tmp/linuxcnc.print; halrun -U >/dev/null 2>&1
ipcs -m | awk -v u=pruefer '$3==u{print $2}' | xargs -r -n1 ipcrm -m 2>/dev/null
exit 0
