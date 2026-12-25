import pyray as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.lib.wrap_text import wrap_text
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.label import gui_label


class PrimeWidget(Widget):
  """SRNav product introduction card."""

  PRIME_BG_COLOR = rl.Color(51, 51, 51, 255)

  def _render(self, rect):
    self._render_sr_intro(rect)

  def _render_sr_intro(self, rect: rl.Rectangle):
    """Renders the SRNav introduction and features card for every user."""

    rl.draw_rectangle_rounded(rect, 0.025, 10, self.PRIME_BG_COLOR)

    # Layout
    x, y = rect.x + 80, rect.y + 90
    w = rect.width - 160

    # Title
    gui_label(rl.Rectangle(x, y, w, 90), "SRNav 智能驾驶", 75, font_weight=FontWeight.BOLD)

    # Description with wrapping
    desc_y = y + 140
    font = gui_app.font(FontWeight.NORMAL)
    description = "SRNav 车机导航与驾驶辅助系统，集成 AR 实景导航、360° 环视感知与 ADAS 安全预警，让驾驶更清楚、更安心。"
    wrapped_text = "\n".join(wrap_text(font, description, 56, int(w)))
    text_size = measure_text_cached(font, wrapped_text, 56)
    rl.draw_text_ex(font, wrapped_text, rl.Vector2(x, desc_y), 56, 0, rl.WHITE)

    # Features section
    features_y = desc_y + text_size.y + 50
    gui_label(rl.Rectangle(x, features_y, w, 50), "SR 主要功能：", 41, font_weight=FontWeight.BOLD)

    # Feature list
    features = ["AR 实景导航", "360° 环视感知", "ADAS 安全预警", "车道保持 · ACC 状态"]
    for i, feature in enumerate(features):
      item_y = features_y + 80 + i * 65
      gui_label(rl.Rectangle(x, item_y, 100, 60), "✓", 50, color=rl.Color(70, 91, 234, 255))
      gui_label(rl.Rectangle(x + 60, item_y, w - 60, 60), feature, 50)
