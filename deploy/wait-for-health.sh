#!/usr/bin/env bash
# Wartet ohne einen zweiten Port auf einen wirklich bereiten Machine-Service.
set -euo pipefail

health_url="${1:-http://127.0.0.1:8400/api/v1/health}"
attempts="${2:-60}"

if ! [[ "$attempts" =~ ^[1-9][0-9]*$ ]]; then
  printf 'xorian-wait-for-health: Anzahl der Versuche muss positiv sein.\n' >&2
  exit 2
fi

for ((attempt = 1; attempt <= attempts; attempt += 1)); do
  if curl --fail --silent --show-error --max-time 2 "$health_url" >/dev/null; then
    exit 0
  fi
  sleep 1
done

printf 'xorian-wait-for-health: Dienst wurde nicht innerhalb von %s Sekunden bereit.\n' "$attempts" >&2
exit 1
