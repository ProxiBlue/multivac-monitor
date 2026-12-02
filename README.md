# Multivac Monitor

A power outage logger and a 30-day usage display for a PC on a UPS. The display runs on an old jailbroken Kindle.

<img src="docs/kindle-frame.png" width="379" alt="E-ink frame: 30 days of CPU and GPU load charts, a thin UPS load strip, and a power events panel listing every power loss of the month">

I built this because my workstation kept losing power and the power company had no record of most of it. So now I keep my own record. The story is here: https://www.proxiblue.com.au/blog/no-record-no-reply.html

(Multivac is the name of my workstation. The project kept the name.)

## What is on the screen

These are the metrics that matter to me:

- **Header.** Host name, ON MAINS or ON BATTERY, and the mains voltage.
- **CPU load, last 30 days.** One pixel column per hour. Black is the hourly average, grey is the busiest 5 minutes of that hour. Current load and temperature top right.
- **GPU load, last 30 days.** Same layout (NVIDIA cards, read with `nvidia-smi`).
- **UPS load.** A thin strip. A ▼ above it marks every outage.
- **Power events, last 30 days.** Counts of micro-outages (under 1 minute on battery), outages, voltage dips and times the PC lost power, plus the latest events with how long each lasted.

Yours will be different. The whole frame is one PNG drawn by one Python function, so changing it is an ask to your coding agent. See [Make it yours](#make-it-yours).

## How it works

```
UPS --USB--> NUT driver + upsd
               |
               +--> ups/record.py     root service, reads the UPS every 0.5 s
               |      -> /var/lib/multivac-ups/events.jsonl   (on battery, back on mains, dips, PC lost power)
               |
               +--> monitor.py        user service, samples CPU, GPU and UPS every 3 s
                      -> history.csv  (5-minute averages and peaks, kept 35 days)
                      -> http://<pc>:18765/kindle.png   758x1024 greyscale frame
                      -> http://<pc>:18765/           the same data as a web page
                      -> http://<pc>:18765/api/status JSON

Kindle: kindle/run.sh fetches kindle.png every 10 s and draws it with FBInk (only when it changed)
```

The UPS side is monitoring only. There is no automatic shutdown and nothing sends the UPS a command.

## What you need

- A Linux PC with systemd, Python 3.9 or newer, Pillow and the DejaVu fonts (`sudo apt install python3-pil fonts-dejavu-core` on Debian or Ubuntu).
- A UPS with a USB data port that [Network UPS Tools](https://networkupstools.org/) can read. `ups/install.sh` sets up the cheap Voltronic-type units that show up as `0665:5161` (`nutdrv_qx` driver). Any other NUT-supported UPS works, you just set NUT up yourself.
- Optional: an NVIDIA GPU. Without one the GPU chart just says "no history yet".
- A Kindle you are willing to jailbreak. Mine is a Paperwhite (758x1024 screen) on firmware 5.12.2.2.

## Install

Clone this repo and cd into it.

### 1. The UPS logger (root)

```
sudo ups/install.sh
```

This installs NUT, adds a `[multivac-ups]` entry for a `0665:5161` UPS (only if `/etc/nut/ups.conf` has no UPS yet), starts the NUT driver and server, and installs `multivac-ups-log.service`. Check it:

```
upsc multivac-ups@localhost ups.status        # OL = on line (mains)
tail /var/lib/multivac-ups/events.jsonl
```

A different UPS? Set it up in NUT first (`sudo nut-scanner -U` finds it), then run `sudo UPS_NAME=<its section name> ups/install.sh`.

On 120 V mains, set `DIP_VOLTS` to about 108 in the same file. The default of 216 V is the Australian lower limit for 230 V mains.

### 2. The dashboard (your user)

```
./install-dashboard.sh --bind <this PC's LAN address>
```

Open `http://<this PC's LAN address>:18765/` in a browser to check it. A different UPS name? Add `--ups <name>@localhost`.

It is a systemd user service. If the PC sits at a login screen, run `loginctl enable-linger $USER` so it runs anyway.

The dashboard has no login. Keep it on your LAN, never forward its port to the internet.

### 3. The Kindle

See [docs/kindle.md](docs/kindle.md).

### Optional: history from before you installed it

- **Older outages.** Put them in `backfill.jsonl` in the repo folder, one line each, and they show in the events panel:
  `{"timestamp": "2026-11-03T15:37:00+08:00", "event": "host_down", "last_seen": "2026-11-03T15:36:18+08:00", "off_seconds": 42}`
- **Older CPU and GPU load.** `backfill_history.py --source <folder>` imports a CSV metrics log. It expects my own logger's columns (`epoch`, `load1`, `gpu_present`, `gpu_util`), so adapt it for yours. CPU from load average is an estimate, and the chart marks where real CPU readings start with a dashed line.

## Make it yours

You don't have to read the code to change the screen. Open your coding agent (I use [Claude Code](https://claude.com/claude-code)) in this folder and ask. `CLAUDE.md` tells the agent how the pieces fit and how to check its work. Things you could ask:

- "Swap the GPU chart for disk temperatures."
- "Add a 7-day chart of mains voltage."
- "Render the frame at 1072x1448 for my Paperwhite 3."
- "Show my Home Assistant solar output instead of UPS load."

You don't need a Kindle, a UPS or a GPU to try a change:

```
python3 preview.py           # a month of made-up data -> preview.png
python3 preview.py --live    # your real history and readings
python3 -m unittest discover -s tests
```

When you like `preview.png`, restart the dashboard (`systemctl --user restart multivac-monitor`). The Kindle picks up the new frame within 10 seconds.

## The honest limits

- The logger checks the UPS every half second and the NUT driver refreshes every second. A very short blip can fall between readings. The UPS's own fault-voltage reading catches some of those. It shows a pattern, it is not a calibrated recorder.
- The UPS battery percentage is the charge level, not the battery's health. Mine said 100% the whole time, then failed to carry the PC for even a second when the power was switched off. Only an unplug test tells you if a UPS works.
- It has been tested on one PC, one UPS and one Kindle (mine).
- The frame is drawn for a 758x1024 screen. FBInk is told to fit it to other screens, but a native size looks better (ask your agent).

## Files

| File | What it does |
|---|---|
| `monitor.py` | Dashboard server: samples every 3 s, serves the web page, `kindle.png`, `kindle.txt` and `/api/status` |
| `kindle_display.py` | Draws the Kindle frame |
| `history.py` | 5-minute usage buckets, kept 35 days in `history.csv` |
| `power_events.py` | Reads the UPS event log and sorts it into micro-outages, outages, dips and PC power losses |
| `preview.py` | Renders a frame to `preview.png` without any hardware |
| `backfill_history.py` | Optional importer for older CSV metrics |
| `ups/record.py` | The UPS logger (runs as the `nut` user) |
| `ups/install.sh` | Installs NUT and the logger (needs sudo) |
| `install-dashboard.sh` | Installs the dashboard as a user service |
| `kindle/` | The Kindle side: kiosk loop, boot job and the scripts you open from the library |

## Attributions and licensing

Apache License 2.0, see `LICENSE` and `NOTICE`. You can use it, change it and ship it, commercially too. Keep the `NOTICE` file and the copyright lines, and say what you changed. Removing my name from a copy or a fork is not allowed.

Built with [Network UPS Tools](https://networkupstools.org/), [FBInk](https://github.com/NiLuJe/FBInk) and [Pillow](https://python-pillow.org/). The jailbreak guide is the [Kindle Modding Wiki](https://kindlemodding.org/jailbreaking/). The idea of an old Kindle as a dedicated display came from [re-kindle](https://github.com/abdenourgnx/re-kindle).

Lucas van Staden · https://www.proxiblue.com.au
