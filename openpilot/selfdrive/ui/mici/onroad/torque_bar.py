import math
import time
from functools import wraps
from collections import OrderedDict

import numpy as np
import pyray as rl
from opendbc.car import ACCELERATION_DUE_TO_GRAVITY
from openpilot.selfdrive.ui.mici.onroad import blend_colors
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.lib.shader_polygon import draw_polygon, Gradient
from openpilot.system.ui.widgets import Widget
from openpilot.common.filter_simple import FirstOrderFilter

# TODO: arc_bar_pts doesn't consider rounded end caps part of the angle span
TORQUE_ANGLE_SPAN = 12.7

DEBUG = False


def quantized_lru_cache(maxsize=128):
  def decorator(func):
    cache = OrderedDict()
    @wraps(func)
    def wrapper(r_mid, thickness, a0_deg, a1_deg, **kwargs):
      # Quantize inputs: balanced for smoothness vs cache effectiveness
      key = (round(r_mid),
             round(thickness),           # 1px precision for smoother height transitions
             round(a0_deg * 10) / 10,    # 0.1° precision for smoother angle transitions
             round(a1_deg * 10) / 10,
             tuple(sorted(kwargs.items())))

      if key in cache:
        cache.move_to_end(key)
      else:
        if len(cache) >= maxsize:
          cache.popitem(last=False)

        result = func(r_mid, thickness, a0_deg, a1_deg, **kwargs)
        cache[key] = result
      return cache[key]
    return wrapper
  return decorator


@quantized_lru_cache(maxsize=256)
def arc_bar_pts(r_mid: float, thickness: float,
                a0_deg: float, a1_deg: float,
                *, max_points: int = 100, cap_segs: int = 10,
                cap_radius: float = 7, px_per_seg: float = 2.0) -> np.ndarray:
  """Return Nx2 np.float32 points for a single closed polygon (rounded thick arc), centered at origin."""

  def get_cap(left: bool, a_deg: float):
    # end cap at a1: center (a1), sweep a1→a1+180 (skip endpoints to avoid dupes)
    # quarter arc (outer corner) at a1 with fixed pixel radius cap_radius

    nx, ny = math.cos(math.radians(a_deg)), math.sin(math.radians(a_deg))  # outward normal
    tx, ty = -ny, nx  # tangent (CCW)

    mx, my = nx * r_mid, ny * r_mid  # mid-point at a1
    if DEBUG:
      rl.draw_circle(int(mx), int(my), 4, rl.PURPLE)

    ex = mx + nx * (half - cap_radius)
    ey = my + ny * (half - cap_radius)

    if DEBUG:
      rl.draw_circle(int(ex), int(ey), 2, rl.WHITE)

    # sweep 90° in the local (t,n) frame: from outer edge toward inside
    if not left:
      alpha = np.deg2rad(np.linspace(90, 0, cap_segs + 2))[1:-1]
    else:
      alpha = np.deg2rad(np.linspace(180, 90, cap_segs + 2))[1:-1]
    cap_end = np.c_[ex + np.cos(alpha) * cap_radius * tx + np.sin(alpha) * cap_radius * nx,
                    ey + np.cos(alpha) * cap_radius * ty + np.sin(alpha) * cap_radius * ny]

    # bottom quarter (inner corner) at a1
    ex2 = mx + nx * (-half + cap_radius)
    ey2 = my + ny * (-half + cap_radius)
    if DEBUG:
      rl.draw_circle(int(ex2), int(ey2), 2, rl.WHITE)

    if not left:
      alpha2 = np.deg2rad(np.linspace(0, -90, cap_segs + 1))[:-1]  # include 0 once, exclude -90
    else:
      alpha2 = np.deg2rad(np.linspace(90 - 90 - 90, 0 - 90 - 90, cap_segs + 1))[:-1]
    cap_end_bot = np.c_[ex2 + np.cos(alpha2) * cap_radius * tx + np.sin(alpha2) * cap_radius * nx,
                        ey2 + np.cos(alpha2) * cap_radius * ty + np.sin(alpha2) * cap_radius * ny]

    # append to the top quarter
    if not left:
      cap_end = np.vstack((cap_end, cap_end_bot))
    else:
      cap_end = np.vstack((cap_end_bot, cap_end))

    return cap_end

  if a1_deg < a0_deg:
    a0_deg, a1_deg = a1_deg, a0_deg
  half = thickness * 0.5

  cap_radius = min(cap_radius, half)

  span = max(1e-3, a1_deg - a0_deg)

  # pick arc segment count from arc length, clamp to shader points[] budget
  arc_len = r_mid * math.radians(span)
  arc_segs = max(6, int(arc_len / px_per_seg))
  max_arc = (max_points - (4 * cap_segs + 3)) // 2
  arc_segs = max(6, min(arc_segs, max_arc))

  # outer arc a0→a1
  ang_o = np.deg2rad(np.linspace(a0_deg, a1_deg, arc_segs + 1))
  outer = np.c_[np.cos(ang_o) * (r_mid + half),
                np.sin(ang_o) * (r_mid + half)]

  # end cap at a1
  cap_end = get_cap(False, a1_deg)

  # inner arc a1→a0
  ang_i = np.deg2rad(np.linspace(a1_deg, a0_deg, arc_segs + 1))
  inner = np.c_[np.cos(ang_i) * (r_mid - half),
                np.sin(ang_i) * (r_mid - half)]

  # start cap at a0
  cap_start = get_cap(True, a0_deg)

  pts = np.vstack((outer, cap_end, inner, cap_start, outer[:1])).astype(np.float32)

  # Rotate to start from middle of cap for proper triangulation
  pts = np.roll(pts, cap_segs, axis=0)

  if DEBUG:
    n = len(pts)
    idx = int(time.monotonic() * 12) % max(1, n)  # speed: 12 pts/sec
    for i, (x, y) in enumerate(pts):
      j = (i - idx) % n  # rotate the gradient
      t = j / n
      color = rl.Color(255, int(255 * (1 - t)), int(255 * t), 255)
      rl.draw_circle(int(x), int(y), 2, color)

  return pts


DEFAULT_MAX_LAT_ACCEL = 3.0  # m/s^2


class TorqueBar(Widget):
  def __init__(self, demo: bool = False, scale: float = 1.0, always: bool = False, compact: bool = False):
    super().__init__()
    self._demo = demo
    self._scale = scale
    self._always = always
    self._compact = compact
    self._compact_font = gui_app.font(FontWeight.SEMI_BOLD) if compact else None
    self._torque_filter = FirstOrderFilter(0, 0.1, 1 / gui_app.target_fps)
    self._torque_line_alpha_filter = FirstOrderFilter(0.0, 0.1, 1 / gui_app.target_fps)

  def update_filter(self, value: float):
    """Update the torque filter value (for demo mode)."""
    self._torque_filter.update(value)

  def _update_state(self):
    if self._demo:
      return

    # torque line
    if ui_state.sm['controlsState'].lateralControlState.which() in ('angleState', 'curvatureState'):
      controls_state = ui_state.sm['controlsState']
      car_state = ui_state.sm['carState']
      live_parameters = ui_state.sm['liveParameters']
      car_control = ui_state.sm['carControl']

      # Include lateral accel error in estimated torque utilization
      actual_lateral_accel = controls_state.curvature * car_state.vEgo ** 2
      desired_lateral_accel = controls_state.desiredCurvature * car_state.vEgo ** 2
      accel_diff = (desired_lateral_accel - actual_lateral_accel)

      # Include road roll in estimated torque utilization
      # Roll is less accurate near standstill, so reduce its effect at low speed
      roll_compensation = live_parameters.roll * ACCELERATION_DUE_TO_GRAVITY * np.interp(car_state.vEgo, [5, 15], [0.0, 1.0])
      lateral_acceleration = actual_lateral_accel - roll_compensation
      max_lateral_acceleration = ui_state.CP.maxLateralAccel if ui_state.CP else DEFAULT_MAX_LAT_ACCEL

      if not car_control.latActive:
        self._torque_filter.update(0.0)
      else:
        self._torque_filter.update(np.clip((lateral_acceleration + accel_diff) / max_lateral_acceleration, -1, 1))
    else:
      self._torque_filter.update(-ui_state.sm['carOutput'].actuatorsOutput.torque)

  def _render_compact(self, rect: rl.Rectangle) -> None:
    """Reference-HUD steering-angle scale for the integrated bottom dock.

    This compact style shows real steering angle (not the normalized torque
    utilization of the original large gray arc): a shallow gray arc band with
    lit ticks and 5/15/45 degree labels, a white zero marker, a green actual
    angle arc, a diamond target-angle marker and the two large live readouts.
    The original filtered torque/alpha state is still updated by the caller.
    """
    sm = ui_state.sm
    try:
      actual = float(sm['carState'].steeringAngleDeg)
    except Exception:
      actual = 0.0

    target = None
    try:
      if sm['carControl'].latActive:
        lcs = sm['controlsState'].lateralControlState
        kind = lcs.which()
        if kind == 'angleState':
          target = float(lcs.angleState.steeringAngleDeg)
        elif kind == 'pidState':
          target = float(lcs.pidState.steeringAngleDesiredDeg)
    except Exception:
      target = None

    cx = rect.x + rect.width / 2 + 8
    radius = min(610.0, rect.width * 0.283)
    base_h = min(float(rect.height), 1020.0)
    peak_y = rect.y + base_h - 122.0
    center_y = peak_y + radius
    max_angle = math.radians(35.0)
    sin_max = math.sin(max_angle)

    def at(theta):
      return (cx + radius * math.sin(theta),
              center_y - radius * math.cos(theta))

    def angle_for_frac(frac):
      # Reference scale: small steering angles get a larger visual share of
      # the arc than a linear 0..45 deg protractor would give them.
      d = min(60.0, max(0.0, float(frac)))
      points = [(0.0, 0.0), (5.0, 0.39), (15.0, 0.65), (45.0, 0.92), (60.0, 1.0)]
      for (a0, f0), (a1, f1) in zip(points, points[1:]):
        if d <= a1:
          return f0 + (f1 - f0) * (d - a0) / (a1 - a0)
      return 1.0

    def theta_for_deg(value):
      frac = angle_for_frac(abs(float(value)))
      return math.asin(min(1.0, frac * sin_max)), frac

    def seg(p0, p1, thick, color):
      rl.draw_line_ex(rl.Vector2(p0[0], p0[1]), rl.Vector2(p1[0], p1[1]), thick, color)

    # Wide gray/teal arc band (dark outline -> body -> thin top highlight).
    n_band = 48
    for i in range(n_band):
      a0 = -max_angle + 2.0 * max_angle * i / n_band
      a1 = -max_angle + 2.0 * max_angle * (i + 1) / n_band
      seg(at(a0), at(a1), 22.0, rl.Color(13, 28, 35, 235))
      seg(at(a0), at(a1), 15.0, rl.Color(68, 91, 99, 242))
      seg(at(a0), at(a1), 2.4, rl.Color(111, 140, 145, 160))

    # Dense white/gray radial ticks on the outside of the band. Major ticks
    # line up with the reference scale at 0, +-5, +-15 and +-45 degrees.
    for i in range(-36, 37):
      f = i / 36.0
      theta = math.asin(max(-1.0, min(1.0, f * sin_max)))
      major = f == 0.0 or any(abs(abs(f) - v) < 0.014 for v in (0.39, 0.65, 0.92))
      r0 = radius + 8.0
      r1 = r0 + (17.0 if major else 6.0)
      p0 = (cx + r0 * math.sin(theta), center_y - r0 * math.cos(theta))
      p1 = (cx + r1 * math.sin(theta), center_y - r1 * math.cos(theta))
      color = rl.Color(215, 229, 229, 235) if major else rl.Color(174, 195, 199, 205)
      rl.draw_line_ex(rl.Vector2(p0[0], p0[1]), rl.Vector2(p1[0], p1[1]),
                      2.4 if major else 1.9, color)

    # Scale labels sit above the tick marks, following the arc.
    for sign in (-1.0, 1.0):
      for frac, label in ((0.39, "5°"), (0.65, "15°"), (0.92, "45°")):
        theta = math.asin(min(1.0, frac * sin_max))
        label_size = 19
        tw = measure_text_cached(self._compact_font, label, label_size).x
        tick_tip_y = center_y - (radius + 25.0) * math.cos(theta)
        rl.draw_text_ex(self._compact_font, label,
                        rl.Vector2(cx + sign * frac * radius * sin_max - tw / 2,
                                   tick_tip_y - 8.0 - label_size * 1.12),
                        label_size, 0, rl.Color(200, 220, 223, 240))

    # Bright white zero marker.
    rl.draw_line_ex(rl.Vector2(cx, peak_y - 35), rl.Vector2(cx, peak_y + 31), 8,
                    rl.Color(198, 234, 230, 58))
    rl.draw_line_ex(rl.Vector2(cx, peak_y - 33), rl.Vector2(cx, peak_y + 28), 3.2,
                    rl.Color(242, 250, 247, 255))

    # Green actual-angle arc from zero to the current steering angle.
    actual_mag, actual_frac = theta_for_deg(actual)
    if abs(actual) > 0.04:
      # openpilot: negative angle = right. Our arc has positive theta to the
      # right, so the visual sign is the opposite of the steering-angle sign.
      actual_tw = -actual_mag if actual > 0 else actual_mag
      n_fill = max(3, int(actual_frac * 30.0))
      for i in range(n_fill):
        a0 = actual_tw * i / n_fill
        a1 = actual_tw * (i + 1) / n_fill
        seg(at(a0), at(a1), 20.0, rl.Color(47, 238, 164, 62))
        seg(at(a0), at(a1), 11.0, rl.Color(57, 245, 174, 120))
        seg(at(a0), at(a1), 4.6, rl.Color(82, 255, 197, 255))

      # Bright cap on the actual-angle end of the green arc.
      ep = at(actual_tw)
      rl.draw_circle(int(round(ep[0])), int(round(ep[1])), 7, rl.Color(72, 255, 193, 240))

    # Target-angle diamond (hollow, like the reference HUD).
    if target is not None:
      target_mag, _ = theta_for_deg(target)
      target_theta = -target_mag if target > 0 else target_mag
      tx, ty = at(target_theta)
      ty += 8.0
      rr = 10.0
      pts = [(tx, ty - rr), (tx + rr, ty), (tx, ty + rr), (tx - rr, ty)]
      for p0, p1 in zip(pts, pts[1:] + pts[:1]):
        rl.draw_line_ex(rl.Vector2(p0[0], p0[1]), rl.Vector2(p1[0], p1[1]), 2.8,
                        rl.Color(244, 249, 245, 255))

    # Large two-column readout below the scale:
    #   | 实角  右 7.3°    |   ◇ 目标  右 5.8°
    def direction(value):
      if abs(value) < 0.05:
        return ""
      # openpilot steeringAngleDeg: negative = right, positive = left.
      return "右" if value < 0 else "左"

    def value_text(value):
      if value is None:
        return "-"
      word = direction(value)
      return (word + " " if word else "") + f"{abs(value):.1f}°"

    actual_text = value_text(actual)
    target_text = value_text(target)
    value_size = 34
    label_size = 22
    row_y = peak_y + 4.0
    label_y = row_y + 5.0
    label_actual = "实角"
    label_target = "目标"
    la = measure_text_cached(self._compact_font, label_actual, label_size).x
    lt = measure_text_cached(self._compact_font, label_target, label_size).x
    marker_w, dia_w, gap1, gap2, div_gap = 5.0, 15.0, 10.0, 10.0, 16.0
    # Put the actual and target blocks in the empty spaces to the left/right
    # of the arc (as annotated by the user), so the dial can reach the bottom.
    while True:
      va = measure_text_cached(self._compact_font, actual_text, value_size).x
      vt = measure_text_cached(self._compact_font, target_text, value_size).x
      left_w = marker_w + gap1 + la + gap2 + va
      right_w = dia_w + gap1 + lt + gap2 + vt
      if (left_w <= 248.0 and right_w <= 248.0) or value_size <= 26:
        break
      value_size -= 2
      label_y = row_y + (value_size - label_size) * 0.4
    xx = cx - 470.0 - left_w / 2.0

    # left: green vertical tick + 实角 + large actual angle
    rl.draw_rectangle_rounded(rl.Rectangle(xx, row_y + 5, marker_w, value_size - 2), 0.5, 4,
                              rl.Color(78, 255, 186, 255))
    xx += marker_w + gap1
    rl.draw_text_ex(self._compact_font, label_actual, rl.Vector2(xx, label_y), label_size, 0,
                    rl.Color(186, 205, 204, 245))
    xx += la + gap2
    rl.draw_text_ex(self._compact_font, actual_text, rl.Vector2(xx, row_y), value_size, 0,
                    rl.Color(244, 248, 242, 255))
    # right: hollow diamond + 目标 + large target angle
    xx = cx + 470.0 - right_w / 2.0
    dcx, dcy = xx + dia_w / 2, row_y + value_size / 2 + 1
    dr = 7.0
    dpts = [(dcx, dcy - dr), (dcx + dr, dcy), (dcx, dcy + dr), (dcx - dr, dcy)]
    for p0, p1 in zip(dpts, dpts[1:] + dpts[:1]):
      rl.draw_line_ex(rl.Vector2(p0[0], p0[1]), rl.Vector2(p1[0], p1[1]), 1.8,
                      rl.Color(185, 229, 218, 245))
    xx += dia_w + gap1
    rl.draw_text_ex(self._compact_font, label_target, rl.Vector2(xx, label_y), label_size, 0,
                    rl.Color(186, 205, 204, 245))
    xx += lt + gap2
    rl.draw_text_ex(self._compact_font, target_text, rl.Vector2(xx, row_y), value_size, 0,
                    rl.Color(244, 248, 242, 255))

  def _render(self, rect: rl.Rectangle) -> None:
    if self._compact:
      if not self._demo:
        self._torque_line_alpha_filter.update(ui_state.status not in (UIStatus.DISENGAGED, UIStatus.LONG_ONLY))
      else:
        self._torque_line_alpha_filter.update(1.0)
      self._render_compact(rect)
      return

    # adjust y pos with torque
    torque_line_offset = np.interp(abs(self._torque_filter.x), [0.5, 1], [22 * self._scale, 26 * self._scale])
    torque_line_height = np.interp(abs(self._torque_filter.x), [0.5, 1], [14 * self._scale, 56 * self._scale])

    # animate alpha and angle span
    if not self._demo:
      self._torque_line_alpha_filter.update(ui_state.status not in (UIStatus.DISENGAGED, UIStatus.LONG_ONLY))
    else:
      self._torque_line_alpha_filter.update(1.0)

    torque_line_bg_alpha = np.interp(abs(self._torque_filter.x), [0.5, 1.0], [0.25, 0.5])
    torque_line_bg_color = rl.Color(255, 255, 255, int(255 * torque_line_bg_alpha * self._torque_line_alpha_filter.x))
    if ui_state.status not in (UIStatus.ENGAGED, UIStatus.LAT_ONLY) and not self._demo:
      torque_line_bg_color = rl.Color(255, 255, 255, int(255 * 0.15 * self._torque_line_alpha_filter.x))

    # draw curved line polygon torque bar
    torque_line_radius = 1200 * self._scale
    top_angle = -90
    torque_bg_angle_span = self._torque_line_alpha_filter.x * TORQUE_ANGLE_SPAN
    torque_start_angle = top_angle - torque_bg_angle_span / 2
    torque_end_angle = top_angle + torque_bg_angle_span / 2
    # centerline radius & center (you already have these values)
    mid_r = torque_line_radius + torque_line_height / 2

    cx = rect.x + rect.width / 2 + 8  # offset 8px to right of camera feed
    cy = rect.y + rect.height + torque_line_radius - torque_line_offset
    offset = np.array([cx, cy], dtype=np.float32)

    # draw bg torque indicator line
    bg_pts = arc_bar_pts(mid_r, torque_line_height, torque_start_angle, torque_end_angle, cap_radius=7 * self._scale) + offset
    draw_polygon(rect, bg_pts, color=torque_line_bg_color)

    # draw torque indicator line
    a0s = top_angle
    a1s = a0s + torque_bg_angle_span / 2 * self._torque_filter.x
    sl_pts = arc_bar_pts(mid_r, torque_line_height, a0s, a1s, cap_radius=7 * self._scale) + offset

    # draw beautiful gradient from center to 65% of the bg torque bar width
    start_grad_pt = cx / rect.width
    if self._torque_filter.x < 0:
      end_grad_pt = (cx * (1 - 0.65) + (min(bg_pts[:, 0]) * 0.65)) / rect.width
    else:
      end_grad_pt = (cx * (1 - 0.65) + (max(bg_pts[:, 0]) * 0.65)) / rect.width

    # fade to orange as we approach max torque
    start_color = blend_colors(
      rl.Color(255, 255, 255, int(255 * 0.9 * self._torque_line_alpha_filter.x)),
      rl.Color(255, 200, 0, int(255 * self._torque_line_alpha_filter.x)),  # yellow
      max(0, abs(self._torque_filter.x) - 0.75) * 4,
    )
    end_color = blend_colors(
      rl.Color(255, 255, 255, int(255 * 0.9 * self._torque_line_alpha_filter.x)),
      rl.Color(255, 115, 0, int(255 * self._torque_line_alpha_filter.x)),  # orange
      max(0, abs(self._torque_filter.x) - 0.75) * 4,
    )

    if ui_state.status not in (UIStatus.ENGAGED, UIStatus.LAT_ONLY) and not self._demo:
      start_color = end_color = rl.Color(255, 255, 255, int(255 * 0.35 * self._torque_line_alpha_filter.x))

    gradient = Gradient(
      start=(start_grad_pt, 0),
      end=(end_grad_pt, 0),
      colors=[
        start_color,
        end_color,
      ],
      stops=[0.0, 1.0],
    )

    draw_polygon(rect, sl_pts, gradient=gradient)

    # draw center torque bar dot
    if abs(self._torque_filter.x) < 0.5:
      dot_y = self._rect.y + self._rect.height - torque_line_offset - torque_line_height / 2
      rl.draw_circle(int(cx), int(dot_y), (10 // 2 * self._scale),
                     rl.Color(182, 182, 182, int(255 * 0.9 * self._torque_line_alpha_filter.x)))
