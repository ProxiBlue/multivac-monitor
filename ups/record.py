import json
import os
import signal
import socket
import time
from datetime import datetime
from pathlib import Path

STATE = Path(os.environ["STATE_DIRECTORY"])
LOG = STATE / "events.jsonl"
HEARTBEAT = STATE / "heartbeat"
# NUT name of the UPS (the [section] in /etc/nut/ups.conf) and where upsd listens.
UPS = os.environ.get("UPS_NAME", "multivac-ups")
UPSD = (os.environ.get("UPSD_HOST", "127.0.0.1"), int(os.environ.get("UPSD_PORT", "3493")))
# The driver refreshes every second; reading upsd twice as often sees every refresh.
POLL_SECONDS = 0.5
HEARTBEAT_SECONDS = 10
# Mains below this while the UPS stays on line is logged as a dip. 216 V is 230 V -6 %, the
# Australian standard's lower limit (AS 60038). On 120 V mains use about 108.
DIP_VOLTS = float(os.environ.get("DIP_VOLTS", "216"))
# The fault-voltage reading can stay low for a while after a recorded switch to battery.
FAULT_QUIET_SECONDS = 30

stopping = False


def stamp(epoch=None):
    moment = datetime.now() if epoch is None else datetime.fromtimestamp(epoch)
    return moment.astimezone().isoformat(timespec="seconds")


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def append(event, fields=None, **details):
    record = {"timestamp": stamp(), "event": event, **details}
    if fields and "input.voltage" in fields:
        record["input_voltage"] = fields["input.voltage"]
    with LOG.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


class Upsd:
    """Persistent upsd connection, so polling twice a second does not start a process each time."""

    def __init__(self):
        self.stream = None

    def close(self):
        if self.stream is not None:
            try:
                self.stream.close()
            except OSError:
                pass
        self.stream = None

    def read(self):
        """Return the UPS variables, or None when upsd or the driver has no current data."""
        try:
            if self.stream is None:
                connection = socket.create_connection(UPSD, timeout=3)
                self.stream = connection.makefile("rw", encoding="utf-8", newline="\n")
                connection.close()
            self.stream.write(f"LIST VAR {UPS}\n")
            self.stream.flush()
            fields = {}
            for line in self.stream:
                if line.startswith("ERR "):
                    return None
                if line.startswith("END LIST VAR"):
                    return fields
                parts = line.rstrip("\n").split(" ", 3)
                if len(parts) == 4 and parts[0] == "VAR":
                    fields[parts[2]] = parts[3].strip('"')
            raise OSError("upsd closed the connection")
        except OSError:
            self.close()
            return None


def status_of(fields):
    flags = (fields or {}).get("ups.status", "").split()
    if "OB" in flags:
        return "on_battery"
    if "OL" in flags:
        return "on_mains"
    return "unavailable"


def last_record():
    try:
        with LOG.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            stream.seek(max(0, stream.tell() - 8192))
            lines = stream.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return None


def repair_truncated_line():
    """A power cut mid-write leaves a partial line; end it so the next record parses."""
    try:
        with LOG.open("rb+") as stream:
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                return
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                stream.write(b"\n")
    except OSError:
        pass


def record_previous_run():
    """Log host_down when the last run ended without a clean stop and before this boot."""
    previous = last_record()
    if previous is None or previous.get("event") == "logger_stopped":
        return
    try:
        last_seen = datetime.fromisoformat(previous["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        last_seen = 0
    try:
        last_seen = max(last_seen, HEARTBEAT.stat().st_mtime)
    except OSError:
        pass
    booted = time.time() - float(Path("/proc/uptime").read_text().split()[0])
    if 0 < last_seen < booted:
        append("host_down", last_seen=stamp(last_seen), booted=stamp(booted), off_seconds=round(booted - last_seen))


def stop(signum, frame):
    global stopping
    stopping = True


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    repair_truncated_line()
    record_previous_run()
    append("logger_started", poll_seconds=POLL_SECONDS, dip_volts=DIP_VOLTS)
    upsd = Upsd()
    previous = None
    battery_started = None
    battery_ended = None
    dip = None
    fault_low = False
    last_mains_voltage = None
    beat = 0
    while not stopping:
        fields = upsd.read()
        status = status_of(fields)
        now = time.monotonic()
        volts = number((fields or {}).get("input.voltage"))

        if status != previous:
            details = {"previous_status": previous}
            if status == "on_mains" and battery_started is not None:
                details["observed_battery_seconds"] = round(now - battery_started, 1)
                battery_ended = now
            if status == "on_battery" and last_mains_voltage is not None:
                details["mains_before"] = last_mains_voltage
            if status == "on_battery" and dip is not None:
                # The dip became an outage; the battery record carries its lowest reading.
                details["dip_min_voltage"] = dip["min"]
                dip = None
            append(status, fields, **details)
            if status == "on_battery" and previous == "on_mains":
                battery_started = now
            elif status != "on_battery":
                battery_started = None
            previous = status

        if status == "on_mains" and volts is not None and volts < DIP_VOLTS:
            if dip is None:
                dip = {"started": time.time(), "monotonic": now, "min": volts}
            dip["min"] = min(dip["min"], volts)
        elif dip is not None and status == "on_mains":
            append("voltage_dip", fields, started=stamp(dip["started"]),
                   seconds=round(now - dip["monotonic"], 1), min_voltage=dip["min"])
            dip = None
        elif dip is not None:
            dip = None
        last_mains_voltage = volts if status == "on_mains" else None

        fault = number((fields or {}).get("input.voltage.fault"))
        low = status == "on_mains" and fault is not None and fault < DIP_VOLTS
        quiet = battery_ended is not None and now - battery_ended < FAULT_QUIET_SECONDS
        if low and not fault_low and dip is None and not quiet:
            append("fault_voltage", fields, fault_voltage=fault)
        fault_low = low

        if now - beat >= HEARTBEAT_SECONDS:
            try:
                HEARTBEAT.touch()
                beat = now
            except OSError:
                pass
        time.sleep(POLL_SECONDS)
    append("logger_stopped")


if __name__ == "__main__":
    main()
