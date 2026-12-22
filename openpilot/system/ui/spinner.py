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
  PROGRESS_BAR_HEIGHT = 22
  TEXTURE_SIZE = 360
  WRAPPED_SPACING = 50
  CENTERED_SPACING = 150
else:
  PROGRESS_BAR_WIDTH = 268
  PROGRESS_BAR_HEIGHT = 10
  TEXTURE_SIZE = 140
  WRAPPED_SPACING = 10
  CENTERED_SPACING = 20
DEGREES_PER_SECOND = 360.0  # one full rotation per second
MARGIN_H = 100
FONT_SIZE = 96
LINE_HEIGHT = 104
DARKGRAY = (55, 55, 55, 255)


def clamp(value, min_value, max_value):
  return max(min(value, max_value), min_value)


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

    # Draw rotating spinner and static comma logo
    rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),
                        rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),
                        spinner_origin, self._rotation, rl.WHITE)
    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)

    # Display the progress bar or text based on user input
    if self._progress is not None:
      if gui_app.big_ui():
        self._draw_neon_progress(center, y_pos)
      else:
        bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)
        rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)

        bar.width *= self._progress / 100.0
        rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)
    elif self._wrapped_lines:
      for i, line in enumerate(self._wrapped_lines):
        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)
        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),
                        FONT_SIZE, 0.0, rl.WHITE)

  def _draw_neon_progress(self, center: rl.Vector2, y_pos: float):
    """Neon gradient progress bar for the big UI."""
    width = PROGRESS_BAR_WIDTH
    height = PROGRESS_BAR_HEIGHT
    x = center.x - width / 2.0
    y = y_pos
    progress = self._progress or 0

    # Dark rounded track with a thin cyan rim.
    rl.draw_rectangle_rounded(rl.Rectangle(x, y, width, height), 1.0, 16, rl.Color(16, 39, 55, 235))
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(x, y, width, height), 1.0, 16, 2.0,
                                        rl.Color(44, 146, 180, 120))
    # HUD tick marks above the track.
    for i in range(5):
      tx = x + width * i / 4.0
      active = width * i / 4.0 <= width * progress / 100.0
      col = rl.Color(86, 225, 247, 135) if active else rl.Color(40, 110, 132, 55)
      rl.draw_line_ex(rl.Vector2(tx, y - 8), rl.Vector2(tx, y - 2), 2.0, col)

    if progress <= 0:
      return
    fill_w = max(float(height), width * progress / 100.0)
    half = height / 2.0
    pulse = 0.5 + 0.5 * math.sin(self._anim_time * 3.2)

    # Soft neon bloom behind the completed part (breathing).
    rl.draw_rectangle_rounded(rl.Rectangle(x, y - 8, fill_w, height + 16), 1.0, 12,
                              rl.Color(20, 205, 255, int(20 + 10 * pulse)))
    rl.draw_rectangle_rounded(rl.Rectangle(x, y - 4, fill_w, height + 8), 1.0, 12,
                              rl.Color(35, 220, 255, int(32 + 14 * pulse)))

    # Pill-shaped gradient fill: blue -> cyan -> ice white, with round caps.
    c_start = rl.Color(31, 139, 255, 255)
    c_mid = rl.Color(67, 238, 255, 255)
    c_end = rl.Color(225, 255, 255, 255)
    left_center = x + half
    right_center = x + fill_w - half
    body_w = max(0.0, fill_w - height)
    if body_w > 1.0:
      split = body_w * 0.55
      rl.draw_rectangle_gradient_h(int(left_center), int(y), int(split), int(height), c_start, c_mid)
      rl.draw_rectangle_gradient_h(int(left_center + split), int(y), int(body_w - split), int(height), c_mid, c_end)
      rl.draw_circle(rl.Vector2(left_center, y + half), half, c_start)
      rl.draw_circle(rl.Vector2(right_center, y + half), half, c_end)
    else:
      rl.draw_circle(rl.Vector2(x + fill_w / 2.0, y + half), fill_w / 2.0, c_start)

    # Bright glowing head at the progress edge.
    head_x = x + fill_w - half
    head_pulse = 0.85 + 0.15 * math.sin(self._anim_time * 3.6)
    rl.draw_circle(rl.Vector2(head_x, y + half), 30.0, rl.Color(30, 215, 255, int(24 * head_pulse)))
    rl.draw_circle(rl.Vector2(head_x, y + half), 18.0, rl.Color(90, 245, 255, int(72 * head_pulse)))
    rl.draw_circle(rl.Vector2(head_x, y + half), 5.0, rl.Color(240, 255, 255, 255))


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
