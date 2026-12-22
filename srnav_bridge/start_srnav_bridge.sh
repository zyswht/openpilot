#!/bin/sh
# Repo-local idempotent C3 bridge launcher.
BASE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
PY=/usr/local/venv/bin/python
if ! pgrep -f "$PY $BASE/srnav_c3_bridge.py" >/dev/null 2>&1; then
  cd "$BASE" || exit 1
  nohup "$PY" "$BASE/srnav_c3_bridge.py" >>"$BASE/bridge.log" 2>&1 </dev/null &
fi
