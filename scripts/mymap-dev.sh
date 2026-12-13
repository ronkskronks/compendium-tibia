#!/usr/bin/env bash
set -euo pipefail

PROJECT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
PORT=8766
BASE="http://localhost:${PORT}"
URL="${BASE}/"
[[ $# -gt 0 ]] && URL="${URL}#$1"
LOG="${XDG_RUNTIME_DIR:-/tmp}/compendium-map-serve-dev.log"

if systemctl --user is-enabled -q compendium-map-dev.service 2>/dev/null; then
  systemctl --user start compendium-map-dev.service
  curl -fs -o /dev/null --retry 25 --retry-delay 1 --retry-connrefused --max-time 10 "${BASE}/compendium/sets" || true
fi

if ! curl -fs -o /dev/null --max-time 1 "${BASE}/compendium/markers.json"; then
  cd "$PROJECT"
  setsid nohup uv run compendium-tibia map-serve --port "$PORT" \
    --dist "$PROJECT/apps/tibia-map-dev/dist" \
    --sets-dir "$PROJECT/data/geospatial/markers-dev" --editable >"$LOG" 2>&1 < /dev/null &
  for _ in $(seq 1 50); do
    curl -fs -o /dev/null --max-time 1 "${BASE}/compendium/markers.json" && break
    sleep 0.2
  done
fi

if command -v firefox >/dev/null; then exec firefox "$URL" >/dev/null 2>&1; else exec xdg-open "$URL" >/dev/null 2>&1; fi
