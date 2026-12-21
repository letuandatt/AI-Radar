#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ ${RADAR_ISOLATED:-} == yes ]] || { echo "Isolate writers before backup" >&2; exit 1; }
cd "$(dirname "$0")/.."
exec python -m scripts.backup --offline
