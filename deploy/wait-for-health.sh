#!/usr/bin/env bash
# Wartet auf den Machine-Service: `ready` auf eine bereite Steuerung, `reachable` nur auf den Service.
set -euo pipefail

health_url="${1:-http://127.0.0.1:8400/api/v1/health}"
attempts="${2:-60}"
goal="${3:-ready}"

if ! [[ "$attempts" =~ ^[1-9][0-9]*$ ]]; then
  printf 'xorian-wait-for-health: Anzahl der Versuche muss positiv sein.\n' >&2
  exit 2
fi

case "$goal" in
  ready) curl_options=(--noproxy '*' --fail) ;;
  # Auch 503 ist eine Antwort: Die Oberfläche zeigt dann, warum die Steuerung fehlt.
  reachable) curl_options=(--noproxy '*') ;;
  *)
    printf 'xorian-wait-for-health: Ziel muss ready oder reachable sein.\n' >&2
    exit 2
    ;;
esac

for ((attempt = 1; attempt <= attempts; attempt += 1)); do
  if curl "${curl_options[@]}" --silent --max-time 2 "$health_url" >/dev/null; then
    exit 0
  fi
  sleep 1
done

printf 'xorian-wait-for-health: Ziel %s nicht innerhalb von %s Sekunden erreicht.\n' "$goal" "$attempts" >&2
exit 1
