#!/bin/sh
# SRNav C3 bridge autostart (loaded from launch_openpilot.sh).
BASE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
# Start this repo-local watchdog first. A reflash from the srnav-c3 branch
# therefore restores the bridge without any manual /data/srnav_bridge copy.
if ! pgrep -f "[s]rnav_bridge_watchdog.sh" >/dev/null 2>&1; then
  nohup /bin/sh "$BASE/srnav_bridge_watchdog.sh" >>"$BASE/watchdog.log" 2>&1 </dev/null &
fi
# Preserve the device's optional third-party discovery daemon if present.
if [ -x /data/openpilot_toolbox/start_discovery_daemon.sh ]; then
  /data/openpilot_toolbox/start_discovery_daemon.sh >/dev/null 2>&1 || true
fi
