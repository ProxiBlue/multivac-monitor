from functools import lru_cache
from datetime import datetime
from io import BytesIO
from pathlib import Path
import math

from PIL import Image, ImageDraw, ImageFont

import power_events


FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
WIDTH, HEIGHT = 758, 1024
# Charts: one pixel column per hour, 30 days = 720 columns.
X0, COLUMNS = 19, 720
X1 = X0 + COLUMNS
INK, PEAK, GRID, FAINT = 0, 175, 120, 205


@lru_cache(maxsize=32)
def font(size, bold):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(FONT_DIR / name), size)


def numeric(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def percent(value):
    value = numeric(value)
    return f"{value:.0f}%" if value is not None else "—"


def render_kindle(snapshot, host, series=None):
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)

    def text(x, y, value, size, *, bold=False, fill=INK, anchor="lt", halo=False):
        extra = {"stroke_width": 3, "stroke_fill": 255} if halo else {}
        draw.text((x, y), value, font=font(size, bold), fill=fill, anchor=anchor, **extra)

    def width(value, size, bold=False):
        return draw.textlength(value, font=font(size, bold))

    def fit(value, size, room, bold=False):
        while len(value) > 1 and width(value, size, bold) > room:
            value = value[:-1]
        return value

    ups = snapshot.get("ups", {})
    power = snapshot.get("power", {})
    mode = power.get("mode", "unknown")
    gpu = next(iter(snapshot.get("gpu", [])), {})
    now = snapshot.get("sampled")

    # Header: host, power state and mains voltage in one line.
    draw.rectangle((0, 0, WIDTH, 62), fill=INK)
    text(X0, 13, host.upper(), 36, bold=True, fill=255)
    status = {"mains": "ON MAINS", "battery": "ON BATTERY"}.get(mode, "UPS UNAVAILABLE")
    voltage = numeric(ups.get("input.voltage"))
    if voltage is not None:
        status += f"  {voltage:.0f} V"
    if not snapshot:
        status = "WAITING FOR DATA"
    text(X1, 31, status, 22, bold=True, fill=255, anchor="rm")

    if series:
        chart(draw, text, width, series, "cpu", "CPU LOAD", 72, 220,
              percent(snapshot.get("cpu_load")), numeric(snapshot.get("cpu_temperature")))
        chart(draw, text, width, series, "gpu", "GPU LOAD", 330, 220,
              percent(gpu.get("load")), numeric(gpu.get("temperature")))
        date_axis(draw, text, series, 582)
        chart(draw, text, width, series, "ups_load", "UPS LOAD", 616, 46, percent(ups.get("ups.load")),
              events=power.get("events", []))
    else:
        text(WIDTH // 2, 380, "No usage history yet", 30, bold=True, anchor="mm")

    events_panel(draw, text, fit, width, power, now, 704, 982)

    text(X0, 1000, "black = hourly average · grey = busiest 5 minutes of the hour", 16)

    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def chart(draw, text, width, series, metric, label, top, height, now_text, temperature=None, events=None):
    small = height < 100
    head = 22 if small else 26
    if events is not None:
        head += 10  # room for outage markers above the plot
    plot_top = top + head
    bottom = plot_top + height
    start, step = series["start"], series["step"]
    cells = series[metric]

    # Gridlines: dotted at each midnight, solid on Mondays; dotted at 50%.
    for index in range(COLUMNS + 1):
        moment = datetime.fromtimestamp(start + index * step)
        if moment.hour == 0:
            x = X0 + index
            if moment.weekday() == 0:
                draw.line((x, plot_top, x, bottom), fill=GRID)
            else:
                for y in range(plot_top, bottom, 4):
                    draw.point((x, y), fill=GRID)
    middle = bottom - height // 2
    for x in range(X0, X1, 4):
        draw.point((x, middle), fill=GRID)

    def y_of(value):
        return bottom - round(height * min(100, max(0, value)) / 100)

    values = []
    for index, cell in enumerate(cells):
        if cell is None:
            continue
        average, peak = cell
        x = X0 + index
        if peak is not None:
            draw.line((x, bottom, x, y_of(peak)), fill=PEAK)
        if average is not None:
            draw.line((x, bottom, x, y_of(average)), fill=INK)
        values.append(cell)
    draw.line((X0, plot_top, X1, plot_top), fill=GRID)
    draw.line((X0, bottom, X1, bottom), fill=INK, width=2)
    if not small:
        text(X0 + 4, plot_top + 3, "100%", 14, halo=True)
        text(X0 + 4, middle, "50%", 14, anchor="lm", halo=True)

    # CPU before live recording started is estimated from load average: mark the switch.
    live_start = series.get("live_start")
    if metric == "cpu" and live_start and live_start > start:
        x = X0 + (live_start - start) // step
        for y in range(plot_top, bottom, 6):
            draw.line((x, y, x, y + 3), fill=INK, width=2)
        if x - X0 > 190:
            text(x - 6, plot_top + 4, "← load-average estimate", 14, anchor="rt", halo=True)

    if events:
        for event in events:
            if event.get("class") not in ("micro", "outage", "host", "active") or event["start"] < start:
                continue
            x = X0 + int((event["start"] - start) // step)
            draw.polygon(((x - 5, plot_top - 10), (x + 5, plot_top - 10), (x, plot_top - 2)), fill=INK)

    # Header: label, 30-day summary, current reading.
    size = 20 if small else 24
    text(X0, top, label, size, bold=True)
    right = now_text
    if temperature is not None:
        right += f"  {temperature:.0f}°C"
    text(X1, top, right, size, bold=True, anchor="rt")
    if values:
        averages = [average for average, _ in values if average is not None]
        peak = max(peak for _, peak in values if peak is not None)
        summary = f"30-day avg {sum(averages) / len(averages):.0f}% · peak {peak:.0f}%"
        first = series["first"].get(metric)
        if first and first - start > 86400:
            summary = "since " + datetime.fromtimestamp(first).strftime("%-d %b %H:%M") + " · " + summary
    else:
        summary = "no history yet"
    left_edge = X0 + width(label, size, True) + 16
    right_edge = X1 - width(right, size, True) - 16
    text((left_edge + right_edge) / 2, top + (3 if small else 4), summary, 16 if small else 18, anchor="mt")


def date_axis(draw, text, series, top):
    start, step = series["start"], series["step"]
    last = X0
    for index in range(COLUMNS + 1):
        moment = datetime.fromtimestamp(start + index * step)
        if moment.hour == 0 and moment.weekday() == 0:
            x = X0 + index
            label = moment.strftime("Mon %-d %b")
            anchor = "lt" if x < X0 + 50 else "rt" if x > X1 - 50 else "mt"
            draw.line((x, top - 4, x, top + 2), fill=INK, width=2)
            text(x, top + 5, label, 17, bold=True, anchor=anchor)
            last = x
    if X1 - last > 110:
        text(X1, top + 5, "now", 17, anchor="rt")


def events_panel(draw, text, fit, width, power, now, top, bottom):
    draw.rounded_rectangle((X0, top, X1, bottom), 16, outline=INK, width=3)
    draw.rounded_rectangle((X0, top, X1, top + 38), 16, fill=INK)
    draw.rectangle((X0, top + 22, X1, top + 38), fill=INK)
    text(X0 + 18, top + 9, "POWER EVENTS · 30 DAYS", 21, bold=True, fill=255)
    if "counts" not in power or now is None:
        text(WIDTH // 2, top + 120, "No event data", 28, bold=True, anchor="mt")
        return
    last = power.get("last_outage")
    head = "Last outage " + power_events.ago(now - last) if last else "No outages"
    text(X1 - 18, top + 11, head, 19, bold=True, fill=255, anchor="rt")

    counts = power["counts"]
    columns = (("micro", "MICRO"), ("outage", "OUTAGE"), ("dip", "DIP"), ("host", "HOST LOST"))
    span = X1 - X0
    for index, (key, label) in enumerate(columns):
        centre = X0 + span * (2 * index + 1) // 8
        text(centre, top + 46, str(counts[key]), 40, bold=True, anchor="mt")
        text(centre, top + 92, label, 16, bold=True, anchor="mt")
        if index:
            x = X0 + span * index // 4
            draw.line((x, top + 50, x, top + 108), fill=150, width=2)
    draw.line((X0 + 16, top + 118, X1 - 16, top + 118), fill=INK, width=2)

    events = power["events"]
    if not events:
        text(WIDTH // 2, top + 140, "No power events recorded", 22, bold=True, anchor="mt")
    rows = max(0, (bottom - top - 160) // 28)
    for row, event in enumerate(events[:rows]):
        y = top + 128 + row * 28
        what, length = power_events.describe(event, now)
        bold = event["class"] in ("active", "host", "outage")
        text(X0 + 18, y, datetime.fromtimestamp(event["start"]).strftime("%d %b %H:%M"), 20)
        text(X1 - 18, y, length, 20, bold=bold, anchor="rt")
        room = X1 - 18 - 190 - 16 - width(length, 20, bold)
        text(X0 + 190, y, fit(what, 20, room, bold), 20, bold=bold)
    since = power.get("logging_since")
    note = ("UPS logged since " + datetime.fromtimestamp(since).strftime("%d %b")
            + " · micro = under 1 min · ▼ on UPS load chart = outage"
            if since else "UPS event log unavailable")
    text(WIDTH // 2, bottom - 24, note, 15, anchor="mt")
