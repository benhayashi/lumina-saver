import os
import tempfile
import unittest
from PIL import Image
import piexif

from lumina_saver.exif_reader import ExifReader
from lumina_saver.indexer import MediaIndexer

class TestOrientationFiltering(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.media_dir = os.path.join(self.temp_dir.name, "Photos")
        os.makedirs(self.media_dir, exist_ok=True)
        self.db_path = os.path.join(self.temp_dir.name, "test.db")

        # 1. Plain Landscape: 800x600
        self.landscape_path = os.path.join(self.media_dir, "plain_landscape.jpg")
        img_l = Image.new("RGB", (800, 600), color="blue")
        img_l.save(self.landscape_path)

        # 2. Plain Portrait: 600x800
        self.portrait_path = os.path.join(self.media_dir, "plain_portrait.jpg")
        img_p = Image.new("RGB", (600, 800), color="red")
        img_p.save(self.portrait_path)

        # 3. Raw Landscape (800x600) with EXIF orientation 6 (Rotate 90 CW) -> Rendered Portrait (600x800)
        self.exif_portrait_path = os.path.join(self.media_dir, "exif_portrait.jpg")
        img_ep = Image.new("RGB", (800, 600), color="green")
        exif_dict = {"0th": {piexif.ImageIFD.Orientation: 6}}
        exif_bytes = piexif.dump(exif_dict)
        img_ep.save(self.exif_portrait_path, exif=exif_bytes)

        # 4. Raw Portrait (600x800) with EXIF orientation 6 (Rotate 90 CW) -> Rendered Landscape (800x600)
        self.exif_landscape_path = os.path.join(self.media_dir, "exif_landscape.jpg")
        img_el = Image.new("RGB", (600, 800), color="yellow")
        exif_dict_el = {"0th": {piexif.ImageIFD.Orientation: 6}}
        exif_bytes_el = piexif.dump(exif_dict_el)
        img_el.save(self.exif_landscape_path, exif=exif_bytes_el)

        self.indexer = MediaIndexer(
            db_path=self.db_path,
            media_dirs=[self.media_dir],
            image_exts=[".jpg"],
            video_exts=[".mp4"]
        )

    def tearDown(self):
        self.indexer.close()
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    def test_exif_reader_dimensions(self):
        # Plain landscape
        w, h = ExifReader.get_image_dimensions(self.landscape_path)
        self.assertEqual((w, h), (800, 600))

        # Plain portrait
        w, h = ExifReader.get_image_dimensions(self.portrait_path)
        self.assertEqual((w, h), (600, 800))

        # EXIF rotated to portrait
        w, h = ExifReader.get_image_dimensions(self.exif_portrait_path)
        self.assertEqual((w, h), (600, 800))

        # EXIF rotated to landscape
        w, h = ExifReader.get_image_dimensions(self.exif_landscape_path)
        self.assertEqual((w, h), (800, 600))

    def test_landscape_only_filtering(self):
        # Scan files without inspecting dimensions upfront (fast scan, width=0)
        self.indexer.scan_directories()

        # Query next media 20 times in landscape mode
        # Must NEVER return plain_portrait.jpg or exif_portrait.jpg
        for _ in range(20):
            media = self.indexer.get_next_media(orientation="landscape")
            self.assertIsNotNone(media)
            fname = media["file_name"]
            self.assertIn(fname, ["plain_landscape.jpg", "exif_landscape.jpg"],
                          f"Portrait photo '{fname}' was unexpectedly returned in landscape-only mode!")

    def test_portrait_only_filtering(self):
        self.indexer.scan_directories()

        # Query next media 20 times in portrait mode
        # Must NEVER return plain_landscape.jpg or exif_landscape.jpg
        for _ in range(20):
            media = self.indexer.get_next_media(orientation="portrait")
            self.assertIsNotNone(media)
            fname = media["file_name"]
            self.assertIn(fname, ["plain_portrait.jpg", "exif_portrait.jpg"],
                          f"Landscape photo '{fname}' was unexpectedly returned in portrait-only mode!")

    def test_populate_unindexed_dimensions(self):
        self.indexer.scan_directories()
        
        # Verify initially width is 0
        with self.indexer.get_connection() as conn:
            rows = conn.execute("SELECT file_name, width, height FROM media_files").fetchall()
            for r in rows:
                self.assertEqual(r["width"], 0)

        # Run background population
        count = self.indexer.populate_unindexed_dimensions(batch_size=10)
        self.assertEqual(count, 4)

        # Verify dimensions in SQLite are now accurate and EXIF-aware
        with self.indexer.get_connection() as conn:
            data = {r["file_name"]: (r["width"], r["height"]) for r in conn.execute("SELECT file_name, width, height FROM media_files").fetchall()}
            self.assertEqual(data["plain_landscape.jpg"], (800, 600))
            self.assertEqual(data["plain_portrait.jpg"], (600, 800))
            self.assertEqual(data["exif_portrait.jpg"], (600, 800))
            self.assertEqual(data["exif_landscape.jpg"], (800, 600))

    def test_square_match_monitor_custom_ratio_and_stats(self):
        # Add square photo, ultrawide photo, and mock video
        sq_path = os.path.join(self.media_dir, "square.jpg")
        Image.new("RGB", (500, 500), color="purple").save(sq_path)
        uw_path = os.path.join(self.media_dir, "ultrawide.jpg")
        Image.new("RGB", (2100, 900), color="cyan").save(uw_path)
        vid_path = os.path.join(self.media_dir, "clip.mp4")
        with open(vid_path, "wb") as f:
            f.write(b"mock video")

        self.indexer.scan_directories()
        self.indexer.populate_unindexed_dimensions(batch_size=50)

        # Stats check
        stats = self.indexer.get_index_stats()
        self.assertEqual(stats["total"], 7)
        self.assertEqual(stats["images"], 6)
        self.assertEqual(stats["videos"], 1)
        self.assertEqual(stats["indexed"], 7)

        # Square only
        for _ in range(5):
            media = self.indexer.get_next_media(orientation="square", images_only=True)
            self.assertIsNotNone(media)
            self.assertEqual(media["file_name"], "square.jpg")

        # Match monitor: landscape monitor
        media_land = self.indexer.get_next_media(
            orientation="match_monitor",
            monitor_width=1920,
            monitor_height=1080,
            images_only=True,
        )
        self.assertIsNotNone(media_land)
        self.assertIn(media_land["file_name"], ["plain_landscape.jpg", "exif_landscape.jpg", "ultrawide.jpg"])

        # Match monitor: portrait monitor
        media_port = self.indexer.get_next_media(
            orientation="match_monitor",
            monitor_width=1080,
            monitor_height=1920,
            images_only=True,
        )
        self.assertIsNotNone(media_port)
        self.assertIn(media_port["file_name"], ["plain_portrait.jpg", "exif_portrait.jpg"])

        # Custom aspect ratio range (ultrawide >= 2.0)
        uw_count = self.indexer.get_total_count(
            orientation="custom_ratio",
            min_aspect_ratio=2.0,
            max_aspect_ratio=3.0,
            images_only=True,
        )
        self.assertEqual(uw_count, 1)
        media_uw = self.indexer.get_next_media(
            orientation="custom_ratio",
            min_aspect_ratio=2.0,
            max_aspect_ratio=3.0,
            images_only=True,
        )
        self.assertEqual(media_uw["file_name"], "ultrawide.jpg")

        # Images only excludes video
        img_total = self.indexer.get_total_count(images_only=True)
        self.assertEqual(img_total, 6)

    def test_scan_exclusions_and_hidden(self):
        hidden_dir = os.path.join(self.media_dir, ".hidden_folder")
        excl_dir = os.path.join(self.media_dir, "Archive")
        os.makedirs(hidden_dir, exist_ok=True)
        os.makedirs(excl_dir, exist_ok=True)
        Image.new("RGB", (400, 300), color="gray").save(os.path.join(hidden_dir, "secret.jpg"))
        Image.new("RGB", (400, 300), color="gray").save(os.path.join(self.media_dir, ".hidden.jpg"))
        Image.new("RGB", (400, 300), color="gray").save(os.path.join(excl_dir, "old.jpg"))

        total = self.indexer.scan_directories(ignore_hidden_files=False, ignore_hidden_folders=False)
        self.assertEqual(total, 7)
        self.indexer.get_next_media(display_order="sequential", sort_by="path")

        total = self.indexer.scan_directories(
            excluded_subfolders=["archive"],
            ignore_hidden_files=True,
            ignore_hidden_folders=True,
        )
        self.assertEqual(total, 4)
        self.assertIsNone(self.indexer.get_previous_media())
        self.assertEqual(self.indexer.scan_directories(ignore_hidden_files=False, include_subfolders=False), 5)

    def test_failed_dimension_scan_advances_and_retries_changed_files(self):
        with tempfile.TemporaryDirectory() as directory:
            broken = os.path.join(directory, "broken.jpg")
            valid = os.path.join(directory, "valid.jpg")
            with open(broken, "wb") as file:
                file.write(b"broken image")
            indexer = MediaIndexer(os.path.join(directory, "media.db"), [directory], [".jpg"], [])
            indexer.scan_directories()
            Image.new("RGB", (12, 10)).save(valid)
            indexer.scan_directories()

            self.assertEqual(indexer.populate_unindexed_dimensions(batch_size=1), 1)
            self.assertEqual(indexer.populate_unindexed_dimensions(batch_size=1), 1)
            self.assertEqual(indexer.populate_unindexed_dimensions(batch_size=1), 0)
            self.assertEqual(indexer.get_index_stats()["indexed"], 1)

            Image.new("RGB", (8, 10)).save(broken)
            indexer.scan_directories()
            self.assertEqual(indexer.populate_unindexed_dimensions(batch_size=1), 1)
            self.assertEqual(indexer.get_index_stats()["indexed"], 2)

if __name__ == "__main__":
    unittest.main()
