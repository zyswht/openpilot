#!/bin/sh
# Repo-local SRNav C3 bridge watchdog.
BASE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
while true; do
  /bin/sh "$BASE/start_srnav_bridge.sh"
  sleep 2
done
