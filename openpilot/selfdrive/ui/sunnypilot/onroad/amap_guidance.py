"""Read-only Amap guidance card fed directly by SRNav over the C3 bridge.

SRNav receives the stock Amap Auto broadcast on the Android head unit and
sends a small JSON snapshot to srnav_c3_bridge (UDP 48615). The bridge stores
that snapshot in amap_nav.json. This widget only reads the file and draws a
freshness-limited card; it does not publish cereal messages or touch control.
"""
import json
import os
import time

import pyray as rl

from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

AMAP_STATE_PATH = "/data/openpilot/srnav_bridge/amap_nav.json"
AMAP_STATE_TTL_S = 3.5


def _text(value, fallback=""):
  return value.strip() if isinstance(value, str) and value.strip() else fallback


def _distance_text(metres):
  try:
    value = int(metres)
  except (TypeError, ValueError):
    return ""
  if value < 0:
    return ""
  if value >= 1000:
    return f"{value / 1000:.1f}km"
  return f"{value}m"


class AmapGuidanceRenderer(Widget):
  """Compact top-centre card showing live Amap guidance sent by SRNav."""

  def __init__(self):
    super().__init__()
    self._font = gui_app.font(FontWeight.SEMI_BOLD)
    self._data = None
    self._last_check = 0.0
    self._last_stat = None

  def update(self):
    now = time.monotonic()
    if now - self._last_check < 0.2:
      return
    self._last_check = now
    try:
      st = os.stat(AMAP_STATE_PATH)
    except OSError:
      self._data = None
      self._last_stat = None
      return
    signature = (st.st_mtime_ns, st.st_size)
    if signature != self._last_stat:
      self._last_stat = signature
      try:
        with open(AMAP_STATE_PATH, encoding="utf-8") as f:
          data = json.load(f)
        self._data = data if isinstance(data, dict) else None
      except (OSError, ValueError):
        self._data = None
    data = self._data
    if not isinstance(data, dict):
      return
    try:
      age_s = time.time() - float(data.get("received_at_ms", 0)) / 1000.0
    except (TypeError, ValueError, OverflowError):
      self._data = None
      return
    if age_s < -1.0 or age_s > AMAP_STATE_TTL_S:
      self._data = None

  def _render(self, rect: rl.Rectangle):
    data = self._data
    if not isinstance(data, dict) or not data.get("nav_active"):
      return
    instruction = _text(data.get("instruction"), "直行")
    distance = _distance_text(data.get("distance_m"))
    main = instruction + (("  " + distance) if distance else "")
    road = _text(data.get("road"))
    remaining = _distance_text(data.get("route_remaining_m"))
    try:
      remain_s = int(data.get("route_remaining_s", -1))
    except (TypeError, ValueError):
      remain_s = -1
    eta = ""
    if remain_s >= 0:
      mins = (remain_s + 59) // 60
      eta = (f"{mins}分钟" if mins < 60 else f"{mins // 60}小时{mins % 60}分")
    summary = "高德领航"
    try:
      limit_kph = int(data.get("speed_limit_kph", -1))
    except (TypeError, ValueError):
      limit_kph = -1
    if limit_kph > 0:
      summary += f" · 限速 {limit_kph}"
    if remaining and eta:
      summary += f" · 剩余 {remaining} · {eta}"
    elif remaining:
      summary += f" · 剩余 {remaining}"

    main_size = 46
    line_height = 42
    road_text = road if road else ""
    card_w = min(max(520, rect.width - 80), 820)
    card_h = 128 if road_text else 92
    x = rect.x + (rect.width - card_w) / 2
    y = rect.y + 68

    rl.draw_rectangle_rounded(rl.Rectangle(x, y, card_w, card_h), 0.22, 12,
                              rl.Color(6, 16, 27, 220))
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(x, y, card_w, card_h), 0.22, 12, 3,
                                       rl.Color(46, 196, 255, 210))
    rl.draw_rectangle_rounded(rl.Rectangle(x + 13, y + 13, 5, card_h - 26), 0.5, 6,
                              rl.Color(65, 225, 255, 240))

    rl.draw_text_ex(self._font, summary, rl.Vector2(x + 30, y + 9), 26, 0,
                    rl.Color(148, 231, 255, 245))
    rl.draw_text_ex(self._font, main, rl.Vector2(x + 30, y + 34), main_size, 0,
                    rl.Color(243, 251, 255, 250))
    if road_text:
      fontSize = 30
      max_width = card_w - 60
      shown = road_text
      while measure_text_cached(self._font, shown + "...", fontSize).x > max_width and len(shown) > 2:
        shown = shown[:-1]
      if shown != road_text:
        shown += "..."
      rl.draw_text_ex(self._font, shown, rl.Vector2(x + 30, y + 88), fontSize, 0,
                      rl.Color(190, 217, 232, 245))
