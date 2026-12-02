import io
import sys
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import history  # noqa: E402
import preview  # noqa: E402
from kindle_display import HEIGHT, WIDTH, render_kindle  # noqa: E402

# kindle/run.sh refuses frames larger than this.
MAX_PNG_BYTES = 262144


class RenderTest(unittest.TestCase):
    def frame(self, png):
        image = Image.open(io.BytesIO(png))
        self.assertEqual(image.size, (WIDTH, HEIGHT))
        self.assertEqual(image.mode, "L")
        self.assertLess(len(png), MAX_PNG_BYTES)
        return image

    def test_full_month_of_data(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as folder:
            store = preview.sample_history(now, Path(folder) / "history.csv")
            self.frame(render_kindle(preview.sample_snapshot(now), "example-pc", store.series(now)))

    def test_web_page(self):
        import monitor
        page = monitor.render(preview.sample_snapshot(time.time()))
        self.assertIn("POWER EVENTS", page)
        self.assertIn("180 V", page)  # voltage scale from the 240 V nominal

    def test_no_telemetry_and_no_history(self):
        self.frame(render_kindle({}, "example-pc", None))

    def test_no_gpu_no_ups_empty_history(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as folder:
            store = history.History(live=Path(folder) / "h.csv", backfill=Path(folder) / "b.csv")
            snapshot = {"sampled": now, "cpu_load": 5, "cpu_temperature": None, "gpu": [], "ups": {},
                        "power": {"mode": "unknown"}}
            self.frame(render_kindle(snapshot, "example-pc", store.series(now)))


if __name__ == "__main__":
    unittest.main()
