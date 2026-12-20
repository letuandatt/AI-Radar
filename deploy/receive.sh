#!/usr/bin/env bash
# Install as a root-owned forced command with restrict in authorized_keys.
set -euo pipefail
umask 077
state=/var/lib/ai-radar-deploy
exec 8<"$state/receiver.lock"
flock -n 8
request=$(mktemp)
trap 'rm -f "$request"' EXIT
head -c 8193 > "$request"
test "$(wc -c < "$request")" -le 8192
sha=$(jq -er '.sha' "$request")
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
cd "/srv/ai-radar/$sha"
# Trusted operator signs the exact manifest for THIS host using its separate approval key.
cmp -s "$request" .deploy/release.json
gpgv --keyring /etc/ai-radar/approvers.gpg .deploy/release.sig "$request"
case "$(cat /etc/ai-radar/tier)" in
  staging) jq -e '.version == "staging"' "$request" >/dev/null ;;
  production) jq -e '.version != "staging"' "$request" >/dev/null ;;
  *) exit 1 ;;
esac
test -f "$state/isolated"
export RADAR_ISOLATED=yes
exec 9<"$state/isolated"
flock -n 9
deploy/deploy.sh --upgrade
