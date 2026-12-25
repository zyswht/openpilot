"""Amap-style read-only guidance card fed directly by SRNav.

SRNav receives the stock Amap Auto broadcasts on the 7870/6225 head unit and
posts a normalized snapshot to srnav_c3_bridge (UDP 48615). This widget only
reads amap_nav.json and draws a freshness-limited navigation card in the C3
onroad HUD. It does not publish cereal messages or touch driving controls.
"""
import json
import math
import os
import time

import pyray as rl

from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

AMAP_STATE_PATH = "/data/openpilot/srnav_bridge/amap_nav.json"
AMAP_STATE_TTL_S = 3.5

AMAP_DARK = rl.Color(18, 24, 35, 242)
AMAP_LIGHT = rl.Color(231, 237, 242, 250)
AMAP_WHITE = rl.Color(244, 250, 255, 255)
AMAP_MUTED = rl.Color(166, 187, 204, 255)
AMAP_ACCENT = rl.Color(103, 215, 255, 255)
AMAP_INK = rl.Color(20, 30, 42, 255)


def _text(value, fallback=""):
  return value.strip() if isinstance(value, str) and value.strip() else fallback


def _km(metres):
  try:
    value = int(metres)
  except (TypeError, ValueError):
    return ""
  if value < 0:
    return ""
  if value >= 1000:
    return f"{value / 1000:.1f}公里"
  return f"{value}米"


def _duration(seconds):
  try:
    value = int(seconds)
  except (TypeError, ValueError):
    return ""
  if value < 0:
    return ""
  mins = (value + 59) // 60
  if mins < 60:
    return f"{mins}分钟"
  if mins < 1440:
    return f"{mins // 60}小时{mins % 60}分钟"
  return f"{mins // 1440}天"


def _truncate(font, text, size, max_width):
  try:
    width = measure_text_cached(font, text, size).x
  except Exception:
    return text
  if width <= max_width:
    return text
  cut = text
  while len(cut) > 1:
    cut = cut[:-1]
    if measure_text_cached(font, cut + "…", size).x <= max_width:
      break
  return cut + "…"


def _arrow_line(x1, y1, x2, y2, thick, color):
  rl.draw_line_ex(rl.Vector2(x1, y1), rl.Vector2(x2, y2), thick, color)


def _arrow_head(tip_x, tip_y, dx, dy, length, width, color):
  n = math.hypot(dx, dy)
  if n <= 0.0:
    return
  dx /= n
  dy /= n
  bx = tip_x - dx * length
  by = tip_y - dy * length
  nx, ny = -dy, dx
  rl.draw_triangle(rl.Vector2(tip_x, tip_y),
                   rl.Vector2(bx + nx * width * 0.5, by + ny * width * 0.5),
                   rl.Vector2(bx - nx * width * 0.5, by - ny * width * 0.5), color)


def _draw_maneuver_arrow(icon, cx, cy, size, color):
  """Thick white turn arrow, geometry only (no icon font dependency)."""
  s = size / 100.0
  thick = 15.0 * s

  def line(points):
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
      _arrow_line(cx + x1 * s, cy + y1 * s, cx + x2 * s, cy + y2 * s, thick, color)
    # Round the bends/arc joins so the thick stroke stays seamless.
    for x, y in points[1:-1]:
      rl.draw_circle(int(round(cx + x * s)), int(round(cy + y * s)), thick * 0.5, color)

  def head(x, y, dx, dy, length=30.0, width=45.0):
    _arrow_head(cx + x * s, cy + y * s, dx, dy, length * s, width * s, color)

  if icon == 8:
    # U-turn: climb the right leg, arc over the top, come down the left leg.
    pts = [(45, 50), (45, -10)]
    for i in range(1, 13):
      a = math.radians(-180.0 * i / 12.0)
      pts.append((13.0 + 32.0 * math.cos(a), -10.0 + 32.0 * math.sin(a)))
    pts.append((-19, 17))
    line(pts)
    head(-19, 48, 0, 1, 30, 46)
    return
  if icon in (1, 2):
    line([(20, 50), (20, -5), (-25, -5)])
    head(-56, -5, -1, 0, 30, 44)
    return
  if icon == 3:
    line([(-20, 50), (-20, -5), (25, -5)])
    head(56, -5, 1, 0, 30, 44)
    return
  if icon == 4:
    line([(28, 50), (-19, -18)])
    head(-39, -42, -1, -1, 31, 44)
    return
  if icon == 5:
    line([(-28, 50), (19, -18)])
    head(39, -42, 1, -1, 31, 44)
    return
  if icon == 15:
    for i in range(24):
      a0 = 2 * math.pi * i / 24
      a1 = 2 * math.pi * (i + 1) / 24
      _arrow_line(cx + math.cos(a0) * 31 * s, cy + math.sin(a0) * 31 * s,
                  cx + math.cos(a1) * 31 * s, cy + math.sin(a1) * 31 * s, thick, color)
    rl.draw_circle(int(cx), int(cy), 8 * s, color)
    return
  # Straight (also used for unknown/unsupported codes).
  line([(0, 50), (0, -18)])
  head(0, -49, 0, -1, 31, 46)


class AmapGuidanceRenderer(Widget):
  """Amap-like navigation card in the C3 onroad HUD (display only)."""

  def __init__(self):
    super().__init__()
    self._font = gui_app.font(FontWeight.SEMI_BOLD)
    # Keep the already-proven CJK-capable semibold face for the big action text.
    self._font_bold = self._font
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

    # Deliberately below the top-left MAX/set-speed stack, clear of the large
    # centre speed readout. This is the same top-left region as Amap's own HUD.
    w, h = 560, 300
    x = rect.x + 34
    y = rect.y + 258
    body_h = 236
    footer_h = h - body_h

    outer = rl.Rectangle(x, y, w, h)
    rl.draw_rectangle_rounded(outer, 0.11, 16, AMAP_LIGHT)
    top = rl.Rectangle(x, y, w, body_h)
    rl.draw_rectangle_rounded(top, 0.13, 16, AMAP_DARK)
    # Square off only the bottom edge of the dark body so the light footer
    # forms a clean status strip (like the Amap card's distance/time footer).
    rl.draw_rectangle(x + 1, y + 32, w - 2, body_h - 32, AMAP_DARK)

    icon = data.get("icon", 0)
    try:
      icon = int(icon)
    except (TypeError, ValueError):
      icon = 0
    arrow_cx = x + 91
    arrow_cy = y + 112
    _draw_maneuver_arrow(icon, arrow_cx, arrow_cy, 118, AMAP_WHITE)

    tx = x + 182
    max_text_w = x + w - 24 - tx
    rl.draw_text_ex(self._font, "高德领航", rl.Vector2(tx, y + 12), 25, 0, AMAP_ACCENT)

    instruction = _text(data.get("instruction"), "直行")
    distance = _km(data.get("distance_m"))
    i_size = 64
    d_size = 54
    while i_size > 42:
      iw = measure_text_cached(self._font_bold, instruction, i_size).x
      dw = measure_text_cached(self._font_bold, distance, d_size).x if distance else 0
      if iw + dw + (16 if distance else 0) <= max_text_w:
        break
      i_size -= 2
      d_size -= 2
    rl.draw_text_ex(self._font_bold, instruction, rl.Vector2(tx, y + 42), i_size, 0, AMAP_WHITE)
    if distance:
      dw = measure_text_cached(self._font_bold, distance, d_size).x
      # Vertically align the smaller distance with the large instruction.
      rl.draw_text_ex(self._font_bold, distance,
                      rl.Vector2(x + w - 24 - dw, y + 52 + (i_size - d_size) * 0.5),
                      d_size, 0, AMAP_WHITE)

    road = _text(data.get("road")) or _text(data.get("current_road"))
    if road:
      prefix = "进入 "
      pw = measure_text_cached(self._font, prefix, 35).x
      rl.draw_text_ex(self._font, prefix, rl.Vector2(tx, y + 124), 35, 0, AMAP_MUTED)
      road_size = 35
      while road_size > 25 and measure_text_cached(self._font, road, road_size).x > max_text_w - pw:
        road_size -= 2
      road = _truncate(self._font, road, road_size, max_text_w - pw)
      rl.draw_text_ex(self._font, road, rl.Vector2(tx + pw, y + 124), road_size, 0, AMAP_WHITE)

    destination = _text(data.get("destination"))
    if destination:
      dest = _truncate(self._font, "终点 " + destination, 24, max_text_w)
      rl.draw_text_ex(self._font, dest, rl.Vector2(tx, y + 172), 24, 0, AMAP_MUTED)

    # Light footer: remaining distance / time / estimated clock arrival / limit.
    footer = []
    remaining = _km(data.get("route_remaining_m"))
    try:
      remain_s = int(data.get("route_remaining_s", -1))
    except (TypeError, ValueError):
      remain_s = -1
    if remaining:
      footer.append(remaining)
    travel = _duration(remain_s)
    if travel:
      footer.append(travel)
    if 0 <= remain_s < 48 * 3600:
      footer.append(time.strftime("%H:%M", time.localtime(time.time() + remain_s)) + "到")
    try:
      limit = int(data.get("speed_limit_kph", -1))
    except (TypeError, ValueError):
      limit = -1
    if limit > 0:
      footer.append(f"限速{limit}")
    footer_text = " · ".join(footer)
    if not footer_text:
      footer_text = "高德实时导航"
    f_size = 33
    while f_size > 23 and measure_text_cached(self._font, footer_text, f_size).x > w - 44:
      f_size -= 1
    if measure_text_cached(self._font, footer_text, f_size).x > w - 44:
      footer_text = _truncate(self._font, footer_text, f_size, w - 44)
    rl.draw_text_ex(self._font, footer_text, rl.Vector2(x + 22, y + body_h + (footer_h - f_size) // 2),
                    f_size, 0, AMAP_INK)
