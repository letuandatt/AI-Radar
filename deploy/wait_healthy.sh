#!/usr/bin/env bash
set -euo pipefail
# Pass the same Compose command and project used to start the application.
deadline=$((SECONDS+90))
while (( SECONDS < deadline )); do
  if timeout "$((deadline-SECONDS))" "$@" exec -T app python /opt/radar/probe.py live 2>/dev/null; then
    exit 0
  fi
  (( SECONDS < deadline )) && sleep 1
done
echo "Internal liveness deadline exceeded" >&2
exit 1
