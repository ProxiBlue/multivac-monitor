#!/usr/bin/env python3
import argparse
import csv
import json
import socket
import subprocess
import threading
import time
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import power_events
from history import History
from kindle_display import render_kindle

ROOT = Path(__file__).resolve().parent
HOST = socket.gethostname()
# NUT name of the UPS, set with --ups.
UPS = "multivac-ups@localhost"
PAGE = (ROOT / "index.html").read_text()
# Opened by the server at start-up, so importing this module (preview.py, tests) has no side effects.
HISTORY = None


def command(*args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return ""


def cpu_counters():
    fields = Path("/proc/stat").read_text().splitlines()[0].split()[1:9]
    ticks = list(map(int, fields))
    return sum(ticks), ticks[3] + ticks[4]


def cpu_temperature():
    temps = []
    for label in Path("/sys/class/hwmon").glob("*/temp*_label"):
        try:
            if label.read_text().strip().startswith(("Package id", "Tdie", "Tctl")):
                sensor = label.with_name(label.name.replace("_label", "_input"))
                temps.append(int(sensor.read_text()) / 1000)
        except (OSError, ValueError):
            continue
    return max(temps, default=None)


def gpu_sample():
    output = command("nvidia-smi", "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                     "--format=csv,noheader,nounits")
    keys = ("name", "load", "temperature", "vram_used", "vram_total")
    return [dict(zip(keys, (value.strip() for value in row))) for row in csv.reader(output.splitlines())
            if len(row) == len(keys)]


def power_sample():
    data = {}
    for line in command("upsc", UPS).splitlines():
        key, separator, value = line.partition(": ")
        if separator:
            data[key] = value.strip()
    status = data.get("ups.status", "").split()
    if "OB" in status:
        mode = "battery"
    elif "OL" in status:
        mode = "mains"
    else:
        mode = "unknown"
    return data, mode


def sample(previous):
    """One reading of everything. previous = CPU counters from the last call."""
    total, idle = cpu_counters()
    last_total, last_idle = previous
    elapsed = total - last_total
    load = round(100 * (1 - (idle - last_idle) / elapsed)) if elapsed > 0 else None
    gpu = gpu_sample()
    ups, mode = power_sample()
    now = time.time()
    snapshot = {
        "host": HOST, "sampled": now, "host_uptime": float(Path("/proc/uptime").read_text().split()[0]),
        "cpu_load": load, "cpu_temperature": cpu_temperature(), "gpu": gpu,
        "ups": ups, "power": {"mode": mode, **power_events.summary(now)},
    }
    return snapshot, (total, idle)


def live_snapshot():
    counters = cpu_counters()
    time.sleep(0.5)
    return sample(counters)[0]


def collect():
    counters = cpu_counters()
    time.sleep(0.25)
    while True:
        started = time.monotonic()
        snapshot, counters = sample(counters)
        gpu = snapshot["gpu"]
        HISTORY.add(snapshot["sampled"], cpu=snapshot["cpu_load"], gpu=gpu[0]["load"] if gpu else None,
                    battery=snapshot["ups"].get("battery.charge"), ups_load=snapshot["ups"].get("ups.load"))
        Dashboard.snapshot = snapshot
        time.sleep(max(0, 3 - (time.monotonic() - started)))


def duration(seconds):
    try:
        minutes = max(0, int(float(seconds))) // 60
    except (ValueError, TypeError, OverflowError):
        return "Unavailable"
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def number(value, unit):
    try:
        return f"{float(value):g}{unit}"
    except (ValueError, TypeError):
        return "Unavailable"


def timestamp(value):
    return datetime.fromtimestamp(value).strftime("%d %b %H:%M:%S") if value else "No event recorded"


def dial(label, value, unit=""):
    if value == "Unavailable":
        reading = '<strong class="missing" title="Unavailable">&#8212;</strong>'
    else:
        suffix = f' <small>{escape(unit)}</small>' if unit else ""
        reading = '<strong>' + escape(value) + suffix + '</strong>'
    return '<div class="label">' + escape(label) + '</div><div class="reading">' + reading + '</div>'


def gauge(value, minimum=0, maximum=100, ticks=None):
    try:
        position = round(100 * (float(value) - minimum) / (maximum - minimum))
    except (ValueError, TypeError, OverflowError, ZeroDivisionError):
        return ""
    percent = max(0, min(100, position))
    fill = f'<td class="filled" width="{percent}%"></td>' if percent else ""
    rest = f'<td width="{100 - percent}%"></td>' if percent < 100 else ""
    result = f'<table class="gauge" aria-hidden="true"><tr>{fill}{rest}</tr></table>'
    if ticks:
        labels = "".join(f"<td>{escape(tick)}</td>" for tick in ticks)
        result += '<table class="scale" aria-hidden="true"><tr>' + labels + '</tr></table>'
    return result


def event_time(value):
    return datetime.fromtimestamp(value).strftime("%a %d %b %H:%M")


def events_panel(power, now):
    counts = power["counts"]
    last = power["last_outage"]
    head = "Last outage " + power_events.ago(now - last) if last else "No outage in 30 days"
    html = '<div class="hardware outages"><div class="panel-head"><b>POWER EVENTS · 30 DAYS</b><span>'
    html += escape(head) + '</span></div><table class="tiles counts"><tr>'
    for key, label in (("micro", "MICRO-OUTAGES"), ("outage", "OUTAGES"), ("dip", "VOLTAGE DIPS"),
                       ("host", "HOST LOST POWER")):
        html += '<td>' + dial(label, str(counts[key])) + '</td>'
    html += '</tr></table>'
    if power["events"]:
        html += '<table class="event-list">'
        for event in power["events"][:10]:
            what, length = power_events.describe(event, now)
            html += f'<tr><td>{escape(event_time(event["start"]))}</td><td>{escape(what)}</td>'
            html += f'<td>{escape(length)}</td></tr>'
        html += '</table>'
    if power["logging_since"]:
        every = f" every {power['poll_seconds']:g} s" if power["poll_seconds"] else ""
        note = f"UPS logged{every} since " + datetime.fromtimestamp(power["logging_since"]).strftime("%d %b")
        note += ". Micro-outage = on battery under 1 min. Earlier host losses from boot logs."
    else:
        note = "UPS event log unavailable: " + str(power_events.LOGGER)
    html += '<div class="events">' + escape(note) + '</div></div>'
    return html


def render(snapshot):
    if not snapshot or time.time() - snapshot["sampled"] > 15:
        return PAGE.replace("{{HOST}}", escape(HOST.upper())).replace(
            "{{BODY}}", '<p class="notice">Waiting for current telemetry</p>')
    ups = snapshot["ups"]
    power = snapshot["power"]
    mode = power["mode"]
    status = {"mains": "On mains", "battery": "On battery", "unknown": "UPS telemetry unavailable"}[mode]
    flags = {"LB": "Low battery", "RB": "Replace battery", "OVER": "Overload", "FSD": "Shutdown in progress",
             "BYPASS": "Bypass active", "CAL": "Calibrating"}
    alerts = [label for flag, label in flags.items() if flag in ups.get("ups.status", "").split()]
    if alerts:
        status += " · " + " · ".join(alerts)
    battery = number(ups.get("battery.charge"), "%")
    voltage = number(ups.get("input.voltage"), "")
    power_class = "power battery" if mode == "battery" else "power"
    body = f'<div class="{power_class}"><div class="panel-head"><b>UPS / POWER</b><span>{escape(status)}</span></div>'
    body += '<div class="voltmeter">' + dial("MAINS INPUT", voltage, "V")
    if voltage != "Unavailable":
        # Scale around the UPS's nominal voltage: 240 V -> 180..270 V, 120 V -> 90..135 V.
        nominal = float(ups.get("output.voltage.nominal") or ups.get("input.voltage.nominal") or 230)
        low, high = round(nominal * 0.75), round(nominal * 1.125)
        body += gauge(ups.get("input.voltage"), low, high,
                      (f"{low} V", f"{(low + high) // 2} V", f"{high} V"))
    body += '</div><table class="tiles"><tr><td>'
    body += dial("BATTERY", battery) + gauge(ups.get("battery.charge"))
    body += '</td><td>' + dial("BACKUP ESTIMATE", duration(ups.get("battery.runtime")))
    body += '</td><td>' + dial("UPS LOAD", number(ups.get("ups.load"), "%")) + '</td></tr></table>'
    body += '</div>' + events_panel(power, snapshot["sampled"])

    body += '<div class="hardware"><div class="panel-head"><b>CPU</b><span>Up '
    body += escape(duration(snapshot["host_uptime"])) + '</span></div><table class="tiles"><tr><td>'
    body += dial("LOAD", number(snapshot["cpu_load"], "%")) + gauge(snapshot["cpu_load"])
    body += '</td><td>' + dial("PACKAGE", number(snapshot["cpu_temperature"], ""), "°C")
    body += '</td></tr></table></div>'

    if not snapshot["gpu"]:
        body += '<div class="hardware"><div class="panel-head"><b>GPU</b><span>Telemetry unavailable</span></div></div>'
    for gpu in snapshot["gpu"]:
        body += '<div class="hardware"><div class="panel-head"><b>GPU</b><span>'
        body += escape(gpu["name"]) + '</span></div><table class="tiles"><tr><td>'
        body += dial("LOAD", number(gpu["load"], "%")) + gauge(gpu["load"])
        body += '</td><td>' + dial("TEMPERATURE", number(gpu["temperature"], ""), "°C")
        used = number(gpu["vram_used"], "")
        total = number(gpu["vram_total"], " MiB")
        body += '</td><td>' + dial("VRAM", used, "MiB")
        if used != "Unavailable" and total != "Unavailable":
            body += '<div class="capacity">of ' + escape(total) + '</div>'
            body += gauge(gpu["vram_used"], 0, float(gpu["vram_total"]))
        body += '</td></tr></table></div>'
    body += f'<div class="updated">Updated {timestamp(snapshot["sampled"])}</div>'
    return PAGE.replace("{{HOST}}", escape(HOST.upper())).replace("{{BODY}}", body)


def kindle_text(snapshot):
    lines = ["MULTIVAC-KINDLE/1", HOST.upper(), ""]
    if not snapshot or time.time() - snapshot["sampled"] > 15:
        lines.append("Waiting for current telemetry")
    else:
        ups = snapshot["ups"]
        mode = snapshot["power"]["mode"]
        status = {"mains": "On mains", "battery": "On battery", "unknown": "Unavailable"}[mode]
        lines.extend([
            f"UPS: {status}",
            f"Input: {number(ups.get('input.voltage'), ' V')}",
            f"Battery: {number(ups.get('battery.charge'), '%')}",
            f"Backup: {duration(ups.get('battery.runtime'))}",
            "",
        ])
        power = snapshot["power"]
        counts = power["counts"]
        lines.extend([
            "Power, last 30 days",
            f"Micro {counts['micro']}  Outage {counts['outage']}",
            f"Dips {counts['dip']}  Host lost {counts['host']}",
        ])
        for event in power["events"][:3]:
            what, length = power_events.describe(event, snapshot["sampled"])
            lines.append(f"{datetime.fromtimestamp(event['start']).strftime('%d %b %H:%M')} {what} {length}".strip())
        lines.extend([
            "",
            f"CPU load: {number(snapshot['cpu_load'], '%')}",
            f"CPU temp: {number(snapshot['cpu_temperature'], ' C')}",
        ])
        for gpu in snapshot["gpu"]:
            lines.extend([
                "",
                gpu["name"],
                f"GPU load: {number(gpu['load'], '%')}",
                f"GPU temp: {number(gpu['temperature'], ' C')}",
                f"VRAM: {number(gpu['vram_used'], ' MiB')}",
            ])
        lines.extend(["", f"Updated {timestamp(snapshot['sampled'])}"])
    return "\n".join(lines) + "\n"


class Dashboard(BaseHTTPRequestHandler):
    snapshot = None

    def do_GET(self):
        path = urlsplit(self.path).path
        snapshot = self.snapshot
        if path == "/":
            body, content_type = render(snapshot), "text/html"
        elif path == "/api/status":
            body, content_type = json.dumps(snapshot), "application/json"
        elif path == "/kindle.txt":
            body, content_type = kindle_text(snapshot), "text/plain"
        elif path == "/kindle.png":
            if not snapshot or time.time() - snapshot["sampled"] > 15:
                snapshot = {}
            body, content_type = render_kindle(snapshot, HOST, HISTORY.series(time.time())), "image/png"
        else:
            self.send_error(404)
            return
        payload = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(200)
        if isinstance(body, str):
            content_type += "; charset=utf-8"
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Multivac LAN dashboard")
    parser.add_argument("--bind", default="127.0.0.1",
                        help="address to serve on; use the PC's LAN address so the Kindle can reach it")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--ups", default=UPS, help="NUT UPS name, as upsc takes it (default %(default)s)")
    args = parser.parse_args()
    UPS = args.ups
    HISTORY = History()
    with ThreadingHTTPServer((args.bind, args.port), Dashboard) as server:
        threading.Thread(target=collect, daemon=True).start()
        print(f"Dashboard serving http://{args.bind}:{server.server_port}/", flush=True)
        server.serve_forever()
