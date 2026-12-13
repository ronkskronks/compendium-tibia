#!/usr/bin/env bash
set -euo pipefail

PROJECT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
PORT=8765
BASE="http://localhost:${PORT}"
URL="${BASE}/"
[[ $# -gt 0 ]] && URL="${URL}#$1"
LOG="${XDG_RUNTIME_DIR:-/tmp}/compendium-map-serve.log"

if systemctl --user is-enabled -q compendium-map.service 2>/dev/null; then
  systemctl --user start compendium-map.service
  curl -fs -o /dev/null --retry 25 --retry-delay 1 --retry-connrefused --max-time 10 "${BASE}/compendium/sets" || true
fi

if ! curl -fs -o /dev/null --max-time 1 "${BASE}/compendium/sets"; then
  cd "$PROJECT"
  setsid nohup uv run compendium-tibia map-serve --port "$PORT" \
    --dist "$PROJECT/apps/tibia-map/dist" \
    --sets-dir "$PROJECT/data/geospatial/maps" --editable >"$LOG" 2>&1 < /dev/null &
  for _ in $(seq 1 50); do
    curl -fs -o /dev/null --max-time 1 "${BASE}/compendium/sets" && break
    sleep 0.2
  done
fi

if command -v firefox >/dev/null; then exec firefox "$URL" >/dev/null 2>&1; else exec xdg-open "$URL" >/dev/null 2>&1; fi
