#!/bin/bash
# startet den Prüfserver (eigene Instanz) neu
pkill -TERM -f "from xoriand.app import main" 2>/dev/null; for i in $(seq 1 40); do curl -s -m1 http://127.0.0.1:8400/api/v1/health >/dev/null || break; sleep 0.25; done
[ "$1" = stop ] && exit 0
[ "$1" = frisch ] && rm -rf /opt/u2604/home/pruefer/iso/ui
nohup isoh ui "PYTHONPATH=/home/pruefer/pruefung exec .venv/bin/python -c \"import testkorrektur; from xoriand.app import main; raise SystemExit(main(['--profile','profiles/sim.toml']))\"" > /opt/u2604/home/pruefer/pruefung/out/ui-server.txt 2>&1 &
for i in $(seq 1 60); do curl -s -m1 http://127.0.0.1:8400/api/v1/health | grep -q ready && break; sleep 0.25; done; echo "Server bereit"
