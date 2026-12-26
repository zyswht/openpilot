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

from openpilot.system.ui.lib.application import FONT_DIR, FONT_SCALE, FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

AMAP_STATE_PATH = "/data/openpilot/srnav_bridge/amap_nav.json"
AMAP_STATE_TTL_S = 3.5
LANE_ICON_DIR = "/data/openpilot/srnav_bridge/lane_icons"

AMAP_DARK = rl.Color(14, 21, 31, 238)
AMAP_BORDER = rl.Color(77, 112, 138, 165)
AMAP_DOCK = rl.Color(8, 16, 27, 72)
AMAP_DOCK_BORDER = rl.Color(138, 197, 225, 64)
AMAP_TEXT_BACK = rl.Color(4, 11, 20, 82)
AMAP_WHITE = rl.Color(244, 250, 255, 255)
AMAP_MUTED = rl.Color(190, 210, 225, 255)
AMAP_ACCENT = rl.Color(125, 225, 255, 255)
AMAP_RECOMMENDED_BG = rl.Color(24, 104, 249, 246)
AMAP_RECOMMENDED_EDGE = rl.Color(105, 199, 255, 160)
AMAP_SHADOW = rl.Color(0, 0, 0, 235)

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


class _DynamicFontSet:
  """OpFont primary + Unifont fallback for glyphs absent from OpFont.

  OpFont's OTF covers 6316 CJK codepoints but misses many rare road-name
  characters (e.g. 坳, 埗, 嶂, 滘, 碣).  Both fonts are loaded as small
  codepoint subsets; only runs containing a missing glyph use Unifont.
  """

  def __init__(self, primary, fallback=None):
    self.primary = primary
    self.fallback = fallback
    try:
      self._primary_cps = {int(primary.glyphs[i].value) for i in range(primary.glyphCount)}
    except Exception:
      self._primary_cps = set()

  def runs(self, text):
    if self.fallback is None:
      return [(text, self.primary)]
    out = []
    start = 0
    first_use_fallback = None
    for i, ch in enumerate(text):
      use_fallback = ord(ch) not in self._primary_cps
      if first_use_fallback is None:
        first_use_fallback = use_fallback
      elif use_fallback != first_use_fallback:
        out.append((text[start:i], self.fallback if first_use_fallback else self.primary))
        start = i
        first_use_fallback = use_fallback
    if text:
      out.append((text[start:], self.fallback if first_use_fallback else self.primary))
    return out

  def width(self, text, size):
    return sum(rl.measure_text_ex(font, run, size * FONT_SCALE, 0).x
               for run, font in self.runs(text))

  def unload(self):
    for font in (self.primary, self.fallback):
      if font is not None:
        try:
          rl.unload_font(font)
        except Exception:
          pass


def _text_width(font, text, size, direct=False):
  if direct:
    # Dynamic fonts are not in gui_app._fonts, so don't send them through
    # font_fallback()/measure_text_cached() after a language switch.
    if isinstance(font, _DynamicFontSet):
      return font.width(text, size)
    return rl.measure_text_ex(font, text, size * FONT_SCALE, 0).x
  return measure_text_cached(font, text, size).x


def _truncate(font, text, size, max_width, direct=False):
  try:
    width = _text_width(font, text, size, direct)
  except Exception:
    return text
  if width <= max_width:
    return text
  cut = text
  while len(cut) > 1:
    cut = cut[:-1]
    if _text_width(font, cut + "…", size, direct) <= max_width:
      break
  return cut + "…"


def _fit_font(font, text, start, minimum, max_width, direct=False):
  size = start
  while size > minimum and _text_width(font, text, size, direct) > max_width:
    size -= 1
  return size


def _draw_text_shadow(font, text, position, size, color):
  """Keep thin text readable over the translucent camera background."""
  for dx, dy in ((-1.6, 0.0), (1.6, 0.0), (0.0, -1.6), (0.0, 1.6)):
    rl.draw_text_ex(font, text, rl.Vector2(position.x + dx, position.y + dy),
                    size, 0, AMAP_SHADOW)
  rl.draw_text_ex(font, text, position, size, 0, color)


def _draw_dynamic_text_shadow(font, text, position, size, color):
  """Same shadow for the custom OTF font, bypassing font_fallback()."""
  draw = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)
  scaled = size * FONT_SCALE
  if isinstance(font, _DynamicFontSet):
    x = position.x
    for run, run_font in font.runs(text):
      for dx, dy in ((-1.6, 0.0), (1.6, 0.0), (0.0, -1.6), (0.0, 1.6)):
        draw(run_font, run, rl.Vector2(x + dx, position.y + dy),
             scaled, 0, AMAP_SHADOW)
      draw(run_font, run, rl.Vector2(x, position.y), scaled, 0, color)
      x += rl.measure_text_ex(run_font, run, scaled, 0).x
    return
  for dx, dy in ((-1.6, 0.0), (1.6, 0.0), (0.0, -1.6), (0.0, 1.6)):
    draw(font, text, rl.Vector2(position.x + dx, position.y + dy),
         scaled, 0, AMAP_SHADOW)
  draw(font, text, position, scaled, 0, color)


def _short_destination(destination):
  """Drop long province/city prefixes so the meaningful street stays visible."""
  if len(destination) > 12:
    for sep in ("市", "自治州", "地区", "盟"):
      idx = destination.rfind(sep)
      if idx >= 0 and idx + len(sep) < len(destination):
        return destination[idx + len(sep):]
  return destination


def _truncate_destination(font, destination, size, max_width, direct=False):
  """Keep the tail (street + number) when a destination still doesn't fit."""
  prefix = "终点 "
  full = prefix + destination
  if _text_width(font, full, size, direct) <= max_width:
    return full
  tail = destination
  while len(tail) > 1 and _text_width(font, prefix + "…" + tail, size, direct) > max_width:
    tail = tail[1:]
  return prefix + "…" + tail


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
  # raylib's DrawTriangle needs counter-clockwise vertices.  The original
  # tip/base1/base2 order is clockwise on screen, so every arrow head was
  # backface-culled and only the stem was visible.  Swap the two base corners.
  rl.draw_triangle(rl.Vector2(tip_x, tip_y),
                   rl.Vector2(bx - nx * width * 0.5, by - ny * width * 0.5),
                   rl.Vector2(bx + nx * width * 0.5, by + ny * width * 0.5), color)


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


def _parse_baidu_lanes(data):
  """Baidu lane arrows are normalised by SRNav to arrow symbols + advised flags."""
  arrows = data.get("lane_arrows")
  if not isinstance(arrows, list):
    return []
  advised = data.get("lane_advised")
  code_by_arrow = {"↑": 15, "←": 16, "→": 18, "↶": 20}
  out = []
  for i, arrow in enumerate(arrows[:12]):
    code = code_by_arrow.get(str(arrow), 15)
    rec = isinstance(advised, list) and i < len(advised) and advised[i] is True
    out.append((code, rec))
  return out


def _maneuver_icon_for_instruction(instruction):
  """Map Baidu instruction text to the existing vector maneuver glyph codes."""
  text = instruction or ""
  if "掉头" in text:
    return 8
  if "环岛" in text:
    return 15
  if "左前" in text:
    return 4
  if "右前" in text:
    return 5
  if "左" in text:
    return 2
  if "右" in text:
    return 3
  return 9


def _has_guidance_display(data):
  """Route guidance is active, or Amap cruise has lane/speed data to show."""
  if not isinstance(data, dict):
    return False
  if data.get("nav_active"):
    return True
  source = str(data.get("source") or "amap").lower()
  if source == "baidu":
    if _parse_baidu_lanes(data):
      return True
  elif _parse_drive_way(data.get("drive_way")):
    return True
  try:
    return int(data.get("speed_limit_kph", -1)) > 0
  except (TypeError, ValueError, OverflowError):
    return False


class AmapGuidanceRenderer(Widget):
  """Wide, shallow high德-style lane-level navigation strip (display only)."""

  def __init__(self):
    super().__init__()
    self._font = gui_app.font(FontWeight.SEMI_BOLD)
    self._data = None
    self._lane_textures = {}
    self._dynamic_font = None
    self._dynamic_cps = None

  def update(self):
    self._data = _fresh_amap_state()

  def _dynamic_font_for(self, text):
    """Load the missing dynamic Chinese glyphs from OpFont + Unifont OTFs.

    The regular zh-CHS BMFont only contains glyphs found in translations and
    source literals.  Road names come from Amap at runtime and contain many
    other common characters.  OpFont OTF covers most of them, while rare road
    characters missing from OpFont are supplied by the broader Unifont OTF.
    """
    cps = tuple(sorted({ord(c) for c in text if ord(c) >= 32}))
    if self._dynamic_cps == cps:
      return self._dynamic_font or self._font
    old = self._dynamic_font
    primary = None
    cp_buf = None
    cp_ptr = None
    if cps:
      # pyray's wrapper address-of's a bare int[] again (int(*)[]);
      # pass a real int* exactly like the official fonts/process.py does.
      # Keep cp_buf alive until load_font_ex returns; a bare cast would leave
      # the pointer dangling if Python frees the temporary array first.
      cp_buf = rl.ffi.new("int[]", list(cps))
      cp_ptr = rl.ffi.cast("int *", cp_buf)
    for name in ("OpFont-Regular.otf", "OpFont-SemiBold.otf"):
      try:
        candidate = rl.load_font_ex(str(FONT_DIR / name), 48, cp_ptr, len(cps))
      except Exception:
        candidate = None
      if candidate is not None and getattr(candidate, "glyphCount", 0) > 0 \
          and getattr(getattr(candidate, "texture", None), "id", 0) > 0:
        primary = candidate
        break
    self._dynamic_cps = cps
    if primary is None:
      self._dynamic_font = None
      if old is not None:
        try:
          old.unload()
        except Exception:
          pass
      return self._font
    fallback = None
    try:
      loaded_cps = {int(primary.glyphs[i].value) for i in range(primary.glyphCount)}
    except Exception:
      loaded_cps = set(cps)
    if loaded_cps != set(cps):
      try:
        unifont = rl.load_font_ex(str(FONT_DIR / "unifont.otf"), 48, cp_ptr, len(cps))
        if getattr(unifont, "glyphCount", 0) > 0 \
            and getattr(getattr(unifont, "texture", None), "id", 0) > 0:
          fallback = unifont
      except Exception:
        fallback = None
    for loaded_font in (primary, fallback):
      if loaded_font is None:
        continue
      try:
        rl.gen_texture_mipmaps(loaded_font.texture)
        rl.set_texture_filter(loaded_font.texture, rl.TextureFilter.TEXTURE_FILTER_TRILINEAR)
      except Exception:
        pass
    dynamic_font = _DynamicFontSet(primary, fallback)
    self._dynamic_font = dynamic_font
    if old is not None:
      try:
        old.unload()
      except Exception:
        pass
    return dynamic_font

  @staticmethod
  def _geometry(rect):
    """Shared geometry for the bottom dock and its lane-strip contents.

    The integrated dock is bottom-anchored. Its upper half holds the lane strip
    and its lower half leaves a low band for the compact (~65 px tall) torque
    gauge, so the whole bottom HUD is compact instead of reserving space for
    the old tall torque arc.
    """
    w = max(860, min(1240, int(rect.width) - 800))
    h = 158
    x = rect.x + (rect.width - w) / 2
    dock_top = rect.y + int(rect.height * 0.59)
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
    if not _has_guidance_display(data):
      return
    x, y, w, h, dock_x, dock_top, dock_w, dock_bottom = self._geometry(rect)
    if not with_torque_bar:
      dock_top = y - 16
      dock_bottom = y + h + 16
    dock = rl.Rectangle(dock_x, dock_top, dock_w, dock_bottom - dock_top)
    rl.draw_rectangle_rounded(dock, 0.115, 18, AMAP_DOCK)
    # Keep the outer dock airy; only the thin text/lane strip gets extra
    # local contrast so white text stays legible on a bright daytime camera.
    text_band = rl.Rectangle(x - 12, y - 6, w + 24, h + 14)
    rl.draw_rectangle_rounded(text_band, 0.085, 14, AMAP_TEXT_BACK)
    rl.draw_rectangle_rounded_lines_ex(dock, 0.115, 18, 1.5, AMAP_DOCK_BORDER)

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
      _draw_text_shadow(self._font, message,
                        rl.Vector2(x + (width - tw) / 2, y + (height - size) / 2),
                        size, AMAP_MUTED)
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

  def _draw_service_area(self, font, x, y, width, height, name, distance, facilities):
    """When Baidu has no lane array, use the same middle slot for service info."""
    label = "下一服务区"
    lw = _text_width(font, label, 20, True)
    _draw_dynamic_text_shadow(font, label, rl.Vector2(x + (width - lw) / 2, y + 8),
                              20, AMAP_ACCENT)
    line = name + ("  " + distance if distance else "")
    size = _fit_font(font, line, 31, 22, width - 8, True)
    tw = _text_width(font, line, size, True)
    _draw_dynamic_text_shadow(font, line, rl.Vector2(x + (width - tw) / 2, y + 42),
                              size, AMAP_WHITE)
    if facilities:
      fsize = _fit_font(font, facilities, 23, 18, width - 8, True)
      fac = _truncate(font, facilities, fsize, width - 8, True)
      fw = _text_width(font, fac, fsize, True)
      _draw_dynamic_text_shadow(font, fac, rl.Vector2(x + (width - fw) / 2, y + 92),
                                fsize, AMAP_MUTED)

  def _render(self, rect: rl.Rectangle):
    data = self._data
    if not _has_guidance_display(data):
      return

    # The bottom dock (render_dock, painted before TorqueBar) supplies the
    # unified background; this pass paints only the lane-strip contents on it.
    x, y, w, h, _dock_x, _dock_top, _dock_w, _dock_bottom = self._geometry(rect)
    left_w = int(w * 0.40)
    right_w = int(w * 0.22)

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

    source = str(data.get("source") or "amap").lower()
    instruction = _text(data.get("instruction"), "直行")
    icon = data.get("icon", 0)
    try:
      icon = int(icon)
    except (TypeError, ValueError):
      icon = 0
    if source == "baidu":
      icon = _maneuver_icon_for_instruction(instruction)
    arrow_cx = x + max(60, int(w * 0.057))
    arrow_cy = y + h / 2 + 2
    if icon:
      _draw_maneuver_arrow(icon, arrow_cx + 1.6, arrow_cy + 1.6, 92, AMAP_SHADOW)
      _draw_maneuver_arrow(icon, arrow_cx, arrow_cy, 92, AMAP_WHITE)

    tx = x + int(w * 0.112)
    max_left_text_w = left_w - (tx - x) - 10

    distance = _km(data.get("distance_m"))
    road = _text(data.get("road")) or _text(data.get("current_road"))
    destination = _text(data.get("destination"))
    service_name = _text(data.get("service_area_name"))
    service_distance = _km(data.get("service_area_distance_m"))
    service_facilities = _text(data.get("service_area_facilities"))
    source_label = "百度领航" if source == "baidu" else "高德领航"

    # The regular zh-CHS BMFont is generated from translation/source literals
    # only (992 glyphs).  Dynamic Amap road names contain characters outside
    # that atlas, so draw all variable left-zone text with a small OpFont OTF
    # subset covering exactly the characters needed by this snapshot.
    font = self._dynamic_font_for("进入 终点 " + source_label + instruction + distance
                                 + road + destination + service_name + service_distance
                                 + service_facilities + "…")
    _draw_dynamic_text_shadow(font, source_label, rl.Vector2(tx, y + 9), 19, AMAP_ACCENT)

    i_size = _fit_font(font, instruction, 50, 36, max_left_text_w, True)
    d_size = _fit_font(font, distance, 43, 30, max_left_text_w - i_size * len(instruction) * 0.7, True) if distance else 0
    iw = _text_width(font, instruction, i_size, True)
    dw = _text_width(font, distance, d_size, True) if distance else 0
    while i_size > 38 and iw + dw + (10 if distance else 0) > max_left_text_w:
      i_size -= 1
      d_size = max(30, d_size - 1)
      iw = _text_width(font, instruction, i_size, True)
      dw = _text_width(font, distance, d_size, True) if distance else 0
    _draw_dynamic_text_shadow(font, instruction, rl.Vector2(tx, y + 29), i_size, AMAP_WHITE)
    if distance:
      _draw_dynamic_text_shadow(font, distance,
                                rl.Vector2(x + left_w - 14 - dw, y + 37 + (i_size - d_size) * 0.5),
                                d_size, AMAP_WHITE)

    if road:
      prefix = "" if source == "baidu" else "进入 "
      p_size = 31
      pw = _text_width(font, prefix, p_size, True)
      _draw_dynamic_text_shadow(font, prefix, rl.Vector2(tx, y + 91), p_size, AMAP_MUTED)
      road_size = _fit_font(font, road, p_size, 21, max_left_text_w - pw, True)
      road = _truncate(font, road, road_size, max_left_text_w - pw, True)
      _draw_dynamic_text_shadow(font, road, rl.Vector2(tx + pw, y + 91), road_size, AMAP_WHITE)

    if destination:
      dest = _truncate_destination(font, _short_destination(destination), 21, max_left_text_w, True)
      _draw_dynamic_text_shadow(font, dest, rl.Vector2(tx, y + 128), 21, rl.Color(226, 238, 247, 255))

    # Thin separators keep the three data zones (maneuver / lanes / trip)
    # readable without looking like three separate cards.
    sep_color = rl.Color(96, 126, 151, 95)
    sep_top, sep_bottom = y + 18, y + h - 18
    _arrow_line(x + left_w + 5, sep_top, x + left_w + 5, sep_bottom, 2, sep_color)
    _arrow_line(x + w - right_w - 5, sep_top, x + w - right_w - 5, sep_bottom, 2, sep_color)

    lanes = _parse_drive_way(data.get("drive_way"))
    if source == "baidu":
      lanes = _parse_baidu_lanes(data)
    lane_x = x + left_w + 15
    lane_w_available = w - left_w - right_w - 30
    if not lanes and source == "baidu" and service_name:
      self._draw_service_area(font, lane_x, y + 4, lane_w_available, h - 8,
                              service_name, service_distance, service_facilities)
    else:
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
    if source == "baidu":
      remaining = _text(data.get("remaining_text")) or remaining
      travel = _text(data.get("eta_text")) or travel
    top_line = " · ".join(p for p in (remaining, travel) if p)
    if top_line:
      t_size = _fit_font(self._font, top_line, 28, 20, rt_max_w)
      _draw_text_shadow(self._font, top_line, rl.Vector2(rtx, y + 20), t_size, AMAP_WHITE)
    if 0 <= remain_s < 48 * 3600:
      arrival = time.strftime("%H:%M", time.localtime(time.time() + remain_s)) + "到"
      _draw_text_shadow(self._font, arrival, rl.Vector2(rtx, y + 58), 25, AMAP_MUTED)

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
