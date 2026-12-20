import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

from lumina_saver.config import ConfigManager
from lumina_saver.idle_tv import IdleTvPanelState
from lumina_saver.settings_dialog import SettingsDialog
from lumina_saver.transitions import FadeCurtainWidget, TransitionManager
from lumina_saver.ui_overlay import HUD_STYLES, UIOverlay


class TestSettingsAndHud(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_home = os.environ.get("HOME")
        os.environ["HOME"] = self.temp_dir.name
        self.config = ConfigManager()

    def tearDown(self):
        if self.original_home is not None:
            os.environ["HOME"] = self.original_home
        self.temp_dir.cleanup()

    def test_settings_dialog_tabs_theme_search_and_save(self):
        dlg = SettingsDialog(self.config)
        self.assertEqual(len(dlg.tab_titles), 8)

        # Switch theme & scale live
        idx_light = dlg.combo_theme.findData("light")
        dlg.combo_theme.setCurrentIndex(idx_light)
        self.assertIn("#f3f5f8", dlg.styleSheet())

        idx_scale = dlg.combo_ui_scale.findData(150)
        dlg.combo_ui_scale.setCurrentIndex(idx_scale)
        self.assertIn("20px", dlg.styleSheet())

        # Search filtering & restore
        dlg.search_input.setText("weather")
        self.assertEqual(dlg.stack.currentIndex(), dlg._search_page_index)
        dlg.search_input.setText("idle")
        self.assertEqual(dlg.stack.currentIndex(), dlg._search_page_index)
        dlg.search_input.setText("")
        self.assertEqual(dlg.stack.currentIndex(), dlg._current_tab)

        # Toggle Idle TV & HUD style and save explicitly
        dlg.chk_idle_tv.setChecked(True)
        idx_hud = dlg.combo_hud_style.findData("frosted_dark")
        dlg.combo_hud_style.setCurrentIndex(idx_hud)
        self.assertTrue(dlg.save_now())

        reloaded = ConfigManager()
        self.assertEqual(reloaded.get("ui_theme"), "light")
        self.assertEqual(reloaded.get("ui_scale_percent"), 150)
        self.assertTrue(reloaded.get("idle_tv_mode"))
        self.assertEqual(reloaded.get("hud_style"), "frosted_dark")
        dlg.reject()

    def test_overlay_hud_styles_toggles_and_clock(self):
        overlay = UIOverlay()
        for style in HUD_STYLES:
            overlay.apply_hud_style(style)
            self.assertEqual(overlay.hud_style, style)

        self.assertFalse(overlay.toggle_filename())
        self.assertTrue(overlay.toggle_filename())
        self.assertFalse(overlay.toggle_metadata())
        self.assertTrue(overlay.toggle_metadata())

        self.assertEqual(overlay.cycle_clock_mode(), "current")
        self.assertEqual(overlay.cycle_clock_mode(), "elapsed")
        self.assertEqual(overlay.cycle_clock_mode(), "none")

        # Idle TV corner rendering produces non-empty pixels
        state = IdleTvPanelState(
            visible=True,
            time_text="8:45 PM",
            date_text="Saturday, December 19",
            weather_text="42°F  ·  Partly cloudy",
            weather_icon="partly_cloudy",
            is_day=False,
            align_right=True,
            scrim=True,
        )
        overlay.set_idle_tv_state(state)
        pm = overlay.render_idle_tv_pixmap(QSize(1280, 720))
        self.assertFalse(pm.isNull())
        self.assertEqual(pm.size(), QSize(1280, 720))

        img = pm.toImage()
        # Bottom-right corner pixel should have scrim alpha > 0
        self.assertGreater(img.pixelColor(1260, 700).alpha(), 0)
        # Top-left corner pixel should remain completely transparent
        self.assertEqual(img.pixelColor(10, 10).alpha(), 0)

    def test_fade_curtain_widget_and_transition(self):
        curtain = FadeCurtainWidget(bg_color="#102030")
        curtain.resize(320, 240)
        self.assertTrue(curtain.isHidden())
        curtain.set_curtain_opacity(0.5)
        self.assertFalse(curtain.isHidden())
        self.assertAlmostEqual(curtain.get_curtain_opacity(), 0.5, places=3)
        curtain.set_curtain_opacity(0.0)
        self.assertTrue(curtain.isHidden())

        swapped = []
        group = TransitionManager.apply_fade_to_black(
            curtain,
            swap_callback=lambda: swapped.append(True),
            duration_ms=200,
        )
        self.assertIsNotNone(group)
        curtain.cancel_transition()


if __name__ == "__main__":
    unittest.main()
