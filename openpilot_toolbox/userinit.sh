#!/system/bin/sh
# Optional legacy C3 /data/local/userinit.sh equivalent.
# The c3 branch already starts everything from launch_openpilot.sh.
if [ -f /data/openpilot/srnav_bridge/srnav_startup.sh ]; then
  /bin/sh /data/openpilot/srnav_bridge/srnav_startup.sh
fi
