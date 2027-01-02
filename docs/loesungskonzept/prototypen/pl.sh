#!/bin/bash
# pl NAME SKRIPT [ARGS...]: Prototyp im isolierten Namensraum, Ausgabe nach proto/out/NAME.txt
name="$1"; shift; mkdir -p /opt/u2604/home/pruefer/proto/out
iso "p_${name}_$$" "PYTHONPATH=/home/pruefer/proto:/home/pruefer/pruefung timeout -k 5 ${T:-60} .venv/bin/python /home/pruefer/proto/$* 2>&1 | grep --line-buffered -vE 'mmap|RuntimeWarning'" > /opt/u2604/home/pruefer/proto/out/$name.txt 2>&1
