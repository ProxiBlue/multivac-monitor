"""Power events for the last 30 days, read from the root UPS logger plus the pre-logger backfill."""
import json
from datetime import datetime
from pathlib import Path

LOGGER = Path("/var/lib/multivac-ups/events.jsonl")
BACKFILL = Path(__file__).resolve().parent / "backfill.jsonl"
WINDOW_DAYS = 30
# Battery runs shorter than this count as micro-outages.
MICRO_SECONDS = 60


def epoch(text):
    return datetime.fromisoformat(text).timestamp()


def records(path):
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
            row["_at"] = epoch(row["timestamp"])
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # a power cut can leave a partial line
        rows.append(row)
    return rows


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def incidents(rows):
    events, battery = [], None
    for row in sorted(rows, key=lambda item: item["_at"]):
        kind, at = row.get("event"), row["_at"]
        try:
            if kind == "on_battery" and battery is None:
                battery = {"kind": "battery", "start": at, "end": None, "seconds": None,
                           "confirmed": row.get("previous_status") == "on_mains", "host_down": False}
                events.append(battery)
            elif kind == "on_mains" and battery is not None:
                observed = number(row.get("observed_battery_seconds"))
                battery["end"] = at
                battery["seconds"] = observed if observed is not None else at - battery["start"]
                battery = None
            elif kind == "host_down":
                down = epoch(row["last_seen"])
                if battery is not None:
                    # The UPS did not hold: one incident, counted as a host power loss.
                    battery.update(end=down, seconds=down - battery["start"], host_down=True)
                    battery = None
                    continue
                events.append({"kind": "host", "start": down, "seconds": number(row.get("off_seconds")),
                               "note": row.get("note")})
            elif kind == "voltage_dip":
                events.append({"kind": "dip", "start": epoch(row["started"]), "seconds": number(row.get("seconds")),
                               "volts": number(row.get("min_voltage"))})
            elif kind == "fault_voltage":
                events.append({"kind": "fault", "start": at, "seconds": None,
                               "volts": number(row.get("fault_voltage"))})
        except (KeyError, TypeError, ValueError):
            continue
    return events


def classify(event):
    if event["kind"] == "battery":
        if event["end"] is None:
            return "active"
        if event["host_down"]:
            return "host"
        return "micro" if event["seconds"] < MICRO_SECONDS else "outage"
    if event["kind"] in ("dip", "fault"):
        return "dip"
    return "host"


def summary(now):
    logged = records(LOGGER)
    window = now - WINDOW_DAYS * 86400
    events = [event for event in incidents(records(BACKFILL) + logged)
              if event["start"] >= window or (event["kind"] == "battery" and event["end"] is None)]
    events.sort(key=lambda event: event["start"], reverse=True)
    for event in events:
        event["class"] = classify(event)
    counts = {name: 0 for name in ("micro", "outage", "dip", "host")}
    for event in events:
        if event["class"] == "active":
            counts["outage"] += 1
        else:
            counts[event["class"]] += 1
    outages = [event for event in events if event["class"] != "dip"]
    return {
        "window_days": WINDOW_DAYS,
        "events": events,
        "counts": counts,
        "last_outage": outages[0]["start"] if outages else None,
        "active": next((event for event in events if event["class"] == "active"), None),
        "logging_since": min((row["_at"] for row in logged), default=None),
        "poll_seconds": next((row.get("poll_seconds") for row in reversed(logged)
                              if row.get("event") == "logger_started"), None),
        "logger_available": LOGGER.exists(),
    }


def span(seconds):
    if seconds is None:
        return ""
    seconds = max(0.0, float(seconds))
    if seconds < 10:
        return f"{seconds:.1f} s"
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes = int(seconds) // 60
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m {int(seconds) % 60}s"


def ago(seconds):
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} d {seconds % 86400 // 3600} h ago"


def describe(event, now):
    """Return (what happened, how long) for one event line."""
    kind = event["class"]
    if kind == "active":
        prefix = "" if event["confirmed"] else "at least "
        return "ON BATTERY NOW", prefix + span(now - event["start"])
    if event["kind"] == "battery":
        label = "Micro-outage" if kind == "micro" else "Outage"
        if event["host_down"]:
            return "UPS ran out, host lost power", span(event["seconds"])
        return label + " (on battery)", span(event["seconds"])
    if event["kind"] == "dip":
        return f"Dip to {event['volts']:.0f} V", span(event["seconds"])
    if event["kind"] == "fault":
        return f"UPS fault reading {event['volts']:.0f} V", ""
    return "Host lost power", "off " + span(event["seconds"]) if event["seconds"] is not None else ""
