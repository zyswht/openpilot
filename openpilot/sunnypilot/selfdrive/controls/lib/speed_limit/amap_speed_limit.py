"""Read the fresh high德 speed limit forwarded by SRNav (display/control source).

SRNav -> srnav_c3_bridge writes /data/openpilot/srnav_bridge/amap_nav.json.
This module is pure stdlib and safe to import from the control process. It does
not create messages or change any state itself; SpeedLimitResolver decides how
to use the returned value under its existing SpeedLimitMode/Policy safety gates.
"""
import json
import os
import time

AMAP_STATE_PATH = "/data/openpilot/srnav_bridge/amap_nav.json"
AMAP_LIMIT_TTL_S = 3.5
AMAP_READ_PERIOD_S = 0.2

_cache = {"last_check": -1e9, "signature": None, "data": None}


def _fresh_state():
  now = time.monotonic()
  if now - _cache["last_check"] >= AMAP_READ_PERIOD_S:
    _cache["last_check"] = now
    try:
      stat = os.stat(AMAP_STATE_PATH)
    except OSError:
      _cache["signature"] = None
      _cache["data"] = None
    else:
      signature = (stat.st_mtime_ns, stat.st_size)
      if signature != _cache["signature"]:
        _cache["signature"] = signature
        try:
          with open(AMAP_STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
          _cache["data"] = data if isinstance(data, dict) else None
        except (OSError, ValueError):
          _cache["data"] = None
  data = _cache["data"]
  if not isinstance(data, dict):
    return None
  try:
    age_s = time.time() - float(data.get("received_at_ms", 0)) / 1000.0
  except (TypeError, ValueError, OverflowError):
    return None
  if age_s < -1.0 or age_s > AMAP_LIMIT_TTL_S:
    return None
  return data


def get_amap_speed_limit_kph():
  """Return the fresh high德 LIMIT in km/h, or None if absent/invalid/stale."""
  data = _fresh_state()
  if not isinstance(data, dict):
    return None
  try:
    limit_kph = float(data.get("speed_limit_kph", -1))
  except (TypeError, ValueError, OverflowError):
    return None
  if not (0.0 < limit_kph < 400.0):
    return None
  return limit_kph
