#!/bin/sh
set -eu
umask 077
mode=${1-web}
if [ "$#" -gt 0 ]; then shift; fi
case "$mode" in
  web)
    [ "$#" -eq 0 ] || { echo 'web takes no arguments' >&2; exit 2; }
    python /opt/radar/probe.py storage
    python /opt/radar/probe.py wait
    exec python -m app.main ;;
  update)   exec python -m scripts.update_knowledge "$@" ;;
  digest)   exec python -m scripts.send_digest "$@" ;;
  mcp)      exec python -m scripts.mcp_server "$@" ;;
  accounts) exec python -m scripts.manage_accounts "$@" ;;
  *) echo 'Expected web, update, digest, mcp or accounts' >&2; exit 2 ;;
esac
