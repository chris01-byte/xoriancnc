#!/bin/bash
# PID des milltask im Netz des Rechners (Instanz "ui"), nicht der parallel laufenden Versuche
for p in $(pgrep -x milltask); do [ "$(readlink /proc/$p/ns/net)" = "$(readlink /proc/self/ns/net)" ] && echo $p && exit; done
