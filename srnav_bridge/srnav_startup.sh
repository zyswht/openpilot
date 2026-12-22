#!/bin/sh
# SRNav C3 bridge autostart (loaded from launch_openpilot.sh).
BASE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
# Start this repo-local watchdog first. A reflash from the srnav-c3 branch
# therefore restores the bridge without any manual /data/srnav_bridge copy.
if ! pgrep -f "[s]rnav_bridge_watchdog.sh" >/dev/null 2>&1; then
  nohup /bin/sh "$BASE/srnav_bridge_watchdog.sh" >>"$BASE/watchdog.log" 2>&1 </dev/null &
fi
# Prefer the repo-local toolbox copy (restored with this branch); fall back
# to the legacy device path if it still exists.
REPO_BASE="$(CDPATH= cd -- "$BASE/.." && pwd)"
TOOLBOX_START="$REPO_BASE/openpilot_toolbox/start_discovery_daemon.sh"
if [ -f "$TOOLBOX_START" ]; then
  /bin/sh "$TOOLBOX_START" >/dev/null 2>&1 || true
elif [ -x /data/openpilot_toolbox/start_discovery_daemon.sh ]; then
  /data/openpilot_toolbox/start_discovery_daemon.sh >/dev/null 2>&1 || true
fi
