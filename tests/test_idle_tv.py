import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from PIL import Image

from lumina_saver.idle_tv import (
    HIDDEN_PANEL_STATE,
    IdleTvBackdropComposer,
    IdleTvLayoutPlanner,
    IdleTvWeatherService,
    OpenMeteoClient,
    build_idle_tv_panel_state,
    format_idle_tv_time,
)


class DummyConfig:
    def __init__(self, initial=None):
        self.data = dict(initial or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def update_many(self, updates):
        self.data.update(updates)
        return True


class TestIdleTvLayoutPlanner(unittest.TestCase):

    def test_crop_loss_and_smart_plan(self):
        # 16:9 on 16:9 -> 0% crop -> cover
        self.assertAlmostEqual(IdleTvLayoutPlanner.crop_loss(1920, 1080, 3840, 2160), 0.0, places=4)
        self.assertEqual(IdleTvLayoutPlanner.plan("smart", 1920, 1080, 3840, 2160, False), "cover")

        # 3:2 on 16:9 -> ~15.6% crop -> cover
        self.assertLessEqual(IdleTvLayoutPlanner.crop_loss(6000, 4000, 1920, 1080), 0.20)
        self.assertEqual(IdleTvLayoutPlanner.plan("smart", 6000, 4000, 1920, 1080, False), "cover")

        # 4:3 on 16:9 -> 25% crop -> contain_with_backdrop
        self.assertGreater(IdleTvLayoutPlanner.crop_loss(4000, 3000, 1920, 1080), 0.20)
        self.assertEqual(IdleTvLayoutPlanner.plan("smart", 4000, 3000, 1920, 1080, False), "contain_with_backdrop")

        # Portrait on 16:9 -> backdrop for image, plain contain for video
        self.assertEqual(IdleTvLayoutPlanner.plan("smart", 1080, 1920, 1920, 1080, False), "contain_with_backdrop")
        self.assertEqual(IdleTvLayoutPlanner.plan("smart", 1080, 1920, 1920, 1080, True), "contain")

        # Explicit modes
        self.assertEqual(IdleTvLayoutPlanner.plan("blur", 1920, 1080, 1920, 1080, False), "contain_with_backdrop")
        self.assertEqual(IdleTvLayoutPlanner.plan("blur", 1920, 1080, 1920, 1080, True), "contain")
        self.assertEqual(IdleTvLayoutPlanner.plan("cover", 1080, 1920, 1920, 1080, False), "cover")
        self.assertEqual(IdleTvLayoutPlanner.plan("contain", 1920, 1080, 1920, 1080, False), "contain")


class TestIdleTvBackdropComposer(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.portrait_path = os.path.join(self.temp_dir.name, "portrait.jpg")
        img = Image.new("RGB", (600, 900), color=(40, 120, 220))
        img.save(self.portrait_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_compose_image_and_cover_crop(self):
        with Image.open(self.portrait_path) as img:
            ambient = IdleTvBackdropComposer.compose_image(img, 640, 360)
            self.assertEqual(ambient.size, (640, 360))
            self.assertEqual(ambient.mode, "RGB")

            # Edge pixel should be darkened backdrop, not pure black
            r, g, b = ambient.getpixel((10, 10))
            self.assertGreater(b, 40)
            self.assertLess(b, 200)

            # Cover crop fills exact target dimensions
            covered = IdleTvBackdropComposer.compose_for_layout(img, 640, 360, "cover")
            self.assertEqual(covered.size, (640, 360))

    def test_ensure_composite_disk_cache(self):
        cache_dir = os.path.join(self.temp_dir.name, "cache")
        p1 = IdleTvBackdropComposer.ensure_composite(self.portrait_path, 640, 360, cache_dir=cache_dir)
        self.assertTrue(os.path.exists(p1))
        p2 = IdleTvBackdropComposer.ensure_composite(self.portrait_path, 640, 360, cache_dir=cache_dir)
        self.assertEqual(p1, p2)
        with Image.open(p1) as out:
            self.assertEqual(out.size, (640, 360))


class TestOpenMeteoAndWeatherService(unittest.TestCase):

    def test_parsers_and_formatting(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
        snap = OpenMeteoClient.parse_current(
            json.dumps({"current": {"temperature_2m": 20.0, "weather_code": 2, "is_day": 1}}),
            now,
        )
        self.assertEqual(snap.temperature_c, 20.0)
        self.assertEqual(snap.weather_code, 2)
        self.assertTrue(snap.is_day)

        geo = OpenMeteoClient.parse_geocode(
            json.dumps({"results": [{"name": "Boston", "admin1": "Massachusetts", "country_code": "US", "latitude": 42.36, "longitude": -71.06}]})
        )
        self.assertEqual(geo.label, "Boston, Massachusetts, US")
        self.assertAlmostEqual(geo.latitude, 42.36, places=2)

        ip_geo = OpenMeteoClient.parse_ip_location(
            json.dumps({"success": True, "city": "Seattle", "region": "Washington", "country_code": "US", "latitude": 47.6, "longitude": -122.3})
        )
        self.assertEqual(ip_geo.label, "Seattle, Washington, US")
        self.assertIsNone(OpenMeteoClient.parse_ip_location(json.dumps({"success": False})))

        direct = OpenMeteoClient.try_parse_coordinates("42.36, -71.06")
        self.assertIsNotNone(direct)
        self.assertAlmostEqual(direct.latitude, 42.36, places=2)
        self.assertIsNone(OpenMeteoClient.try_parse_coordinates("999, 0"))

        self.assertEqual(OpenMeteoClient.describe(0), ("clear", "Clear"))
        self.assertEqual(OpenMeteoClient.describe(95), ("thunder", "Thunderstorm"))
        self.assertEqual(OpenMeteoClient.format_temperature(0.0, "f"), "32°F")
        self.assertEqual(OpenMeteoClient.format_temperature(20.0, "c"), "20°C")

    def test_weather_service_caching_and_expiry(self):
        calls = []
        clock = [datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)]

        def fake_fetch(url):
            calls.append(url)
            if "ipwho.is" in url:
                return json.dumps({"success": True, "city": "TestCity", "region": "MD", "country_code": "US", "latitude": 38.3, "longitude": -76.5})
            if "geocoding-api" in url:
                return json.dumps({"results": [{"name": "Boston", "admin1": "MA", "country_code": "US", "latitude": 42.36, "longitude": -71.06}]})
            return json.dumps({"current": {"temperature_2m": 15.0, "weather_code": 0, "is_day": 1}})

        cfg = DummyConfig({"idle_tv_location_query": ""})
        svc = IdleTvWeatherService(cfg, fetcher=fake_fetch, utc_now=lambda: clock[0])

        # Never calls network until refresh() invoked
        self.assertEqual(len(calls), 0)
        self.assertIsNone(svc.latest)

        # First refresh resolves IP and fetches weather
        ok, err, label, snap = svc.refresh()
        self.assertTrue(ok, err)
        self.assertEqual(label, "TestCity, MD, US")
        self.assertIsNotNone(snap)
        self.assertEqual(len(calls), 2)

        # Second refresh within 7 days reuses cached IP coordinates
        clock[0] += timedelta(minutes=20)
        ok2, _, _, _ = svc.refresh()
        self.assertTrue(ok2)
        self.assertEqual(len(calls), 3)  # only forecast fetched

        # After > 3 hours with no refresh, latest expires to None
        clock[0] += timedelta(hours=4)
        self.assertIsNone(svc.latest)

        # After > 7 days, IP location is re-resolved
        clock[0] += timedelta(days=8)
        svc.refresh()
        self.assertTrue(any("ipwho.is" in u for u in calls[-2:]))

    def test_panel_state_off_by_default_and_drift(self):
        cfg = DummyConfig({"idle_tv_mode": False})
        self.assertEqual(build_idle_tv_panel_state(cfg), HIDDEN_PANEL_STATE)

        cfg2 = DummyConfig({
            "idle_tv_mode": True,
            "idle_tv_show_clock": True,
            "idle_tv_show_date": True,
            "idle_tv_show_weather": True,
            "idle_tv_clock_format": "12",
            "idle_tv_corner": "bottom_left",
            "idle_tv_temp_unit": "f",
        })
        t1 = datetime(2026, 12, 19, 14, 5)
        t2 = datetime(2026, 12, 19, 14, 15)
        s1 = build_idle_tv_panel_state(cfg2, None, t1)
        s2 = build_idle_tv_panel_state(cfg2, None, t2)
        self.assertTrue(s1.visible)
        self.assertEqual(s1.time_text, "2:05 PM")
        self.assertFalse(s1.align_right)
        self.assertNotEqual((s1.shift_x, s1.shift_y), (s2.shift_x, s2.shift_y))

        self.assertEqual(format_idle_tv_time(datetime(2026, 1, 1, 0, 5), "12"), "12:05 AM")
        self.assertEqual(format_idle_tv_time(datetime(2026, 1, 1, 0, 5), "24"), "00:05")


if __name__ == "__main__":
    unittest.main()
