#!/usr/bin/env bash
set -euo pipefail

UNITS="$HOME/compendium-tibia/scripts/systemd"

systemctl --user stop compendium-map.service compendium-map-dev.service 2>/dev/null || true
pkill -f 'compendium-tibia map-serve --port 876[56] ' || true
sleep 1

systemctl --user enable "$UNITS/compendium-map.service" "$UNITS/compendium-map-dev.service"
systemctl --user daemon-reload
systemctl --user restart compendium-map.service compendium-map-dev.service

for port in 8765 8766; do
  if curl -fs -o /dev/null --retry 20 --retry-delay 1 --retry-connrefused "http://localhost:${port}/compendium/sets"; then
    echo "ok: http://localhost:${port}/"
  else
    echo "ERRO na porta ${port}. Veja: journalctl --user -u 'compendium-map*' -n 30"
  fi
done
