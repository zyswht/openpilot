# SRNav C3 bridge (srnav-c3 branch)

This branch is based on `dsa302010/openpilot` branch `0814-max`
(commit `d304fdd5c4ca35f6b6af9c5a5de5c5ac912afb62`) with the SRNav C3
read-only bridge and its autostart files committed in this repository.

On boot `launch_openpilot.sh` runs `srnav_bridge/srnav_startup.sh`; that starts
`srnav_bridge/srnav_bridge_watchdog.sh` which restarts the bridge if it exits.
Because all files live inside the OpenPilot checkout, installing this branch
after a reflash restores the bridge without manually copying `/data/srnav_bridge`.
Runtime logs are written next to the scripts (`*.log`, git-ignored).

The optional third-party `/data/openpilot_toolbox/start_discovery_daemon.sh`
is still invoked when present; it is not required for the bridge.

Bridge protocol: UDP 48610 discovery, TCP 48611 modelV2 JSON, TCP 48612 JPEG
video (1280x802 fallback), TCP 48613 hardware HEVC (1928x1208). Read-only; no
vehicle control code.
