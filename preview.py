#!/usr/bin/env python3
"""Render the Kindle frame to a PNG without a Kindle, a UPS or a GPU.

    python3 preview.py                      # a month of made-up data -> preview.png
    python3 preview.py --live               # this machine's real history.csv + live readings
    python3 preview.py --out /tmp/frame.png

Use it to try out a display change: edit kindle_display.py, run this, look at the PNG.
"""
import argparse
import math
import random
import socket
import time
from pathlib import Path

import history
from kindle_display import render_kindle

ROOT = Path(__file__).resolve().parent


def sample_snapshot(now):
    return {
        "sampled": now, "host_uptime": 5 * 86400,
        "cpu_load": 23, "cpu_temperature": 51,
        "gpu": [{"name": "Example GPU", "load": "41", "temperature": "48", "vram_used": "2100",
                 "vram_total": "6144"}],
        "ups": {"input.voltage": "241.5", "battery.charge": "100", "ups.load": "14", "ups.status": "OL",
                "output.voltage.nominal": "240"},
        "power": {
            "mode": "mains",
            "counts": {"micro": 2, "outage": 1, "dip": 3, "host": 1},
            "last_outage": now - 3 * 86400,
            "logging_since": now - 25 * 86400, "poll_seconds": 0.5,
            "events": [
                {"class": "micro", "kind": "battery", "start": now - 3 * 86400, "end": now - 3 * 86400 + 4,
                 "seconds": 4.2, "confirmed": True, "host_down": False},
                {"class": "dip", "kind": "dip", "start": now - 6 * 86400, "seconds": 2.5, "volts": 209},
                {"class": "outage", "kind": "battery", "start": now - 11 * 86400, "end": now - 11 * 86400 + 380,
                 "seconds": 380, "confirmed": True, "host_down": False},
                {"class": "host", "kind": "host", "start": now - 18 * 86400, "seconds": 45},
                {"class": "micro", "kind": "battery", "start": now - 22 * 86400, "end": now - 22 * 86400 + 2,
                 "seconds": 1.8, "confirmed": True, "host_down": False},
            ],
        },
    }


def sample_history(now, path):
    """A month of plausible 5-minute buckets: busy working hours, quiet nights, a few GPU jobs."""
    rng = random.Random(7)
    store = history.History(live=path, backfill=path.with_name("none.csv"))
    start = int((now - 31 * 86400) // history.BUCKET * history.BUCKET)
    for at in range(start, int(now), history.BUCKET):
        hour = time.localtime(at).tm_hour
        day = 0.25 + 0.55 * max(0.0, math.sin(math.pi * (hour - 7) / 13))
        if 18 * 86400 < now - at < 18 * 86400 + 4 * 3600:
            continue  # the host was off: a gap in the chart
        for offset in range(0, history.BUCKET, 30):
            cpu = min(100, max(0, 100 * day * rng.uniform(0.2, 1.1)))
            job = (at // 86400) % 3 == 0 and 9 <= hour < 15
            gpu = min(100, max(0, (85 if job else 8) * rng.uniform(0.4, 1.2)))
            store.add(at + offset, cpu=cpu, gpu=gpu, battery=100, ups_load=10 + cpu / 10)
    return store


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="use this machine's history and live readings")
    parser.add_argument("--out", type=Path, default=ROOT / "preview.png")
    args = parser.parse_args()
    now = time.time()
    if args.live:
        import monitor
        snapshot = monitor.live_snapshot()
        store = history.History(prune=False)
        host = socket.gethostname()
    else:
        scratch = args.out.with_suffix(".history.csv")
        scratch.unlink(missing_ok=True)
        store = sample_history(now, scratch)
        snapshot = sample_snapshot(now)
        host = "example-pc"
    args.out.write_bytes(render_kindle(snapshot, host, store.series(now)))
    if not args.live:
        scratch.unlink(missing_ok=True)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
