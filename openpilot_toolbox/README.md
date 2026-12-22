# OpenPilot Toolbox discovery daemon (C3 copy, repo-contained)

Copied from C3 `/data/openpilot_toolbox/` (discovery_daemon.py 9466 bytes,
start_discovery_daemon.sh) and made repository-relative so it survives a
reflash from the `c3` branch. `TOOLBOX_DIR` is now the directory containing
`discovery_daemon.py`; device_config.json stays alongside it.
Runtime files (*.log, *.pid, discovery_status.json, __pycache__) are ignored.

`srnav_bridge/srnav_startup.sh` first starts this in-repo toolbox copy, then
the bridge watchdog. If the old device path exists it is still run as a
compatibility fallback when the repo copy is absent.

WiFi settings/passwords are NOT in this repository. C3 stores them in
`/data/etc/netplan/` (delegated to NetworkManager); after a reflash reconnect
to WiFi from the C3 settings UI. NetworkManager is enabled and its saved
connections have autoconnect=yes; discovery_daemon also rebroadcasts the new
IP when the address changes.
