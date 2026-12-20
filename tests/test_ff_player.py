import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import av

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from lumina_saver.ff_player import PyAVVideoPlayer


class TestPyAVVideoPlayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_video_frame_renders_with_padded_rows_and_without_numpy(self):
        width, height = 17, 3
        frame = av.VideoFrame(width, height, "rgb24")
        plane = frame.planes[0]
        self.assertGreater(plane.line_size, width * 3)
        colors = [bytes(color) for color in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]]
        padding = bytes(plane.line_size - width * 3)
        plane.update(b"".join(color * width + padding for color in colors))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.avi"
            with av.open(str(path), mode="w") as container:
                stream = container.add_stream("rawvideo", rate=30)
                stream.width, stream.height, stream.pix_fmt = width, height, "bgr24"
                for packet in stream.encode(frame) + stream.encode(None):
                    container.mux(packet)

            label = QLabel()
            label.resize(width, height)
            player = PyAVVideoPlayer(label)
            self.addCleanup(player.stop)
            self.assertTrue(player.load_and_play(str(path)))
            with patch.dict("sys.modules", {"numpy": None}):
                player._fetch_next_frame()
            pixmap = label.pixmap()
            self.assertFalse(pixmap.isNull())
            image = pixmap.toImage()
            for row, color in enumerate(colors):
                self.assertEqual(image.pixelColor(width - 1, row).getRgb()[:3], tuple(color))
            player.stop()
