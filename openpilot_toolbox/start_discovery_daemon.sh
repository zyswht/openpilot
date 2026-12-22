#!/bin/sh
# Repo-local discovery daemon launcher (from C3 /data/openpilot_toolbox).
BASE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ -d /data/data/com.termux/files/usr/lib ]; then
    export LD_LIBRARY_PATH=/data/data/com.termux/files/usr/lib:${LD_LIBRARY_PATH}
    export PATH=/data/data/com.termux/files/usr/bin:/system/comma/usr/bin:${PATH}
    export PYTHONHOME=/data/data/com.termux/files/usr
fi
if [ -f /data/openpilot/launch_env.sh ]; then
    . /data/openpilot/launch_env.sh 2>/dev/null || true
fi
if ! pgrep -f "discovery_daemon.py" >/dev/null 2>&1; then
    nohup python3 "$BASE/discovery_daemon.py" </dev/null >"$BASE/discovery.log" 2>&1 &
fi
