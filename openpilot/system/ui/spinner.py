#!/usr/bin/env python3
import pyray as rl
import math
import select
import sys

from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.text import wrap_text
from openpilot.system.ui.widgets import Widget

# Constants
if gui_app.big_ui():
  PROGRESS_BAR_WIDTH = 1000
  PROGRESS_BAR_HEIGHT = 20
  TEXTURE_SIZE = 360
  WRAPPED_SPACING = 50
  CENTERED_SPACING = 150
  PROGRESS_RING_RADIUS = 188.0
  PROGRESS_RING_THICKNESS = 18.0
  PROGRESS_TICK_INNER = 202.0
  PROGRESS_TICK_OUTER = 212.0
  PROGRESS_PERCENT_SIZE = 50
  PROGRESS_LABEL_SIZE = 18
else:
  PROGRESS_BAR_WIDTH = 268
  PROGRESS_BAR_HEIGHT = 10
  TEXTURE_SIZE = 140
  WRAPPED_SPACING = 10
  CENTERED_SPACING = 20
  PROGRESS_RING_RADIUS = 0.0
  PROGRESS_RING_THICKNESS = 0.0
  PROGRESS_TICK_INNER = 0.0
  PROGRESS_TICK_OUTER = 0.0
  PROGRESS_PERCENT_SIZE = 0
  PROGRESS_LABEL_SIZE = 0
DEGREES_PER_SECOND = 360.0  # one full rotation per second
MARGIN_H = 100
FONT_SIZE = 96
LINE_HEIGHT = 104
DARKGRAY = (55, 55, 55, 255)


def clamp(value, min_value, max_value):
  return max(min(value, max_value), min_value)


def _ring_color(t: float):
  """Blue -> cyan -> ice-white along the completed part of the energy ring."""
  if t < 0.55:
    k = t / 0.55
    return rl.Color(int(26 + (48 - 26) * k), int(113 + (233 - 113) * k), 255, 255)
  k = (t - 0.55) / 0.45
  return rl.Color(int(48 + (232 - 48) * k), int(233 + (255 - 233) * k), 255, 255)


class Spinner(Widget):
  def __init__(self):
    super().__init__()
    self._comma_texture = gui_app.texture("../../sunnypilot/selfdrive/assets/images/spinner_sunnypilot.png", TEXTURE_SIZE, TEXTURE_SIZE)
    self._spinner_texture = gui_app.texture("images/spinner_track.png", TEXTURE_SIZE, TEXTURE_SIZE, alpha_premultiply=True)
    self._rotation = 0.0
    self._anim_time = 0.0
    self._progress: int | None = None
    self._wrapped_lines: list[str] = []

  def set_text(self, text: str) -> None:
    if text.isdigit():
      self._progress = clamp(int(text), 0, 100)
      self._wrapped_lines = []
    else:
      self._progress = None
      self._wrapped_lines = wrap_text(text, FONT_SIZE, gui_app.width - MARGIN_H)

  def _render(self, rect: rl.Rectangle):
    if self._wrapped_lines:
      # Calculate total height required for spinner and text
      spacing = WRAPPED_SPACING
      total_height = TEXTURE_SIZE + spacing + len(self._wrapped_lines) * LINE_HEIGHT
      center_y = (rect.height - total_height) / 2.0 + TEXTURE_SIZE / 2.0
    else:
      # Center spinner vertically
      spacing = CENTERED_SPACING
      center_y = rect.height / 2.0
    y_pos = center_y + TEXTURE_SIZE / 2.0 + spacing

    center = rl.Vector2(rect.width / 2.0, center_y)
    spinner_origin = rl.Vector2(TEXTURE_SIZE / 2.0, TEXTURE_SIZE / 2.0)
    comma_position = rl.Vector2(center.x - TEXTURE_SIZE / 2.0, center.y - TEXTURE_SIZE / 2.0)

    delta_time = rl.get_frame_time()
    self._rotation = (self._rotation + DEGREES_PER_SECOND * delta_time) % 360.0
    self._anim_time += delta_time

    # Numeric boot progress on the big UI becomes a circular energy gauge.
    # Text-only loading screens keep the original rotating spinner ring.
    if self._progress is not None and gui_app.big_ui():
      self._draw_ring_progress(center)
    else:
      rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),
                          rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),
                          spinner_origin, self._rotation, rl.WHITE)
    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)

    # Small UI keeps the original straight bar; text/loading stays unchanged.
    if self._progress is not None and not gui_app.big_ui():
      bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)
      rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)

      bar.width *= self._progress / 100.0
      rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)
    elif self._wrapped_lines:
      for i, line in enumerate(self._wrapped_lines):
        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)
        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),
                        FONT_SIZE, 0.0, rl.WHITE)

  def _draw_ring_progress(self, center: rl.Vector2):
    """SunnyPilot-style HUD energy ring drawn around the SR + HaiT logo."""
    progress = self._progress or 0
    radius = PROGRESS_RING_RADIUS
    thickness = PROGRESS_RING_THICKNESS
    inner = radius - thickness / 2.0
    outer = radius + thickness / 2.0
    pulse = 0.5 + 0.5 * math.sin(self._anim_time * 3.2)

    # Dark glass track, thin cyan rim, then HUD tick marks.
    rl.draw_ring(center, inner - thickness / 2.0, outer + thickness / 2.0, 0, 360, 96, rl.Color(10, 30, 44, 235))
    rl.draw_ring(center, outer - 1.0, outer + 1.5, 0, 360, 96, rl.Color(30, 104, 130, 120))
    for i in range(72):
      angle = math.radians(-90.0 + i * 5.0)
      major = i % 6 == 0
      r1 = PROGRESS_TICK_INNER
      r2 = PROGRESS_TICK_OUTER + (3.0 if major else 0.0)
      completed = i / 72.0 <= progress / 100.0
      col = rl.Color(72, 216, 240, 65) if completed else rl.Color(40, 110, 132, 45)
      rl.draw_line_ex(
          rl.Vector2(center.x + math.cos(angle) * r1, center.y + math.sin(angle) * r1),
          rl.Vector2(center.x + math.cos(angle) * r2, center.y + math.sin(angle) * r2),
          2.0, col)

    if progress > 0:
      sweep = 360.0 * progress / 100.0
      start = -90.0
      # Soft outer glow (breathing), then the gradient arc.
      rl.draw_ring(center, inner - 15.0, outer + 15.0, start, start + sweep, 64,
                   rl.Color(20, 205, 255, int(18 + 12 * pulse)))
      rl.draw_ring(center, inner - 7.0, outer + 7.0, start, start + sweep, 64,
                   rl.Color(55, 230, 255, int(34 + 18 * pulse)))
      pieces = max(1, int(round(sweep / 4.0)))
      for i in range(pieces):
        t0 = i / pieces
        t1 = (i + 1) / pieces
        rl.draw_ring(center, inner, outer, start + sweep * t0, start + sweep * t1 + 0.2,
                     8, _ring_color((t0 + t1) * 0.5))

      # Round caps: cyan at the start, glowing ice-white at the live head.
      start_angle = math.radians(start)
      rl.draw_circle(rl.Vector2(center.x + math.cos(start_angle) * radius,
                                center.y + math.sin(start_angle) * radius),
                     thickness * 0.58, rl.Color(72, 220, 255, 255))
      head_angle = math.radians(start + sweep)
      hx = center.x + math.cos(head_angle) * radius
      hy = center.y + math.sin(head_angle) * radius
      head_pulse = 0.85 + 0.15 * math.sin(self._anim_time * 3.6)
      rl.draw_circle(rl.Vector2(hx, hy), 30.0, rl.Color(30, 215, 255, int(24 * head_pulse)))
      rl.draw_circle(rl.Vector2(hx, hy), 18.0, rl.Color(90, 245, 255, int(72 * head_pulse)))
      rl.draw_circle(rl.Vector2(hx, hy), thickness * 0.58, rl.Color(225, 255, 255, 255))

    # Percentage and tiny HUD label under the ring.
    pct = f"{progress}%"
    pct_size = measure_text_cached(gui_app.font(), pct, PROGRESS_PERCENT_SIZE)
    pct_y = center.y + radius + 42.0
    rl.draw_text_ex(gui_app.font(), pct,
                    rl.Vector2(center.x - pct_size.x / 2.0, pct_y),
                    PROGRESS_PERCENT_SIZE, 0.0, rl.Color(108, 244, 255, 255))
    label = "L O A D I N G"
    label_size = measure_text_cached(gui_app.font(), label, PROGRESS_LABEL_SIZE)
    rl.draw_text_ex(gui_app.font(), label,
                    rl.Vector2(center.x - label_size.x / 2.0, pct_y + 58.0),
                    PROGRESS_LABEL_SIZE, 0.0, rl.Color(76, 190, 218, 190))


def _read_stdin():
  """Non-blocking read of available lines from stdin."""
  lines = []
  while True:
    rlist, _, _ = select.select([sys.stdin], [], [], 0.0)
    if not rlist:
      break
    line = sys.stdin.readline().strip()
    if line == "":
      break
    lines.append(line)
  return lines


def main():
  gui_app.init_window("Spinner")
  spinner = Spinner()
  for _ in gui_app.render():
    text_list = _read_stdin()
    if text_list:
      spinner.set_text(text_list[-1])

    spinner.render(rl.Rectangle(0, 0, gui_app.width, gui_app.height))


if __name__ == "__main__":
  main()
