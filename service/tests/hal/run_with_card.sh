#!/bin/sh
# run_with_card.sh BEFEHL...: startet einen Befehl neben einer nachgebildeten Mesa-Ethernetkarte.
#
# Die Karte (card_server.c) hat ein eigenes Netz und hängt an einem virtuellen Kabel. So findet der echte Treiber
# hm2_eth sie unter 10.9.9.9 wie eine wirkliche. Das Kabel anlegen darf nur root. Der Befehl selbst läuft besser als
# gewöhnlicher Benutzer:
#
#   sudo service/tests/hal/run_with_card.sh su tester -c \
#     'cd service && ../.venv/bin/python -m pytest -m linuxcnc tests/test_mesa_driver.py'
set -eu

here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
card=
tidy_up() {
    if [ -n "$card" ]; then kill "$card" 2>/dev/null || true; fi
    ip link delete xorian-pc 2>/dev/null || true
    rm -rf "$work"
}
trap tidy_up EXIT
trap 'exit 130' INT TERM

cc -std=gnu11 -O2 -Wall -Wextra -Werror -o "$work/card_server" "$here/card_server.c" -lm
: > "$work/world"
chmod 755 "$work"
chmod 666 "$work/world"

ip link set lo up
ip link add xorian-pc type veth peer name xorian-card
unshare --net "$work/card_server" "$work/world" &
card=$!
own_network=$(readlink /proc/self/ns/net)
while [ "$(readlink "/proc/$card/ns/net")" = "$own_network" ]; do sleep 0.05; done
in_the_card() { nsenter --target "$card" --net "$@"; }
ip link set xorian-card netns "$card"
in_the_card ip link set xorian-card address 02:09:09:09:09:09
in_the_card ip address add 10.9.9.9/24 dev xorian-card
in_the_card ip link set xorian-card up
ip address add 10.9.9.1/24 dev xorian-pc
ip link set xorian-pc up

export XORIAN_CARD_WORLD="$work/world"
"$@"
