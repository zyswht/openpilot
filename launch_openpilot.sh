#!/usr/bin/env bash
# SRNav C3 bridge autostart (repo-contained; restored by installing this branch)
if [ -f /data/openpilot/srnav_bridge/srnav_startup.sh ]; then
  /bin/sh /data/openpilot/srnav_bridge/srnav_startup.sh
fi

export API_HOST=https://api.konik.ai
export ATHENA_HOST=wss://athena.konik.ai
exec ./launch_chffrplus.sh
