# Multivac Monitor: notes for coding agents

People clone this repo and ask an agent to change what their Kindle shows. This file is the map. README.md is the human guide, docs/kindle.md the device setup.

## How the pieces fit

- `monitor.py`: HTTP server plus a collector thread. `sample()` takes one reading every 3 s: CPU % from `/proc/stat`, CPU package temperature from hwmon, GPU from `nvidia-smi`, UPS variables from `upsc`, and the 30-day power summary from `power_events.summary()`. Each reading goes into `HISTORY.add()` and into `Dashboard.snapshot`. Routes: `/` (web page, `render()` + `index.html`), `/kindle.png` (`kindle_display.render_kindle()`), `/kindle.txt` (text fallback), `/api/status` (the snapshot as JSON).
- `kindle_display.py`: draws the Kindle frame with Pillow. `render_kindle(snapshot, host, series)` lays out the page. `chart()` draws one 30-day chart, `date_axis()` the week labels, `events_panel()` the power events.
- `history.py`: 5-minute buckets (average plus extreme per metric) in `history.csv`, kept 35 days. `series()` turns them into 720 hourly columns for the charts. `history-backfill.csv` holds imported older data; a live bucket always wins over it.
- `power_events.py`: reads the root logger's `/var/lib/multivac-ups/events.jsonl` plus optional `backfill.jsonl` and sorts them into micro-outages, outages, dips and host power losses.
- `ups/record.py`: the UPS logger, a separate root service (runs as `nut`). Event types: `on_battery`, `on_mains`, `voltage_dip`, `fault_voltage`, `host_down`, `logger_started`, `logger_stopped`.
- `kindle/run.sh`: runs on the Kindle (busybox `sh`). Fetches `kindle.png` every 10 s and draws it with FBInk. The Kindle side never needs to change for a display change.

## Changing the display

1. Edit `kindle_display.py` (layout) and, for a new data source, `monitor.py` (`sample()`) and `history.py` (`METRICS`, `FIELDS`).
2. Run `python3 preview.py` and look at `preview.png` (a month of made-up data from `preview.sample_history()` and `preview.sample_snapshot()`). Add any new metric to both sample functions so the preview shows it.
3. Run `python3 -m unittest discover -s tests`.
4. Show the person `preview.png` before you restart anything.
5. Deploy: `systemctl --user restart multivac-monitor`. The Kindle shows the new frame within 10 s.

## Rules for the frame

- 758x1024, greyscale (mode `L`). Other Kindles: change `WIDTH`/`HEIGHT` and the layout numbers together. FBInk fits a different size to the screen, but native looks better.
- E-ink: big, bold text, high contrast. Stick to the existing greys (`INK` 0, `GRID` 120, `PEAK` 175, `FAINT` 205, white 255). Fine gradients turn to mush.
- Any pixel change makes the Kindle redraw (a full e-ink refresh flashes). Don't add anything that changes every 10 s for no reason, like a seconds clock.
- Keep the PNG under 256 KB. `run.sh` refuses bigger frames and `tests/test_render.py` checks it.
- Every reading can be missing (no GPU, UPS unplugged, stale data). Draw a dash or "no history yet", never crash. `render_kindle({}, host, None)` must still work.

## Adding a metric to the history

- Add it to `FIELDS` and `METRICS` in `history.py`, and pass it in the `HISTORY.add()` call in `monitor.py` `collect()`.
- `history.csv` has a header row. On start the dashboard rewrites the file with the current `FIELDS` (in `History.prune`), so old rows keep working and the new column starts empty.
- Charts are 0 to 100 %. For something else (watts, °C, volts), scale it in `chart()` or give `chart()` its own range.

## Don't

- Don't send the UPS commands (`upscmd`, `instcmd`, shutdown). This project is monitoring only.
- Don't write to `/var/lib/multivac-ups` from the dashboard. Only the root logger writes there.
- The dashboard has no login. Bind it to 127.0.0.1 (the default) or a LAN address, never `0.0.0.0` on a machine facing the internet.
- Don't put the person's real IP addresses, host names or locations into files they might publish. `kindle/server.url` and `backfill.jsonl` are gitignored for that reason.
