import os
import json
import tempfile
import unittest
from pathlib import Path
from lumina_saver.config import ConfigManager, DEFAULT_CONFIG

class TestConfigManager(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_home = os.environ.get("HOME")
        os.environ["HOME"] = self.temp_dir.name

    def tearDown(self):
        if self.original_home is not None:
            os.environ["HOME"] = self.original_home
        self.temp_dir.cleanup()

    def test_default_config_created(self):
        cfg = ConfigManager()
        self.assertEqual(cfg.get("window_mode"), "fullscreen")
        self.assertEqual(cfg.get("image_duration"), 6.0)
        self.assertEqual(cfg.image_duration, 6.0)
        self.assertEqual(cfg.transition_type, "fade_to_black")
        self.assertEqual(cfg.overlay_mode, "full")
        self.assertEqual(cfg.get("hud_style"), "white_shadow")
        self.assertEqual(cfg.get("ui_theme"), "dark")
        self.assertEqual(cfg.get("image_fit_mode"), "contain")
        self.assertFalse(cfg.get("idle_tv_mode"))
        self.assertTrue(len(cfg.media_directories) > 0)

    def test_save_and_reload(self):
        cfg = ConfigManager()
        cfg.set("image_duration", 12.5)
        cfg.set("window_mode", "windowed")
        cfg.set("media_directories", ["/custom/photos"])

        # Reload from disk
        cfg2 = ConfigManager()
        self.assertEqual(cfg2.get("image_duration"), 12.5)
        self.assertEqual(cfg2.get("window_mode"), "windowed")
        self.assertEqual(cfg2.media_directories, ["/custom/photos"])

    def test_update_many_atomic(self):
        cfg = ConfigManager()
        ok = cfg.update_many({
            "ui_theme": "light",
            "hud_style": "frosted_dark",
            "idle_tv_mode": True,
            "transition_duration_ms": 1800,
        })
        self.assertTrue(ok)
        cfg2 = ConfigManager()
        self.assertEqual(cfg2.get("ui_theme"), "light")
        self.assertEqual(cfg2.get("hud_style"), "frosted_dark")
        self.assertTrue(cfg2.get("idle_tv_mode"))
        self.assertEqual(cfg2.get("transition_duration_ms"), 1800)

    def test_corrupt_config_fallback(self):
        config_file = Path(self.temp_dir.name) / ".lumina_saver" / "config.json"
        config_file.parent.mkdir(parents=True, exist_ok=True)
        with open(config_file, "w") as f:
            f.write("{invalid_json: true")

        cfg = ConfigManager()
        self.assertEqual(cfg.get("window_mode"), "fullscreen")

if __name__ == "__main__":
    unittest.main()
