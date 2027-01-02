#!/bin/bash
# lab NAME SKRIPT [ARGS...]: Skript im isolierten Namensraum, Ausgabe nach pruefung/out/NAME.txt
name="$1"; shift
iso "$name" "PYTHONPATH=/home/pruefer/pruefung timeout ${T:-80} .venv/bin/python /home/pruefer/pruefung/$* 2>&1 | grep -vE 'mmap|RuntimeWarning'" > /opt/u2604/home/pruefer/pruefung/out/$name.txt 2>&1
