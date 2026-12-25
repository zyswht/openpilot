"""Amap-style lane-level guidance strip fed directly by SRNav.

SRNav receives the stock Amap Auto broadcasts (navigation, lane guidance and
speed-limit fields) and posts a normalized snapshot to srnav_c3_bridge on UDP
48615. This module only reads that display state; it never publishes cereal
messages or changes driving controls.

The strip is deliberately wide and shallow so it can show the current maneuver
on the left and the ordered lane arrows from high德 drive_way_info in the
middle, leaving room for the remaining/arrival information on the right.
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
LANE_ICON_DIR = "/data/openpilot/srnav_bridge/lane_icons"

AMAP_DARK = rl.Color(14, 21, 31, 238)
AMAP_BORDER = rl.Color(77, 112, 138, 165)
AMAP_DOCK = rl.Color(10, 17, 26, 200)
AMAP_DOCK_BORDER = rl.Color(69, 146, 170, 135)
AMAP_WHITE = rl.Color(244, 250, 255, 255)
AMAP_MUTED = rl.Color(166, 187, 204, 255)
AMAP_ACCENT = rl.Color(103, 215, 255, 255)
AMAP_RECOMMENDED_BG = rl.Color(24, 104, 249, 246)
AMAP_RECOMMENDED_EDGE = rl.Color(105, 199, 255, 160)

_state_cache = {"last_check": 0.0, "last_stat": None, "data": None}


def _fresh_amap_state():
  """Return the display snapshot if fresh, otherwise None (0.2s read cache).

  Kept module-level so the guidance strip and the speed-limit display fallback
  share one cheap file read in the same UI frame.
  """
  now = time.monotonic()
  if now - _state_cache["last_check"] >= 0.2:
    _state_cache["last_check"] = now
    try:
      st = os.stat(AMAP_STATE_PATH)
    except OSError:
      _state_cache["last_stat"] = None
      _state_cache["data"] = None
    else:
      signature = (st.st_mtime_ns, st.st_size)
      if signature != _state_cache["last_stat"]:
        _state_cache["last_stat"] = signature
        try:
          with open(AMAP_STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
          _state_cache["data"] = data if isinstance(data, dict) else None
        except (OSError, ValueError):
          _state_cache["data"] = None
  data = _state_cache["data"]
  if not isinstance(data, dict):
    return None
  try:
    age_s = time.time() - float(data.get("received_at_ms", 0)) / 1000.0
  except (TypeError, ValueError, OverflowError):
    return None
  if age_s < -1.0 or age_s > AMAP_STATE_TTL_S:
    return None
  return data


def get_amap_speed_limit_kph():
  """Fresh high德 limit in km/h, or None. For the UI-only display fallback."""
  data = _fresh_amap_state()
  if not isinstance(data, dict):
    return None
  try:
    limit = int(data.get("speed_limit_kph", -1))
  except (TypeError, ValueError, OverflowError):
    return None
  return limit if limit > 0 else None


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


def _fit_font(font, text, start, minimum, max_width):
  size = start
  while size > minimum and measure_text_cached(font, text, size).x > max_width:
    size -= 1
  return size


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
    for x, y in points[1:-1]:
      rl.draw_circle(int(round(cx + x * s)), int(round(cy + y * s)), thick * 0.5, color)

  def head(x, y, dx, dy, length=30.0, width=45.0):
    _arrow_head(cx + x * s, cy + y * s, dx, dy, length * s, width * s, color)

  if icon == 8:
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
  line([(0, 50), (0, -18)])
  head(0, -49, 0, -1, 31, 46)


def _lane_code(value):
  raw = str(value).strip()
  if not raw:
    return None
  try:
    return int(raw)
  except ValueError:
    pass
  try:
    return int(raw.rsplit("_", 1)[-1])
  except (ValueError, IndexError):
    return None


def _parse_drive_way(raw):
  """Parse high德 13012 EXTRA_DRIVE_WAY into ordered (icon_code, advised)."""
  if not isinstance(raw, str) or not raw.strip():
    return []
  try:
    root = json.loads(raw)
  except (TypeError, ValueError):
    return []
  if not isinstance(root, dict) or not root.get("drive_way_enabled"):
    return []
  info = root.get("drive_way_info")
  if not isinstance(info, list):
    return []
  entries = []
  for pos, item in enumerate(info):
    if not isinstance(item, dict):
      continue
    try:
      order = int(item.get("drive_way_number", pos))
    except (TypeError, ValueError):
      order = pos
    code = _lane_code(item.get("drive_way_lane_Back_icon", ""))
    if code is None:
      continue
    advised_raw = item.get("trafficLaneAdvised", False)
    advised = (advised_raw is True or advised_raw == 1
               or str(advised_raw).strip().lower() in ("1", "true"))
    entries.append((order, pos, code, advised))
  entries.sort(key=lambda e: (e[0], e[1]))
  return [(code, advised) for _, _, code, advised in entries]


class AmapGuidanceRenderer(Widget):
  """Wide, shallow high德-style lane-level navigation strip (display only)."""

  def __init__(self):
    super().__init__()
    self._font = gui_app.font(FontWeight.SEMI_BOLD)
    self._data = None
    self._lane_textures = {}

  def update(self):
    self._data = _fresh_amap_state()

  @staticmethod
  def _geometry(rect):
    """Shared geometry for the bottom dock and its lane-strip contents.

    The integrated dock is bottom-anchored. Its upper half holds the lane strip
    and its lower half leaves a low band for the compact (~65 px tall) torque
    gauge, so the whole bottom HUD is compact instead of reserving space for
    the old tall torque arc.
    """
    w = max(820, min(1140, int(rect.width) - 1000))
    h = 158
    x = rect.x + (rect.width - w) / 2
    dock_top = rect.y + int(rect.height * 0.68)
    y = dock_top + 22
    dock_bottom = rect.y + int(rect.height * 0.942)
    dock_w = min(int(rect.width) - 40, w + 120)
    dock_x = rect.x + (rect.width - dock_w) / 2
    return x, y, w, h, dock_x, dock_top, dock_w, dock_bottom

  def render_dock(self, rect: rl.Rectangle, with_torque_bar=False):
    """Background only; call before the original TorqueBar renders.

    The untranslated TorqueBar remains the source of truth for steering angle
    / torque feedback. This dock merely groups it visually with the lane strip.
    """
    data = self._data
    if not isinstance(data, dict) or not data.get("nav_active"):
      return
    x, y, w, h, dock_x, dock_top, dock_w, dock_bottom = self._geometry(rect)
    if not with_torque_bar:
      dock_top = y - 16
      dock_bottom = y + h + 16
    dock = rl.Rectangle(dock_x, dock_top, dock_w, dock_bottom - dock_top)
    rl.draw_rectangle_rounded(dock, 0.115, 18, AMAP_DOCK)
    rl.draw_rectangle_rounded_lines_ex(dock, 0.115, 18, 2, AMAP_DOCK_BORDER)

  def _lane_texture(self, code):
    if code in self._lane_textures:
      return self._lane_textures[code]
    path = os.path.join(LANE_ICON_DIR, f"lane_pdf_{int(code)}.png")
    try:
      texture = rl.load_texture(path)
      if getattr(texture, "id", 0) <= 0:
        texture = None
    except Exception:
      texture = None
    self._lane_textures[code] = texture
    return texture

  def _draw_lanes(self, x, y, width, height, lanes):
    if not lanes:
      message = "暂无路口车道数据"
      size = 23
      tw = measure_text_cached(self._font, message, size).x
      rl.draw_text_ex(self._font, message,
                      rl.Vector2(x + (width - tw) / 2, y + (height - size) / 2),
                      size, 0, AMAP_MUTED)
      return

    lanes = lanes[:8]
    n = len(lanes)
    gap = 12.0
    lane_h = min(78.0, height - 34.0)
    lane_w = lane_h * 53.0 / 70.0
    total = n * lane_w + gap * (n - 1)
    if total > width:
      ratio = width / total
      lane_h *= ratio
      lane_w *= ratio
      gap *= ratio
      total = n * lane_w + gap * (n - 1)
    start = x + (width - total) / 2
    top = y + (height - lane_h) / 2
    any_advised = any(advised for _code, advised in lanes)
    for i, (code, advised) in enumerate(lanes):
      ix = start + i * (lane_w + gap)
      # Reference-HUD language: the advised lane gets a bright blue rounded
      # block with a white arrow; siblings dim when advice is present. If
      # high德 hasn't marked any lane, all arrows stay white.
      tint = AMAP_WHITE if (advised or not any_advised) else rl.Color(255, 255, 255, 105)
      if advised:
        pad = 5.0
        block = rl.Rectangle(ix - pad, top - pad, lane_w + pad * 2, lane_h + pad * 2)
        rl.draw_rectangle_rounded(block, 0.23, 12, AMAP_RECOMMENDED_BG)
        rl.draw_rectangle_rounded_lines_ex(block, 0.23, 12, 2, AMAP_RECOMMENDED_EDGE)
      texture = self._lane_texture(code)
      if texture is None:
        continue
      src = rl.Rectangle(0, 0, texture.width, texture.height)
      dest = rl.Rectangle(ix, top, lane_w, lane_h)
      rl.draw_texture_pro(texture, src, dest, rl.Vector2(0, 0), 0.0, tint)

  def _render(self, rect: rl.Rectangle):
    data = self._data
    if not isinstance(data, dict) or not data.get("nav_active"):
      return

    # The bottom dock (render_dock, painted before TorqueBar) supplies the
    # unified background; this pass paints only the lane-strip contents on it.
    x, y, w, h, _dock_x, _dock_top, _dock_w, _dock_bottom = self._geometry(rect)
    left_w = int(w * 0.36)
    right_w = int(w * 0.23)

    # A quiet separator between the navigation half and the compact torque
    # gauge in the lower part of the dock. If high德 gives a usable total and
    # remaining distance, a thin green progress line (reference-HUD style)
    # grows along that separator.
    split_y = y + h + 8
    split_a, split_b = x + 26, x + w - 26
    _arrow_line(split_a, split_y, split_b, split_y, 1, rl.Color(96, 126, 151, 95))
    try:
      total_m = int(data.get("route_total_m", -1))
      remaining_m = int(data.get("route_remaining_m", -1))
    except (TypeError, ValueError, OverflowError):
      total_m, remaining_m = -1, -1
    if total_m > 0 and 0 <= remaining_m <= total_m:
      progress = 1.0 - remaining_m / total_m
      if progress > 0.001:
        progress_end = split_a + (split_b - split_a) * progress
        _arrow_line(split_a, split_y, progress_end, split_y, 3,
                    rl.Color(82, 246, 178, 235))

    icon = data.get("icon", 0)
    try:
      icon = int(icon)
    except (TypeError, ValueError):
      icon = 0
    arrow_cx = x + max(60, int(w * 0.057))
    arrow_cy = y + h / 2 + 2
    _draw_maneuver_arrow(icon, arrow_cx, arrow_cy, 92, AMAP_WHITE)

    tx = x + int(w * 0.112)
    max_left_text_w = left_w - (tx - x) - 10
    rl.draw_text_ex(self._font, "高德领航", rl.Vector2(tx, y + 9), 19, 0, AMAP_ACCENT)

    instruction = _text(data.get("instruction"), "直行")
    distance = _km(data.get("distance_m"))
    i_size = _fit_font(self._font, instruction, 50, 36, max_left_text_w)
    d_size = _fit_font(self._font, distance, 43, 30, max_left_text_w - i_size * len(instruction) * 0.7) if distance else 0
    iw = measure_text_cached(self._font, instruction, i_size).x
    dw = measure_text_cached(self._font, distance, d_size).x if distance else 0
    while i_size > 38 and iw + dw + (10 if distance else 0) > max_left_text_w:
      i_size -= 1
      d_size = max(30, d_size - 1)
      iw = measure_text_cached(self._font, instruction, i_size).x
      dw = measure_text_cached(self._font, distance, d_size).x if distance else 0
    rl.draw_text_ex(self._font, instruction, rl.Vector2(tx, y + 29), i_size, 0, AMAP_WHITE)
    if distance:
      rl.draw_text_ex(self._font, distance,
                      rl.Vector2(x + left_w - 14 - dw, y + 37 + (i_size - d_size) * 0.5),
                      d_size, 0, AMAP_WHITE)

    road = _text(data.get("road")) or _text(data.get("current_road"))
    if road:
      prefix = "进入 "
      p_size = 29
      pw = measure_text_cached(self._font, prefix, p_size).x
      rl.draw_text_ex(self._font, prefix, rl.Vector2(tx, y + 91), p_size, 0, AMAP_MUTED)
      road_size = _fit_font(self._font, road, p_size, 21, max_left_text_w - pw)
      road = _truncate(self._font, road, road_size, max_left_text_w - pw)
      rl.draw_text_ex(self._font, road, rl.Vector2(tx + pw, y + 91), road_size, 0, AMAP_WHITE)

    destination = _text(data.get("destination"))
    if destination:
      dest = _truncate(self._font, "终点 " + destination, 19, max_left_text_w)
      rl.draw_text_ex(self._font, dest, rl.Vector2(tx, y + 128), 19, 0, AMAP_MUTED)

    # Thin separators keep the three data zones (maneuver / lanes / trip)
    # readable without looking like three separate cards.
    sep_color = rl.Color(96, 126, 151, 95)
    sep_top, sep_bottom = y + 18, y + h - 18
    _arrow_line(x + left_w + 5, sep_top, x + left_w + 5, sep_bottom, 2, sep_color)
    _arrow_line(x + w - right_w - 5, sep_top, x + w - right_w - 5, sep_bottom, 2, sep_color)

    lanes = _parse_drive_way(data.get("drive_way"))
    lane_x = x + left_w + 15
    lane_w_available = w - left_w - right_w - 30
    self._draw_lanes(lane_x, y + 4, lane_w_available, h - 8, lanes)

    # Right: remaining distance/time, estimated arrival clock and high德 limit.
    rtx = x + w - right_w + 12
    rt_max_w = right_w - 26
    remaining = _km(data.get("route_remaining_m"))
    try:
      remain_s = int(data.get("route_remaining_s", -1))
    except (TypeError, ValueError):
      remain_s = -1
    travel = _duration(remain_s)
    top_line = " · ".join(p for p in (remaining, travel) if p)
    if top_line:
      t_size = _fit_font(self._font, top_line, 28, 20, rt_max_w)
      rl.draw_text_ex(self._font, top_line, rl.Vector2(rtx, y + 20), t_size, 0, AMAP_WHITE)
    if 0 <= remain_s < 48 * 3600:
      arrival = time.strftime("%H:%M", time.localtime(time.time() + remain_s)) + "到"
      rl.draw_text_ex(self._font, arrival, rl.Vector2(rtx, y + 58), 25, 0, AMAP_MUTED)

    try:
      limit = int(data.get("speed_limit_kph", -1))
    except (TypeError, ValueError):
      limit = -1
    if limit > 0:
      cx = x + w - 37
      cy = y + h - 36
      r = 26
      rl.draw_circle(int(round(cx)), int(round(cy)), r + 4, rl.Color(231, 67, 67, 255))
      rl.draw_circle(int(round(cx)), int(round(cy)), r, rl.Color(246, 249, 252, 255))
      limit_text = str(limit)
      l_size = 27 if len(limit_text) <= 2 else 24
      tw = measure_text_cached(self._font, limit_text, l_size).x
      rl.draw_text_ex(self._font, limit_text,
                      rl.Vector2(cx - tw / 2, cy - l_size * 0.62),
                      l_size, 0, rl.Color(20, 28, 38, 255))
