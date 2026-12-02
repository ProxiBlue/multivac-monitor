import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import history  # noqa: E402

START = 1_800_000_000 // history.BUCKET * history.BUCKET


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.live = Path(self.folder.name) / "history.csv"
        self.backfill = Path(self.folder.name) / "backfill.csv"

    def tearDown(self):
        self.folder.cleanup()

    def store(self):
        return history.History(live=self.live, backfill=self.backfill)

    def test_bucket_written_when_the_next_one_starts(self):
        store = self.store()
        for second in range(0, history.BUCKET, 3):
            store.add(START + second, cpu=second % 50, gpu=10, battery=100, ups_load=12)
        self.assertFalse(self.live.exists())
        store.add(START + history.BUCKET, cpu=1)
        rows = history.read_rows(self.live)
        self.assertEqual([row[0] for row in rows], [START])
        self.assertEqual(rows[0][2]["gpu_avg"], "10.0")

    def test_partial_line_from_power_cut_is_skipped_and_closed(self):
        store = self.store()
        store.add(START, cpu=5)
        store.add(START + history.BUCKET, cpu=5)
        with self.live.open("a") as handle:
            handle.write("18000")  # cut mid-write, no newline
        store = self.store()
        store.add(START + 2 * history.BUCKET, cpu=7)
        store.add(START + 3 * history.BUCKET, cpu=7)
        starts = [row[0] for row in history.read_rows(self.live)]
        self.assertIn(START + 2 * history.BUCKET, starts)

    def test_restart_inside_a_bucket_merges_both_parts(self):
        store = self.store()
        store.add(START, cpu=10)
        store.add(START + history.BUCKET, cpu=0)
        store = self.store()
        store.add(START + 10, cpu=30)
        store.add(START + history.BUCKET, cpu=0)
        merged = self.store().live[START]["cpu"]
        self.assertEqual(merged.count, 2)
        self.assertEqual(merged.average, 20)

    def test_series_columns_hold_average_and_busiest_bucket(self):
        store = self.store()
        store.add(START, cpu=10)
        store.add(START + history.BUCKET, cpu=50)
        series = store.series(START + 2 * history.BUCKET, columns=24, step=3600)
        cells = [cell for cell in series["cpu"] if cell]
        self.assertEqual(cells, [(30.0, 50.0)])
        self.assertIsNone(next(cell for cell in series["gpu"]))

    def test_live_bucket_wins_over_backfill(self):
        history.write_rows(self.backfill, [{"bucket": START, "samples": 100, "cpu_avg": "90", "cpu_max": "90"}])
        store = self.store()
        store.add(START, cpu=10)
        series = store.series(START + history.BUCKET, columns=1, step=3600)
        self.assertEqual(series["cpu"][-1][0], 10)


if __name__ == "__main__":
    unittest.main()
