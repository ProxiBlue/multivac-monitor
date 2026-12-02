#!/usr/bin/env python3
"""Optional: seed history-backfill.csv from an older CSV metrics log.

Expects metrics-*.csv files with the columns epoch, load1, gpu_present and gpu_util, sampled every
few seconds (the format of my own hardware logger). Adapt the column names for yours.

GPU load is the same nvidia-smi reading the dashboard takes. Those CSVs have no CPU percentage,
so CPU is estimated as 1-minute load average / CPU count, capped at 100%. UPS fields stay empty.
"""
import argparse
import csv
import os
import time
from pathlib import Path

import history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="folder holding metrics-*.csv files")
    parser.add_argument("--days", type=int, default=history.KEEP_DAYS)
    args = parser.parse_args()

    cutoff = time.time() - args.days * 86400
    cpus = os.cpu_count() or 1
    buckets = {}
    for path in sorted(args.source.glob("metrics-*.csv")):
        if path.stat().st_mtime < cutoff:
            continue
        with path.open(newline="", encoding="utf-8", errors="replace") as handle:
            for row in csv.DictReader(handle):
                at = history.number(row.get("epoch"))
                if at is None or at < cutoff:
                    continue
                start = int(at // history.BUCKET * history.BUCKET)
                bucket = buckets.setdefault(start, history.empty())
                load = history.number(row.get("load1"))
                if load is not None:
                    bucket["cpu"].add(min(100.0, 100 * load / cpus), max)
                if row.get("gpu_present") == "1":
                    gpu = history.number(row.get("gpu_util"))
                    if gpu is not None:
                        bucket["gpu"].add(gpu, max)
    rows = [history.to_row(start, buckets[start]) for start in sorted(buckets)]
    history.write_rows(history.BACKFILL, rows)
    print(f"{len(rows)} buckets written to {history.BACKFILL}")


if __name__ == "__main__":
    main()
