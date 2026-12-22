# SRNav C3 bridge (c3 branch)

This branch is based on `dsa302010/openpilot` branch `0814-max`
(commit `d304fdd5c4ca35f6b6af9c5a5de5c5ac912afb62`) with the SRNav C3
read-only bridge and its autostart files committed in this repository.

On boot `launch_openpilot.sh` runs `srnav_bridge/srnav_startup.sh`; that starts
`srnav_bridge/srnav_bridge_watchdog.sh` which restarts the bridge if it exits.
Because all files live inside the OpenPilot checkout, installing this branch
after a reflash restores the bridge without manually copying `/data/srnav_bridge`.
Runtime logs are written next to the scripts (`*.log`, git-ignored).

The C3 discovery daemon is now included under `openpilot_toolbox/` and
started by `srnav_startup.sh` (repo-local). The old `/data/openpilot_toolbox/`
path remains a fallback. WiFi credentials are intentionally not in the repo.


Discovery acceleration: when wlan0 has an IPv4 address, the bridge broadcasts
SRC3_HERE_V1 to the subnet broadcast and 255.255.255.255 on UDP 48614 (0.5 s
bursts then every 2 s) until an SRNav client acknowledges with SRC3_SEEN_V1
on UDP 48610. After the ACK the bridge stops announcing. UDP 48610 probe/reply
remains supported for older clients. The SRNav client listens for 48614 with a
single process-wide receiver shared by all C3BridgeClient instances.

Bridge protocol: UDP 48610 discovery, TCP 48611 modelV2 JSON, TCP 48612 JPEG
video (1280x802 fallback), TCP 48613 hardware HEVC (1928x1208). Read-only; no
vehicle control code.
