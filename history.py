"""Usage history: 5-minute buckets of CPU, GPU and UPS readings, kept for 35 days.

Live buckets go to history.csv. history-backfill.csv holds older buckets rebuilt from the
gpu-crash-monitor CSVs (CPU there is estimated from load average); a live bucket always wins.
"""
import csv
import math
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIVE = ROOT / "history.csv"
BACKFILL = ROOT / "history-backfill.csv"
BUCKET = 300
KEEP_DAYS = 35
FIELDS = ("bucket", "samples", "cpu_avg", "cpu_max", "gpu_avg", "gpu_max",
          "battery_avg", "battery_min", "ups_load_avg", "ups_load_max")
# metric -> (avg field, extreme field, extreme function)
METRICS = {
    "cpu": ("cpu_avg", "cpu_max", max),
    "gpu": ("gpu_avg", "gpu_max", max),
    "battery": ("battery_avg", "battery_min", min),
    "ups_load": ("ups_load_avg", "ups_load_max", max),
}


def number(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


class Bucket:
    """Running totals for one metric inside one bucket."""
    __slots__ = ("total", "count", "extreme")

    def __init__(self):
        self.total, self.count, self.extreme = 0.0, 0, None

    def add(self, value, pick):
        self.total += value
        self.count += 1
        self.extreme = value if self.extreme is None else pick(self.extreme, value)

    def merge(self, avg, extreme, count, pick):
        if avg is None or count <= 0:
            return
        self.total += avg * count
        self.count += count
        if extreme is not None:
            self.extreme = extreme if self.extreme is None else pick(self.extreme, extreme)

    @property
    def average(self):
        return self.total / self.count if self.count else None


def empty():
    return {metric: Bucket() for metric in METRICS}


def read_rows(path):
    try:
        handle = path.open(newline="", encoding="utf-8", errors="replace")
    except OSError:
        return []
    rows = []
    with handle:
        for row in csv.DictReader(handle):
            start, samples = number(row.get("bucket")), number(row.get("samples"))
            if start is None or samples is None or samples <= 0:
                continue  # a power cut can leave a partial line
            rows.append((int(start), int(samples), row))
    return rows


def merge_row(buckets, start, samples, row):
    target = buckets.setdefault(start, empty())
    for metric, (avg_field, extreme_field, pick) in METRICS.items():
        target[metric].merge(number(row.get(avg_field)), number(row.get(extreme_field)), samples, pick)


def to_row(start, bucket):
    samples = max((item.count for item in bucket.values()), default=0)
    row = {"bucket": start, "samples": samples}
    for metric, (avg_field, extreme_field, _) in METRICS.items():
        item = bucket[metric]
        row[avg_field] = "" if item.average is None else f"{item.average:.1f}"
        row[extreme_field] = "" if item.extreme is None else f"{item.extreme:.1f}"
    return row


def write_rows(path, rows):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


class History:
    def __init__(self, live=LIVE, backfill=BACKFILL, prune=True):
        self.live_path = live
        self.lock = threading.Lock()
        self.live = {}
        for start, samples, row in read_rows(live):
            merge_row(self.live, start, samples, row)
        self.backfill = {}
        for start, samples, row in read_rows(backfill):
            merge_row(self.backfill, start, samples, row)
        self.current_start, self.current = None, None
        self.pruned = 0
        if prune:  # readers (preview.py) pass False so they never rewrite the live file
            self.prune(time.time())

    def add(self, now, cpu=None, gpu=None, battery=None, ups_load=None):
        start = int(now // BUCKET * BUCKET)
        with self.lock:
            if self.current_start != start:
                self.finish()
                self.current_start, self.current = start, empty()
            for metric, value in (("cpu", cpu), ("gpu", gpu), ("battery", battery), ("ups_load", ups_load)):
                value = number(value)
                if value is not None:
                    self.current[metric].add(value, METRICS[metric][2])
        if now - self.pruned > 86400:
            self.prune(now)

    def finish(self):
        """Store the bucket in progress (caller holds the lock)."""
        if self.current is None or not any(item.count for item in self.current.values()):
            return
        row = to_row(self.current_start, self.current)
        target = self.live.setdefault(self.current_start, empty())
        for metric, (avg_field, extreme_field, pick) in METRICS.items():
            item = self.current[metric]
            target[metric].merge(item.average, item.extreme, item.count, pick)
        try:
            new = not self.live_path.exists()
            with self.live_path.open("a+", newline="", encoding="utf-8") as handle:
                handle.seek(0, 2)
                if handle.tell():
                    handle.seek(handle.tell() - 1)
                    if handle.read(1) != "\n":
                        handle.write("\n")  # close a line cut short by a power loss
                writer = csv.DictWriter(handle, FIELDS)
                if new:
                    writer.writeheader()
                writer.writerow(row)
        except OSError:
            pass

    def prune(self, now):
        cutoff = now - KEEP_DAYS * 86400
        with self.lock:
            self.pruned = now
            for store in (self.live, self.backfill):
                for start in [start for start in store if start < cutoff]:
                    del store[start]
            if self.live:
                try:
                    write_rows(self.live_path, [to_row(start, self.live[start]) for start in sorted(self.live)])
                except OSError:
                    pass

    def series(self, now, columns=720, step=3600):
        """Per-column (average, extreme) per metric for the window ending with the current hour.

        Extreme is the busiest 5-minute average for loads and the lowest reading for battery.
        """
        end = math.ceil(now / step) * step
        start = end - columns * step
        cells = {metric: [Bucket() for _ in range(columns)] for metric in METRICS}
        first = {metric: None for metric in METRICS}
        with self.lock:
            live = dict(self.live)
            if self.current is not None:
                merged = empty()
                for part in (self.live.get(self.current_start, {}), self.current):
                    for metric, item in part.items():
                        merged[metric].merge(item.average, item.extreme, item.count, METRICS[metric][2])
                live[self.current_start] = merged
            sources = [self.backfill, live]
            live_start = min(live, default=None)
            for source in sources:
                for bucket_start, bucket in source.items():
                    if bucket_start < start or bucket_start >= end:
                        continue
                    if source is self.backfill and bucket_start in live:
                        continue
                    index = (bucket_start - start) // step
                    for metric, item in bucket.items():
                        if item.count:
                            pick = METRICS[metric][2]
                            # Loads: peak = busiest 5-minute bucket (3-second maxima are too spiky to read).
                            # Battery: the true low, so a short dip still shows.
                            extreme = item.extreme if metric == "battery" else item.average
                            cells[metric][index].merge(item.average, extreme, item.count, pick)
                            if first[metric] is None or bucket_start < first[metric]:
                                first[metric] = bucket_start
        result = {"start": start, "end": end, "step": step, "live_start": live_start, "first": first}
        for metric, column in cells.items():
            result[metric] = [(cell.average, cell.extreme) if cell.count else None for cell in column]
        return result
