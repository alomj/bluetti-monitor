import asyncio
import csv
import fcntl
import gc
import json
import logging
import os
import plistlib
import re
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import objc
from AppKit import (
    NSApplication,
    NSAttributedString,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSImage,
    NSImageLeft,
    NSMenu,
    NSMenuItem,
    NSAlert,
    NSBeep,
    NSPanel,
    NSScreen,
    NSSound,
    NSTextField,
    NSVisualEffectView,
    NSMutableAttributedString,
    NSStatusBar,
    NSVariableStatusItemLength,
    NSWorkspace,
)
from bleak import BleakScanner
from bleak.exc import BleakError
from bluetti_bt_lib import DeviceReader, DeviceReaderConfig, build_device, recognize_device
from bluetti_bt_lib.registers import ReadableRegisters
from bluetti_bt_lib.utils.device_info import get_type_by_bt_name
from dashboard import TOAST_WIDTH, WIDTH, Dashboard, ToastView, bar_icon, toast_height
from Foundation import NSURL, NSAffineTransform, NSBundle, NSObject, NSTimer
from PyObjCTools import AppHelper

try:
    import UserNotifications as UN
except Exception:
    UN = None

APP_NAME = "Bluetti Monitor"
AGENT_LABEL = "local.bluetti-monitor"
SUPPORT = Path.home() / "Library" / "Application Support" / APP_NAME
CONFIG = SUPPORT / "config.json"
EVENTS = SUPPORT / "events.csv"
SAMPLES = SUPPORT / "samples.csv"
LOG = Path.home() / "Library" / "Logs" / f"{APP_NAME}.log"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"

DEFAULTS = {
    "poll_seconds": 60,
    "capacity_wh": None,
    "grid_voltage_threshold": 100,
    "bar_detail": True,
    "unreachable_alert_minutes": 10,
    "low_battery_alerts": [20, 10],
    "high_load_watts": 500,
    "voltage_range": [195, 250],
    "auto_connect": True,
    "alerts": {},
    "station": None,
}

CAPACITY_WH = {
    "AC2A": 204,
    "AC50B": 448,
    "AC60": 403,
    "AC60P": 504,
    "AC70": 768,
    "AC70P": 864,
    "AC180": 1152,
    "AC180P": 1440,
    "AC200L": 2048,
    "AC200M": 2048,
    "AC200PL": 2304,
    "EB3A": 268,
    "EL30V2": 288,
    "EL100V2": 1024,
    "EP500": 5100,
    "EP500P": 5100,
}

EXPERIMENTAL = {"PR200V2": "PR100V2"}
EXPERIMENTAL_NAME = re.compile("^(" + "|".join(EXPERIMENTAL) + r")(\d+)$")

INTERVALS = [(15, "15 seconds"), (30, "30 seconds"), (60, "1 minute"), (120, "2 minutes"), (300, "5 minutes")]

ALERTS = [
    ("outage", "Power outage and return"),
    ("low_battery", "Low battery during an outage"),
    ("high_load", "High load on battery"),
    ("ac_off", "AC output switched off"),
    ("lost_contact", "Lost contact with the station"),
    ("bluetooth", "Bluetooth problems"),
]

LOAD_LIMITS = [300, 500, 800, 1000, 1500]

ALIASES = [
    ("ac_input_voltage", "grid_p1_voltage"),
    ("ac_input_frequency", "grid_frequency"),
    ("ctrl_ac", "ac_output_on"),
    ("ctrl_dc", "dc_output_on"),
    ("ctrl_power_lifting", "power_lifting_on"),
    ("ctrl_eco_ac", "ctrl_eco"),
]

NEEDED = {
    "total_battery_percent",
    "dc_output_power",
    "ac_output_power",
    "dc_input_power",
    "ac_input_power",
    "ac_input_frequency",
    "ac_input_voltage",
    "ac_input_current",
    "ctrl_ac",
    "ctrl_dc",
    "ctrl_eco_ac",
    "ctrl_eco_dc",
    "ctrl_charging_mode",
    "ctrl_power_lifting",
    "grid_p1_voltage",
    "grid_frequency",
    "ac_output_on",
    "dc_output_on",
    "power_lifting_on",
    "ctrl_eco",
}

HEADERS = {
    "starting": "Starting…",
    "searching": "Searching for the station…",
    "offline": "Station not reachable",
    "bluetooth": "Bluetooth unavailable",
    "paused": "Monitoring paused",
    "unpaired": "No station selected",
    "error": "Something went wrong",
}

SYMBOLS = {
    "starting": "bolt",
    "searching": "bolt",
    "offline": "exclamationmark.triangle",
    "bluetooth": "exclamationmark.triangle",
    "paused": "pause.fill",
    "unpaired": "bolt",
    "error": "exclamationmark.triangle",
}


def load_config():
    config = dict(DEFAULTS)
    if CONFIG.exists():
        try:
            config.update(json.loads(CONFIG.read_text()))
        except (OSError, ValueError):
            logging.exception("config unreadable, using defaults")
    return config


def save_config(config):
    SUPPORT.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(config, indent=2))


def read_events():
    if not EVENTS.exists():
        return []
    rows = []
    with EVENTS.open(newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                rows.append(
                    {
                        "time": float(row["time"]),
                        "event": row["event"],
                        "exact": row["exact"] == "1",
                    }
                )
            except (KeyError, ValueError, TypeError):
                continue
    return rows


def append_event(moment, event, soc, exact):
    SUPPORT.mkdir(parents=True, exist_ok=True)
    fresh = not EVENTS.exists()
    with EVENTS.open("a", newline="") as handle:
        writer = csv.writer(handle)
        if fresh:
            writer.writerow(["time", "iso", "event", "soc", "exact"])
        writer.writerow(
            [
                f"{moment:.0f}",
                datetime.fromtimestamp(moment).isoformat(timespec="seconds"),
                event,
                "" if soc is None else soc,
                "1" if exact else "0",
            ]
        )


def model_of(name):
    kind = get_type_by_bt_name(name)
    if kind:
        return kind, kind
    match = EXPERIMENTAL_NAME.match(name or "")
    if match:
        return match[1], EXPERIMENTAL[match[1]]
    return None, None


def station_label(station):
    if not station:
        return ""
    name = station["name"]
    kind = station.get("type") or model_of(name)[0] or ""
    serial = name[len(kind):] if kind and name.startswith(kind) else ""
    label = f"{kind} · {serial}" if serial else name
    return label + " · experimental" if kind in EXPERIMENTAL else label


def load_samples(since):
    if not SAMPLES.exists():
        return []
    rows = []
    with SAMPLES.open(newline="") as handle:
        for row in csv.reader(handle):
            try:
                moment = float(row[0])
                if moment >= since:
                    rows.append((moment, row[1] == "1"))
            except (IndexError, ValueError):
                continue
    return rows


def append_sample(moment, grid, soc):
    SUPPORT.mkdir(parents=True, exist_ok=True)
    with SAMPLES.open("a", newline="") as handle:
        csv.writer(handle).writerow([f"{moment:.0f}", "1" if grid else "0", "" if soc is None else soc])


def prune_samples(keep=8 * 86400):
    if not SAMPLES.exists():
        return
    cutoff = time.time() - keep
    rows = [row for row in csv.reader(SAMPLES.open(newline="")) if row]
    kept = []
    for row in rows:
        try:
            if float(row[0]) >= cutoff:
                kept.append(row)
        except ValueError:
            continue
    if len(kept) != len(rows):
        with SAMPLES.open("w", newline="") as handle:
            csv.writer(handle).writerows(kept)


def build_timeline(samples, now, gap_limit, span=86400):
    start = now - span
    segments = []
    for index, (moment, grid) in enumerate(samples):
        following = samples[index + 1][0] if index + 1 < len(samples) else now
        end = min(following, moment + gap_limit)
        if end <= start:
            continue
        begin = max(moment, start)
        if segments and segments[-1][2] == grid and begin - segments[-1][1] < 2:
            segments[-1][1] = end
        else:
            segments.append([begin, end, grid])
    outages = [segment for segment in segments if not segment[2]]
    if outages:
        total = sum(end - begin for begin, end, _ in outages)
        summary = f"{len(outages)} {'outage' if len(outages) == 1 else 'outages'} · {fmt_duration(total)}"
    elif segments:
        summary = "No outages seen"
    else:
        summary = "No data yet"
    ticks = []
    first = datetime.fromtimestamp(start)
    hour = first.replace(minute=0, second=0, microsecond=0).timestamp()
    while hour <= now:
        stamp = datetime.fromtimestamp(hour)
        share = (hour - start) / span
        if stamp.hour % 6 == 0 and 0.04 <= share <= 0.9:
            ticks.append((share, stamp.strftime("%H:%M")))
        hour += 3600
    return {
        "segments": [((begin - start) / span, (end - start) / span, grid) for begin, end, grid in segments],
        "summary": summary,
        "alert": bool(outages),
        "ticks": ticks + [(1.0, "now")],
    }


def pair_outages(events):
    outages = []
    start = None
    for event in events:
        if event["event"] == "grid_off":
            if start is None:
                start = event
        elif event["event"] == "grid_on" and start is not None:
            outages.append((start, event))
            start = None
    if start is not None:
        outages.append((start, None))
    return outages


def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "under 1 min"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min"


def fmt_short(seconds):
    minutes = max(0, int(seconds)) // 60
    if minutes < 60:
        return f"{minutes}m"
    return f"{minutes // 60}h {minutes % 60:02d}m"


def fmt_moment(moment, exact=True):
    stamp = datetime.fromtimestamp(moment)
    prefix = "" if exact else "~"
    if stamp.date() == datetime.now().date():
        return prefix + stamp.strftime("%H:%M")
    return prefix + stamp.strftime("%b %-d, %H:%M")


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def grid_state(data, threshold):
    voltage = number(data.get("ac_input_voltage"))
    if voltage is not None:
        return voltage >= threshold
    power = number(data.get("ac_input_power"))
    if power is not None:
        return power > 0
    return None


def capacity_of(config):
    if config.get("capacity_wh"):
        return config["capacity_wh"]
    station = config.get("station") or {}
    return CAPACITY_WH.get(station.get("type"))


def parse_number(text, unit, low, high):
    text = text.strip().lower().replace(unit, "").replace(",", ".").strip()
    if not text:
        return None
    value = int(float(text))
    if not low <= value <= high:
        raise ValueError(text)
    return value


def parse_capacity(text):
    return parse_number(text, "wh", 50, 100000)


def load_of(data):
    return (number(data.get("ac_output_power")) or 0) + (number(data.get("dc_output_power")) or 0)


def seconds_left(data, capacity_wh):
    soc = number(data.get("total_battery_percent"))
    if soc is None or not capacity_wh:
        return None
    drain = (number(data.get("ac_output_power")) or 0) + (number(data.get("dc_output_power")) or 0)
    drain -= number(data.get("dc_input_power")) or 0
    if drain < 5:
        return None
    return soc / 100 * capacity_wh * 0.9 / drain * 3600


def plan_registers(device, span):
    fields = sorted((field for field in device.fields if field.name in NEEDED), key=lambda field: field.address)
    groups = []
    for field in fields:
        end = field.address + field.size
        if groups and end - groups[-1][0] <= span:
            groups[-1][1] = max(groups[-1][1], end)
        else:
            groups.append([field.address, end])
    return [ReadableRegisters(start, end - start) for start, end in groups]


class Monitor:
    def __init__(self, config, on_change, notify, restart=None):
        self.config = config
        self.on_change = on_change
        self.notify = notify
        self.restart = restart
        self.may_restart = "--recovered" not in sys.argv
        self.bluetooth_strikes = 0
        self.bluetooth_alerted = False
        self.lost_since = None
        self.lost_alerted = False
        self.low_alerted = set()
        self.load_alerted = False
        self.resume_due = False
        self.paused = False
        self.reader = None
        self.readings = 0
        self.loop = None
        self.signal = None
        self.samples = deque(load_samples(time.time() - 90000))
        self.wanted = set()
        self.plans = []
        self.plan = 0
        self.lock = threading.Lock()
        self.commands = deque()
        self.state = {
            "status": "starting",
            "message": "",
            "nearby": [],
            "scanning": False,
            "data": None,
            "read_at": None,
            "grid": None,
            "grid_since": None,
            "grid_since_exact": False,
            "failures": 0,
        }

    def snapshot(self):
        with self.lock:
            return dict(self.state, samples=list(self.samples))

    def start(self):
        threading.Thread(target=self.thread, daemon=True, name="bluetti").start()

    def poke(self):
        try:
            if self.loop is not None:
                self.loop.call_soon_threadsafe(self.signal.set)
        except RuntimeError:
            pass

    def update(self, **changes):
        with self.lock:
            self.state.update(changes)
        self.on_change()

    def thread(self):
        while True:
            try:
                asyncio.run(self.run())
            except Exception:
                logging.exception("worker stopped, restarting")
                time.sleep(5)

    async def pause_for(self, seconds):
        try:
            await asyncio.wait_for(self.signal.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        self.signal.clear()

    def ask(self, *command):
        self.commands.append(command)
        self.poke()

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self.signal = asyncio.Event()
        while True:
            found = False
            cycle = time.time()
            try:
                while self.commands:
                    await self.handle(self.commands.popleft())
                if self.paused:
                    self.update(status="paused", message="")
                elif self.config.get("station"):
                    await self.poll()
                elif self.config.get("auto_connect", True):
                    found = await self.discover()
                else:
                    self.update(status="unpaired", message="Pick one under Station in the menu.")
            except BleakError as error:
                logging.warning("bluetooth: %s", error)
                self.bluetooth_down(error)
            except Exception as error:
                logging.exception("cycle failed")
                self.update(status="error", message=str(error))
            if not found and not self.commands:
                self.signal.clear()
                wanted = 3600 if self.paused else self.config["poll_seconds"]
                began = time.time()
                await self.pause_for(wanted)
                waited = time.time() - began
                if waited > wanted * 1.3 + 5:
                    logging.warning("waited %.0f s, wanted %s s (cycle before it took %.1f s)", waited, wanted, began - cycle)

    async def handle(self, command):
        kind = command[0]
        if kind == "scan":
            await self.scan()
        elif kind == "select":
            if not await self.adopt(command[1], command[2]):
                self.notify("Couldn't connect", f"{command[1]} did not answer. Close the Bluetti phone app if it is connected.")
        elif kind == "forget":
            await self.release()
            self.config["station"] = None
            self.config["auto_connect"] = False
            save_config(self.config)
            self.update(data=None, read_at=None, grid=None, grid_since=None, failures=0)

    async def scan(self):
        self.update(scanning=True)
        try:
            found = await BleakScanner.discover(timeout=8, return_adv=True)
        finally:
            self.update(scanning=False)
        candidates = []
        for address, (device, advertisement) in found.items():
            name = device.name or advertisement.local_name
            if name and model_of(name)[0]:
                candidates.append((advertisement.rssi, name, address))
        candidates.sort(reverse=True)
        logging.info("scan saw %d devices, %d Bluetti", len(found), len(candidates))
        self.update(nearby=[(name, address, rssi) for rssi, name, address in candidates])
        return candidates

    async def adopt(self, name, address):
        self.update(status="searching", message=f"Connecting to {name}…")
        kind, layout = model_of(name)
        if kind in EXPERIMENTAL:
            encrypted = await self.probe(address, layout)
        else:
            recognized = await recognize_device(address, asyncio.Future)
            encrypted = None if recognized is None else bool(recognized.encrypted)
        if encrypted is None:
            self.update(message=f"{name} did not answer. Close the Bluetti phone app if it is connected.")
            return False
        logging.info("connected to %s, read as %s, encrypted=%s", kind, layout, encrypted)
        await self.release()
        self.config["station"] = {
            "address": address,
            "name": name,
            "type": kind,
            "layout": layout,
            "encrypted": encrypted,
        }
        self.config["auto_connect"] = True
        save_config(self.config)
        self.update(data=None, read_at=None, grid=None, grid_since=None, failures=0)
        return True

    async def probe(self, address, layout):
        device = build_device(layout + "0")
        for encrypted in (True, False):
            reader = DeviceReader(
                address,
                device,
                asyncio.Future,
                DeviceReaderConfig(timeout=15 if encrypted else 8, use_encryption=encrypted),
                asyncio.Lock(),
            )
            data = await reader.read(device.get_device_type_registers())
            if data:
                logging.info("experimental station answered (encrypted=%s): %s", encrypted, data)
                return encrypted
        return None

    async def discover(self):
        if self.snapshot()["status"] != "searching":
            self.update(status="searching", message="")
        candidates = await self.scan()
        if not candidates:
            self.update(message="None in range. Close the Bluetti phone app if it is connected.")
            return False
        rssi, name, address = candidates[0]
        return await self.adopt(name, address)

    async def poll(self):
        station = self.config["station"]
        if self.reader is None:
            layout = station.get("layout")
            device = build_device(layout + "0" if layout else station["name"])
            if device is None:
                raise RuntimeError(f"Unsupported station {station['name']}")
            self.reader = DeviceReader(
                station["address"],
                device,
                asyncio.Future,
                DeviceReaderConfig(timeout=40, use_encryption=station["encrypted"]),
                asyncio.Lock(),
            )
            self.wanted = {field.name for field in device.fields if field.name in NEEDED}
            self.plans = [plan_registers(device, 30 if station["encrypted"] else 7), plan_registers(device, 1)]
            self.plan = 0
            logging.info("read plan: %s", self.plans[0])
        data = await self.reader.read(self.plans[self.plan])
        if data and self.plan == 0 and not self.wanted <= set(data):
            logging.warning("grouped read missed %s, reading fields one by one", sorted(self.wanted - set(data)))
            self.plan = 1
            data = await self.reader.read(self.plans[1]) or data
        if data:
            self.apply(data)
            return
        failures = self.snapshot()["failures"] + 1
        logging.warning("read failed (%d in a row)", failures)
        found = await BleakScanner.discover(timeout=6, return_adv=True)
        named = {}
        for address, (device, advertisement) in found.items():
            name = device.name or advertisement.local_name
            if name:
                named[address] = (name, advertisement.rssi)
        bluetti = {address: entry for address, entry in named.items() if model_of(entry[0])[0]}
        logging.warning("scan saw %d devices, %d named, Bluetti: %s", len(found), len(named), bluetti or "none")
        moved = [address for address, entry in bluetti.items() if entry[0] == station["name"]]
        if station["address"] in bluetti:
            message = "Station is in range but did not answer."
        elif moved:
            logging.warning("station now answers at %s, updating", moved[0])
            station["address"] = moved[0]
            save_config(self.config)
            self.reader = None
            message = "Reconnecting…"
        elif not found:
            message = "Bluetooth scan found nothing at all. Try turning Bluetooth off and on."
        else:
            message = "Not broadcasting: switched off, out of range, or the Bluetti phone app is connected."
        await self.release()
        if failures >= 4 and found and self.may_restart and self.restart is not None:
            logging.warning("station still invisible after %d tries, restarting the app once", failures)
            self.may_restart = False
            self.restart()
        if failures >= 3:
            self.update(status="offline", message=message, failures=failures)
        else:
            self.update(failures=failures)
        self.contact_lost(time.time())

    def alert(self, kind, title, body):
        if (self.config.get("alerts") or {}).get(kind, True):
            self.notify(title, body)
            return True
        logging.info("alert muted (%s): %s", kind, title)
        return False

    def bluetooth_down(self, error):
        reason = getattr(getattr(error, "reason", None), "name", "")
        self.bluetooth_strikes += 1
        title = None
        if reason == "POWERED_OFF":
            title, body = "Bluetooth is off", "Turn Bluetooth back on so Bluetti Monitor can watch the station."
        elif reason.startswith("DENIED"):
            title = "Bluetooth access is blocked"
            body = "Allow Bluetti Monitor in System Settings → Privacy & Security → Bluetooth."
        elif reason == "NO_BLUETOOTH":
            title, body = "No Bluetooth on this Mac", "Bluetti Monitor needs Bluetooth to read the station."
        elif self.bluetooth_strikes >= 3:
            title, body = "Bluetooth is unavailable", "Bluetti Monitor can't reach the station until Bluetooth works again."
        self.update(status="bluetooth", message=body if title else "Waiting for Bluetooth…")
        if title and not self.bluetooth_alerted:
            self.bluetooth_alerted = True
            if self.alert("bluetooth", title, body):
                self.resume_due = True

    def contact_lost(self, now):
        if self.lost_since is None:
            self.lost_since = now
        limit = self.config.get("unreachable_alert_minutes") or 0
        if limit and not self.lost_alerted and now - self.lost_since >= limit * 60:
            self.lost_alerted = True
            body = f"No reading for {fmt_duration(now - self.lost_since)}. Outages won't be noticed until it is back in range."
            if self.alert("lost_contact", "Lost contact with the station", body):
                self.resume_due = True

    def contact_back(self, data, grid):
        alerted, self.resume_due = self.resume_due, False
        self.bluetooth_strikes = 0
        self.bluetooth_alerted = False
        self.lost_since = None
        self.lost_alerted = False
        if alerted:
            soc = data.get("total_battery_percent")
            state = "" if grid is None else (" Grid power is on." if grid else " Grid power is off.")
            self.notify("Monitoring resumed", f"Back in contact with the station. Battery {soc}%." + state)

    def watch_levels(self, previous, data, grid):
        before, after = (previous or {}).get("ctrl_ac"), data.get("ctrl_ac")
        if before is True and after is False:
            self.alert("ac_off", "AC output switched off", "Devices plugged into the Bluetti have no power now.")
        limit = self.config.get("high_load_watts") or 0
        load = load_of(data)
        if grid is False and limit and load >= limit:
            if not self.load_alerted:
                self.load_alerted = True
                body = f"Devices are drawing {load:.0f} W from the battery, above your {limit} W limit."
                left = seconds_left(data, capacity_of(self.config))
                if left:
                    body += f" About {fmt_duration(left)} left at this load."
                self.alert("high_load", "High load on battery", body)
        elif grid is not False or load < limit * 0.8:
            self.load_alerted = False
        soc = number(data.get("total_battery_percent"))
        if grid is not False or soc is None:
            self.low_alerted.clear()
            return
        crossed = {level for level in self.config.get("low_battery_alerts") or [] if soc <= level}
        if crossed - self.low_alerted:
            self.low_alerted |= crossed
            body = f"The Bluetti is at {soc:.0f}% and still on battery."
            left = seconds_left(data, capacity_of(self.config))
            if left:
                body += f" About {fmt_duration(left)} left at this load."
            self.alert("low_battery", "Battery is getting low", body)

    async def release(self):
        reader, self.reader = self.reader, None
        client = getattr(reader, "client", None)
        if client is not None:
            try:
                await asyncio.wait_for(client.disconnect(), 5)
            except Exception as error:
                logging.info("disconnect during cleanup: %r", error)
        del reader, client
        gc.collect()

    def apply(self, data):
        now = time.time()
        self.may_restart = True
        clean = {key: getattr(value, "name", value) for key, value in data.items()}
        for target, source in ALIASES:
            if target not in clean and source in clean:
                clean[target] = clean[source]
        previous = self.snapshot()
        merged = {**(previous["data"] or {}), **clean}
        self.readings += 1
        if self.readings == 1 and "--test-relaunch" in sys.argv and self.restart is not None:
            self.restart()
        if self.readings == 1 and "--test-scan" in sys.argv:
            self.commands.append(("scan",))
        if self.readings <= 12 or self.readings % 60 == 0:
            logging.info("reading %d: %s", self.readings, {k: str(v) for k, v in merged.items()})
        changes = {"status": "ok", "message": "", "data": merged, "read_at": now, "failures": 0}
        grid = grid_state(merged, self.config["grid_voltage_threshold"])
        self.contact_back(merged, grid)
        if grid is not None:
            append_sample(now, grid, merged.get("total_battery_percent"))
            with self.lock:
                self.samples.append((now, grid))
                while self.samples and self.samples[0][0] < now - 90000:
                    self.samples.popleft()
            changes["grid"] = grid
            if previous["grid"] is None:
                events = read_events()
                last = events[-1] if events else None
                last_on = last["event"] == "grid_on" if last else True
                if last_on == grid:
                    if last:
                        changes["grid_since"] = last["time"]
                        changes["grid_since_exact"] = last["exact"]
                else:
                    self.transition(grid, now, False, merged, changes)
            elif grid != previous["grid"]:
                limit = self.config["poll_seconds"] + 45
                exact = previous["read_at"] is not None and now - previous["read_at"] < limit
                self.transition(grid, now, exact, merged, changes)
        self.watch_levels(previous["data"], merged, grid)
        self.update(**changes)

    def transition(self, grid, now, exact, data, changes):
        soc = data.get("total_battery_percent")
        events = read_events()
        append_event(now, "grid_on" if grid else "grid_off", soc, exact)
        changes["grid_since"] = now
        changes["grid_since_exact"] = exact
        battery = "" if soc is None else f" Battery {soc}%."
        if grid:
            body = "Grid power is back."
            if events and events[-1]["event"] == "grid_off":
                about = "" if exact and events[-1]["exact"] else "about "
                body = f"The outage lasted {about}{fmt_duration(now - events[-1]['time'])}."
            logging.info("grid ON (exact=%s)", exact)
            self.alert("outage", "Power is back", body + battery)
        else:
            body = "The Bluetti is running on battery."
            left = seconds_left(data, capacity_of(self.config))
            if left:
                battery += f" About {fmt_duration(left)} left at this load."
            limit = self.config.get("high_load_watts") or 0
            heavy = limit and load_of(data) >= limit and (self.config.get("alerts") or {}).get("high_load", True)
            if heavy:
                battery += f" The load is {load_of(data):.0f} W, above your {limit} W limit."
            logging.info("grid OFF (exact=%s)", exact)
            if self.alert("outage", "Power is out", body + battery) and heavy:
                self.load_alerted = True


def make_delegate():
    if UN is None:
        return None

    class NotificationDelegate(
        NSObject, protocols=[objc.protocolNamed("UNUserNotificationCenterDelegate")]
    ):
        def userNotificationCenter_willPresentNotification_withCompletionHandler_(
            self, center, notification, handler
        ):
            handler(UN.UNNotificationPresentationOptionBanner | UN.UNNotificationPresentationOptionSound)

    return NotificationDelegate.alloc().init()


TOAST_STYLES = {
    "Power is out": ("bad", ["bolt.slash.fill"]),
    "Power is back": ("good", ["bolt.fill"]),
    "Monitoring resumed": ("good", ["checkmark.circle.fill"]),
    "Test notification": ("blue", ["bell.fill"]),
}


class Toast:
    def __init__(self):
        self.panel = None
        self.view = None
        self.turn = 0

    def show(self, title, body):
        mood, symbols = TOAST_STYLES.get(title, ("warn", ["exclamationmark.triangle.fill"]))
        height = toast_height(title, body)
        if self.panel is None:
            self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                ((0, 0), (TOAST_WIDTH, height)), 1 << 7, 2, False
            )
            self.panel.setLevel_(25)
            self.panel.setOpaque_(False)
            self.panel.setBackgroundColor_(NSColor.clearColor())
            self.panel.setHasShadow_(True)
            self.panel.setHidesOnDeactivate_(False)
            self.panel.setReleasedWhenClosed_(False)
            self.panel.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))
        frame = ((0, 0), (TOAST_WIDTH, height))
        backdrop = NSVisualEffectView.alloc().initWithFrame_(frame)
        backdrop.setMaterial_(6)
        backdrop.setBlendingMode_(0)
        backdrop.setState_(1)
        backdrop.setWantsLayer_(True)
        backdrop.layer().setCornerRadius_(16.0)
        backdrop.layer().setMasksToBounds_(True)
        self.view = ToastView.alloc().initWithFrame_(frame)
        self.view.content = (title, body, mood, symbols)
        self.view.on_click = self.hide
        backdrop.addSubview_(self.view)
        self.panel.setContentView_(backdrop)
        screen = NSScreen.mainScreen() or NSScreen.screens()[0]
        area = screen.visibleFrame()
        origin = (area.origin.x + area.size.width - TOAST_WIDTH - 16, area.origin.y + area.size.height - height - 12)
        self.panel.setFrame_display_((origin, (TOAST_WIDTH, height)), True)
        self.panel.invalidateShadow()
        self.panel.orderFrontRegardless()
        sound = NSSound.soundNamed_("Glass")
        if sound is not None:
            sound.play()
        self.turn += 1
        AppHelper.callLater(20 if title == "Power is out" else 10, self.expire, self.turn)

    def expire(self, turn):
        if turn == self.turn:
            self.hide()

    def hide(self):
        if self.panel is not None:
            self.panel.orderOut_(None)


class Notifier:
    def __init__(self, on_change=None):
        self.center = None
        self.delegate = None
        self.status = None
        self.on_change = on_change
        self.toast = Toast()
        if UN is None:
            return
        try:
            self.center = UN.UNUserNotificationCenter.currentNotificationCenter()
            self.delegate = make_delegate()
            self.center.setDelegate_(self.delegate)
            self.center.requestAuthorizationWithOptions_completionHandler_(
                UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound, self.authorized
            )
        except Exception:
            logging.exception("notification centre unavailable")
            self.center = None

    @property
    def native(self):
        return self.status in (2, 3)

    def authorized(self, granted, error):
        logging.info("macOS notifications allowed=%s", bool(granted))
        self.refresh()

    def refresh(self):
        if self.center is not None:
            self.center.getNotificationSettingsWithCompletionHandler_(self.learned)

    def learned(self, settings):
        status = int(settings.authorizationStatus())
        if status != self.status:
            self.status = status
            logging.info("macOS notification permission status=%s", status)
            if self.on_change is not None:
                self.on_change()

    def delivered(self, error):
        if error is not None:
            logging.warning("notification not delivered: %s", error)

    def send(self, title, body):
        logging.info("notify: %s | %s", title, body)
        if self.center is None:
            self.banner(title, body)
            return

        def decide(settings):
            self.learned(settings)
            if self.native:
                self.post(title, body)
            else:
                self.banner(title, body)

        try:
            self.center.getNotificationSettingsWithCompletionHandler_(decide)
        except Exception:
            logging.exception("could not check notification permission")
            self.banner(title, body)

    def post(self, title, body):
        try:
            content = UN.UNMutableNotificationContent.alloc().init()
            content.setTitle_(title)
            content.setBody_(body)
            content.setSound_(UN.UNNotificationSound.defaultSound())
            request = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(
                f"bluetti-{time.time():.0f}", content, None
            )
            self.center.addNotificationRequest_withCompletionHandler_(request, self.delivered)
            logging.info("sent as a macOS notification")
        except Exception:
            logging.exception("notification failed, showing a banner")
            self.banner(title, body)

    def banner(self, title, body):
        logging.info("shown as the app's own banner")
        AppHelper.callAfter(self.toast.show, title, body)


class Controller(NSObject):
    def init(self):
        self = objc.super(Controller, self).init()
        if self is None:
            return None
        self.config = load_config()
        self.monitor = None
        self.notifier = None
        self.items = {}
        self.icons = {}
        self.current = None
        self.shown = None
        self.events_stamp = None
        self.build()
        return self

    @objc.python_method
    def add(self, menu, key, title, action=None, icon=None):
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
        if action is not None:
            item.setTarget_(self)
        if icon:
            item.setImage_(NSImage.imageWithSystemSymbolName_accessibilityDescription_(icon, None))
            self.icons[key] = icon
        menu.addItem_(item)
        self.items[key] = item
        return item

    @objc.python_method
    def submenu(self, item):
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        item.setSubmenu_(menu)
        return menu

    @objc.python_method
    def build(self):
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self.item.button().setImagePosition_(NSImageLeft)
        self.menu = NSMenu.alloc().init()
        self.menu.setAutoenablesItems_(False)
        self.dashboard = Dashboard.alloc().initWithFrame_(((0, 0), (WIDTH, 80)))
        card = NSMenuItem.alloc().init()
        card.setView_(self.dashboard)
        self.menu.addItem_(card)
        self.menu.addItem_(NSMenuItem.separatorItem())
        history = self.add(self.menu, "history", "Recent outages", icon="clock.arrow.circlepath")
        self.history = self.submenu(history)
        self.add(self.menu, "pause", "Pause monitoring", "togglePause:", "pause.circle")
        station = self.add(self.menu, "station", "Station", icon="antenna.radiowaves.left.and.right")
        self.stations = self.submenu(station)
        self.stations_stamp = None
        panel = self.submenu(self.add(self.menu, "settings", "Settings", icon="gearshape"))
        every = self.submenu(self.add(panel, "every", "Check every", icon="timer"))
        self.interval_items = []
        for seconds, title in INTERVALS:
            item = self.add(every, f"every-{seconds}", title, "setInterval:")
            item.setTag_(seconds)
            self.interval_items.append(item)
        alerts = self.submenu(self.add(panel, "alerts", "Alerts", icon="bell"))
        self.add(alerts, "native-note", "macOS notifications are off, using the app's own banner").setEnabled_(False)
        self.add(alerts, "native-open", "Open notification settings…", "openNotificationSettings:")
        self.native_divider = NSMenuItem.separatorItem()
        alerts.addItem_(self.native_divider)
        self.alert_items = {}
        for key, title in ALERTS:
            item = self.add(alerts, f"alert-{key}", title, "toggleAlert:")
            item.setRepresentedObject_(key)
            self.alert_items[key] = item
        limits = self.submenu(self.add(alerts, "limit", "Load limit"))
        self.limit_items = []
        for watts in LOAD_LIMITS:
            item = self.add(limits, f"limit-{watts}", f"{watts} W", "setLoadLimit:")
            item.setTag_(watts)
            self.limit_items.append(item)
        limits.addItem_(NSMenuItem.separatorItem())
        self.add(limits, "limit-custom", "Custom…", "editLoadLimit:")
        alerts.addItem_(NSMenuItem.separatorItem())
        self.add(alerts, "test", "Send test notification", "testNotification:")
        self.add(panel, "capacity", "Battery capacity…", "editCapacity:", "battery.100percent")
        self.add(panel, "detail", "Show load in menu bar", "toggleDetail:", "gauge.with.dots.needle.33percent")
        self.add(panel, "login", "Start at login", "toggleLogin:", "power")
        panel.addItem_(NSMenuItem.separatorItem())
        self.add(panel, "refresh", "Refresh now", "refresh:", "arrow.clockwise")
        self.add(panel, "log", "Open log", "openLog:", "doc.text")
        self.menu.addItem_(NSMenuItem.separatorItem())
        self.add(self.menu, "quit", f"Quit {APP_NAME}", "quit:")
        self.menu.setDelegate_(self)
        self.item.setMenu_(self.menu)

    def applicationDidFinishLaunching_(self, notification):
        self.notifier = Notifier(self.changed)
        self.monitor = Monitor(self.config, self.changed, self.notifier.send, self.restart)
        self.render()
        self.monitor.start()
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self, "woke:", "NSWorkspaceDidWakeNotification", None
        )
        if "--notify-test" in sys.argv:
            threading.Timer(
                3, self.notifier.send, ("Test notification", "This is how an outage alert will look.")
            ).start()
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            20.0, self, "tick:", None, True
        )

    def woke_(self, notification):
        logging.info("system woke")
        if self.monitor is not None:
            threading.Timer(5, self.monitor.poke).start()

    @objc.python_method
    def restart(self):
        AppHelper.callAfter(self.relaunch)

    @objc.python_method
    def relaunch(self):
        logging.info("relaunching")
        bundle = str(NSBundle.mainBundle().bundlePath())
        subprocess.Popen(
            ["/bin/sh", "-c", 'sleep 1; exec /usr/bin/open -g "$0" --args --recovered', bundle],
            start_new_session=True,
        )
        NSApplication.sharedApplication().terminate_(None)

    def menuWillOpen_(self, menu):
        if self.monitor is None:
            return
        if self.notifier is not None:
            self.notifier.refresh()
        if not self.config.get("station"):
            self.monitor.ask("scan")
            return
        read_at = self.monitor.snapshot()["read_at"]
        if read_at is None or time.time() - read_at > 15:
            self.monitor.poke()

    @objc.python_method
    def changed(self):
        AppHelper.callAfter(self.render)

    def tick_(self, timer):
        self.render()

    def refresh_(self, sender):
        self.monitor.poke()

    def togglePause_(self, sender):
        self.monitor.paused = not self.monitor.paused
        self.monitor.poke()
        self.render()

    def toggleLogin_(self, sender):
        if AGENT.exists():
            AGENT.unlink()
        else:
            AGENT.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "Label": AGENT_LABEL,
                "ProgramArguments": ["/usr/bin/open", "-g", str(NSBundle.mainBundle().bundlePath())],
                "RunAtLoad": True,
            }
            AGENT.write_bytes(plistlib.dumps(payload))
        self.render()

    def setInterval_(self, sender):
        self.config["poll_seconds"] = int(sender.tag())
        save_config(self.config)
        if self.monitor is not None:
            self.monitor.poke()
        self.render()

    def toggleAlert_(self, sender):
        key = str(sender.representedObject())
        alerts = dict(self.config.get("alerts") or {})
        alerts[key] = not alerts.get(key, True)
        self.config["alerts"] = alerts
        save_config(self.config)
        self.render()

    @objc.python_method
    def number_box(self, title, hint, current, placeholder):
        box = NSAlert.alloc().init()
        box.setMessageText_(title)
        box.setInformativeText_(hint)
        field = NSTextField.alloc().initWithFrame_(((0, 0), (230, 24)))
        field.setStringValue_("" if current is None else str(current))
        field.setPlaceholderString_(placeholder)
        box.setAccessoryView_(field)
        box.addButtonWithTitle_("Save")
        box.addButtonWithTitle_("Cancel")
        box.window().setInitialFirstResponder_(field)
        return box, field

    @objc.python_method
    def capacity_box(self):
        station = self.config.get("station") or {}
        default = CAPACITY_WH.get(station.get("type"))
        hint = "Rated capacity in watt-hours. It is used for the time-left estimate during an outage."
        if default:
            hint += f" Leave it empty to use {default} Wh, the rated value for the {station['type']}."
        return self.number_box(
            "Battery capacity", hint, self.config.get("capacity_wh"), f"{default}" if default else "for example 1152"
        )

    @objc.python_method
    def limit_box(self):
        hint = "You get an alert when your devices draw more than this many watts while the station is on battery."
        return self.number_box("Load limit", hint, self.config.get("high_load_watts"), "for example 500")

    @objc.python_method
    def ask_number(self, box, field, key, unit, low, high):
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        if box.runModal() != 1000:
            return
        try:
            value = parse_number(str(field.stringValue()), unit, low, high)
        except ValueError:
            NSBeep()
            return
        if value is None and key == "high_load_watts":
            NSBeep()
            return
        self.config[key] = value
        save_config(self.config)
        self.render()

    def editCapacity_(self, sender):
        box, field = self.capacity_box()
        self.ask_number(box, field, "capacity_wh", "wh", 50, 100000)

    def editLoadLimit_(self, sender):
        box, field = self.limit_box()
        self.ask_number(box, field, "high_load_watts", "w", 50, 20000)

    def setLoadLimit_(self, sender):
        self.config["high_load_watts"] = int(sender.tag())
        save_config(self.config)
        self.render()

    def toggleDetail_(self, sender):
        self.config["bar_detail"] = not self.config.get("bar_detail", True)
        save_config(self.config)
        self.render()

    def scanStations_(self, sender):
        self.monitor.ask("scan")

    def chooseStation_(self, sender):
        chosen = sender.representedObject()
        self.monitor.ask("select", str(chosen["name"]), str(chosen["address"]))

    def forgetStation_(self, sender):
        self.monitor.ask("forget")

    def testNotification_(self, sender):
        threading.Thread(
            target=self.notifier.send,
            args=("Test notification", "This is how an outage alert will look."),
            daemon=True,
        ).start()

    def openNotificationSettings_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(
            NSURL.URLWithString_("x-apple.systempreferences:com.apple.Notifications-Settings.extension")
        )

    def openLog_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(LOG)))

    def quit_(self, sender):
        NSApplication.sharedApplication().terminate_(None)

    @objc.python_method
    def render(self, snapshot=None):
        if snapshot is None and self.monitor is None:
            snapshot = self.shown
        try:
            self.draw(snapshot or self.monitor.snapshot())
        except Exception:
            logging.exception("render failed")

    @objc.python_method
    def model(self, snapshot):
        data = snapshot["data"] or {}
        status = snapshot["status"]
        grid = snapshot["grid"]
        soc = number(data.get("total_battery_percent"))
        now = time.time()

        if status != "ok":
            mood = "warn" if status in ("offline", "bluetooth", "error") else "idle"
            headline = HEADERS.get(status, status)
        elif grid is None:
            mood, headline = "idle", "Connected"
        elif grid and data.get("ctrl_ac") is False:
            mood, headline = "warn", "AC output is off"
        elif grid:
            mood, headline = "good", "Grid power is on"
        else:
            mood, headline = "bad", "Power is out"

        since = ""
        if grid is not None and snapshot["grid_since"]:
            moment = fmt_moment(snapshot["grid_since"], snapshot["grid_since_exact"])
            if grid:
                since = f"since {moment}"
            else:
                since = f"{fmt_duration(now - snapshot['grid_since'])} · since {moment}"

        hero = []
        voltage = number(data.get("ac_input_voltage"))
        frequency = number(data.get("ac_input_frequency"))
        if grid:
            value = "On" if voltage is None else f"{voltage:.1f} V"
            low, high = self.config.get("voltage_range") or (0, 1000)
            steady = voltage is None or low <= voltage <= high
            suffix = "" if frequency is None else f"{frequency:.0f} Hz"
            hero.append(("GRID", value, suffix if steady else "unstable", "good" if steady else "warn"))
        elif grid is False:
            hero.append(("GRID", "Off", "" if voltage is None else f"{voltage:.0f} V", "bad"))
        if soc is not None:
            left = seconds_left(data, capacity_of(self.config)) if grid is False else None
            flow = sum(number(data.get(key)) or 0 for key in ("ac_input_power", "dc_input_power"))
            flow -= sum(number(data.get(key)) or 0 for key in ("ac_output_power", "dc_output_power"))
            if left:
                hero.append(("TIME LEFT", f"≈ {fmt_duration(left)}", "", None))
            elif grid is False:
                hero.append(("BATTERY", "Discharging", "", None))
            elif soc >= 100:
                hero.append(("BATTERY", "Fully charged", "", None))
            elif flow > 10:
                hero.append(("BATTERY", "Charging", f"+{flow:.0f} W", None))
            else:
                hero.append(("BATTERY", "Plugged in", "", None))

        backup, strained = "", False
        if grid and soc is not None:
            lasting = seconds_left(data, capacity_of(self.config))
            if lasting:
                backup = f"≈ {fmt_duration(lasting)} of backup at this load"
                limit = self.config.get("high_load_watts") or 0
                strained = bool(limit) and load_of(data) >= limit

        flow = None
        extras = []
        if data:
            ac_in = number(data.get("ac_input_power"))
            dc_in = number(data.get("dc_input_power"))
            dc_out = number(data.get("dc_output_power"))
            outputs = (number(data.get("ac_output_power")) or 0) + (dc_out or 0)
            net = (ac_in or 0) + (dc_in or 0) - outputs
            current = number(data.get("ac_input_current"))
            level = soc or 0
            if grid is False:
                source = {"value": "Off", "label": "Grid", "alert": True, "dim": False, "active": False}
            else:
                label = "Grid" if current is None else f"Grid · {current:.1f} A"
                value = "—" if ac_in is None else f"{ac_in:.0f} W"
                source = {"value": value, "label": label, "alert": False, "dim": not ac_in, "active": bool(ac_in)}
            source.update(symbols=["powerplug.fill", "bolt.fill"], tint="blue")
            label = "Devices"
            if data.get("ctrl_ac") is not None:
                label += " · AC on" if data["ctrl_ac"] else " · AC off"
            load = {
                "symbols": ["poweroutlet.type.f.fill", "poweroutlet.type.f", "bolt.fill"],
                "tint": "green",
                "value": f"{outputs:.0f} W",
                "label": label,
                "alert": False,
                "dim": outputs == 0,
                "active": outputs > 0,
            }
            step = min(100, max(0, int((level + 12.5) // 25) * 25))
            glyphs = [f"battery.{step}percent", "battery.100percent"]
            if grid is False:
                figure, caption = f"{max(0.0, -net):.0f} W", "Discharging"
            elif net > 10 and level < 100:
                figure, caption = f"{net:.0f} W", "Charging"
                glyphs.insert(0, "battery.100percent.bolt")
            else:
                figure, caption = "Idle", "Battery"
            battery = {
                "symbols": glyphs,
                "tint": "good" if level >= 50 else "warn" if level >= 20 else "bad",
                "value": figure,
                "label": caption,
                "alert": False,
                "dim": False,
            }
            flow = {"source": source, "battery": battery, "load": load}
            if dc_in:
                extras.append({"symbols": ["sun.max.fill"], "tint": "yellow", "text": f"DC input {dc_in:.0f} W"})
            if dc_out or data.get("ctrl_dc"):
                extras.append(
                    {"symbols": ["cable.connector", "bolt.fill"], "tint": "purple", "text": f"DC output {dc_out or 0:.0f} W"}
                )

        timeline = None
        if data:
            timeline = build_timeline(snapshot.get("samples") or [], now, self.config["poll_seconds"] * 2 + 30)

        settings = []
        if data.get("ctrl_charging_mode") is not None:
            settings.append(("CHARGING", str(data["ctrl_charging_mode"]).capitalize(), None))
        for label, key in (("POWER LIFT", "ctrl_power_lifting"), ("ECO AC", "ctrl_eco_ac"), ("ECO DC", "ctrl_eco_dc")):
            if data.get(key) is not None:
                settings.append((label, "On" if data[key] else "Off", bool(data[key])))

        updated, late = "", False
        if snapshot["read_at"]:
            age = now - snapshot["read_at"]
            late = age > self.config["poll_seconds"] * 2 + 30
            if late:
                updated = f"Updated {fmt_duration(age)} ago"
            else:
                updated = "Updated " + datetime.fromtimestamp(snapshot["read_at"]).strftime("%H:%M:%S")
        identity = station_label(self.config.get("station"))

        return {
            "tone": mood,
            "headline": headline,
            "since": since,
            "message": snapshot["message"] or "",
            "dim": status != "ok" and bool(data),
            "soc": None if soc is None else int(soc),
            "plugged": bool(grid),
            "hero": hero,
            "backup": backup,
            "strained": strained,
            "flow": flow,
            "extras": extras,
            "timeline": timeline,
            "settings": settings,
            "footer_left": identity,
            "footer_right": updated,
            "footer_warn": late,
        }

    @objc.python_method
    def draw(self, snapshot):
        data = snapshot["data"] or {}
        status = snapshot["status"]
        soc = data.get("total_battery_percent")
        outage = status == "ok" and snapshot["grid"] is False

        grid = snapshot["grid"]
        level = number(soc)
        button = self.item.button()
        alarm = None
        if outage:
            looks = ["NSAppearanceNameAqua", "NSAppearanceNameDarkAqua"]
            dark = button.effectiveAppearance().bestMatchFromAppearancesWithNames_(looks) == looks[1]
            shade = (1.0, 0.47, 0.42) if dark else (0.80, 0.17, 0.14)
            alarm = NSColor.colorWithSRGBRed_green_blue_alpha_(shade[0], shade[1], shade[2], 1.0)
        if level is not None and status in ("ok", "offline"):
            image = bar_icon(level, bool(grid), alarm)
        else:
            image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(SYMBOLS.get(status, "bolt"), APP_NAME)
            if image is not None:
                image.setTemplate_(True)
        button.setImage_(image)
        size = NSFont.menuBarFontOfSize_(0).pointSize()
        main = None
        side = None
        title = NSMutableAttributedString.alloc().init()

        def part(string, weight, color):
            attributes = {NSFontAttributeName: NSFont.monospacedDigitSystemFontOfSize_weight_(size, weight)}
            if color is not None:
                attributes[NSForegroundColorAttributeName] = color
            title.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(string, attributes))

        if level is not None:
            part(f" {int(level)}%", 0.3, main)
            extra = None
            if self.config.get("bar_detail", True) and status == "ok":
                left = seconds_left(data, capacity_of(self.config)) if outage else None
                load = [number(data.get(key)) for key in ("ac_output_power", "dc_output_power")]
                if left:
                    extra = fmt_short(left)
                elif any(value is not None for value in load):
                    extra = f"{sum(value or 0 for value in load):.0f} W"
            if extra:
                part(f"  {extra}", 0.0, side)
        elif image is None:
            part("Bluetti", 0.0, main)
        button.setTitle_(title.string())
        button.setAttributedTitle_(title)

        self.shown = snapshot
        self.current = self.model(snapshot)
        self.dashboard.show(self.current)
        self.draw_history()
        self.draw_stations(snapshot)
        self.items["pause"].setState_(1 if self.monitor is not None and self.monitor.paused else 0)
        self.items["login"].setState_(1 if AGENT.exists() else 0)
        self.items["detail"].setState_(1 if self.config.get("bar_detail", True) else 0)
        seconds = self.config["poll_seconds"]
        label = dict(INTERVALS).get(seconds, f"{seconds} seconds")
        self.items["every"].setTitle_(f"Check every {label}")
        for item in self.interval_items:
            item.setState_(1 if item.tag() == seconds else 0)
        native = self.notifier is None or self.notifier.native or self.notifier.status is None
        for item in (self.items["native-note"], self.items["native-open"], self.native_divider):
            item.setHidden_(native)
        chosen = self.config.get("alerts") or {}
        for key, item in self.alert_items.items():
            item.setState_(1 if chosen.get(key, True) else 0)
        limit = self.config.get("high_load_watts") or 0
        self.alert_items["high_load"].setTitle_(f"High load on battery, over {limit} W")
        self.items["limit"].setTitle_(f"Load limit: {limit} W")
        for item in self.limit_items:
            item.setState_(1 if item.tag() == limit else 0)
        capacity = capacity_of(self.config)
        self.items["capacity"].setTitle_(f"Battery capacity: {capacity} Wh…" if capacity else "Battery capacity: not set…")

    @objc.python_method
    def draw_stations(self, snapshot):
        current = self.config.get("station")
        nearby = [tuple(entry[:2]) for entry in snapshot.get("nearby") or []]
        scanning = bool(snapshot.get("scanning"))
        stamp = (current["address"] if current else None, tuple(nearby), scanning)
        if stamp == self.stations_stamp:
            return
        self.stations_stamp = stamp
        self.stations.removeAllItems()

        def entry(title, action=None, enabled=True):
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
            if action is not None:
                item.setTarget_(self)
            item.setEnabled_(enabled)
            self.stations.addItem_(item)
            return item

        if current:
            entry(station_label(current)).setState_(1)
        others = [(name, address) for name, address in nearby if not current or address != current["address"]]
        for name, address in others:
            item = entry(station_label({"name": name}), "chooseStation:")
            item.setRepresentedObject_({"name": name, "address": address})
        if scanning:
            entry("Scanning…", enabled=False)
        elif not current and not others:
            entry("None found yet", enabled=False)
        self.stations.addItem_(NSMenuItem.separatorItem())
        entry("Scan for stations", "scanStations:", enabled=not scanning)
        entry("Forget this station", "forgetStation:", enabled=bool(current))

    @objc.python_method
    def draw_history(self):
        stamp = EVENTS.stat().st_mtime if EVENTS.exists() else 0
        if stamp == self.events_stamp:
            return
        self.events_stamp = stamp
        self.history.removeAllItems()
        outages = pair_outages(read_events())[-8:]
        lines = []
        for start, end in reversed(outages):
            begin = datetime.fromtimestamp(start["time"])
            line = ("" if start["exact"] else "~") + begin.strftime("%b %-d, %H:%M") + " – "
            if end is None:
                line += "now"
            else:
                finish = datetime.fromtimestamp(end["time"])
                line += ("" if end["exact"] else "~") + finish.strftime("%H:%M")
                line += f" · {fmt_duration(end['time'] - start['time'])}"
            lines.append(line)
        if not lines:
            lines.append("None recorded yet")
        for line in lines:
            entry = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(line, None, "")
            self.history.addItem_(entry)

    @objc.python_method
    def describe(self):
        model = self.current
        lines = [f"[bar] {self.item.button().title()!r}"]
        lines.append(f"  ({model['tone']}) {model['headline']}  |  {model['since']}")
        if model["message"]:
            lines.append(f"  note: {model['message']}")
        if model["soc"] is not None:
            lines.append(f"  ring: {model['soc']}%" + (" dim" if model["dim"] else ""))
        for caption, value, suffix, _ in model["hero"]:
            lines.append(f"  {caption}: {value} {suffix}".rstrip())
        if model["backup"]:
            lines.append(f"  backup: {model['backup']}" + (" (over limit)" if model["strained"] else ""))
        if model["flow"]:
            source, battery, load = (model["flow"][key] for key in ("source", "battery", "load"))
            lines.append(
                f"  flow: {source['value']} ({source['label']}) -> [{battery['value']} {battery['label']}] -> "
                f"{load['value']} ({load['label']})"
            )
        for extra in model["extras"]:
            lines.append(f"  extra: {extra['text']}")
        if model["timeline"]:
            spans = ", ".join(
                f"{'on' if grid else 'OFF'} {begin:.2f}-{end:.2f}" for begin, end, grid in model["timeline"]["segments"]
            )
            lines.append(f"  timeline: {model['timeline']['summary']} [{spans}]")
        if model["settings"]:
            lines.append("  settings: " + ", ".join(f"{label}={value}" for label, value, _ in model["settings"]))
        lines.append(f"  footer: {model['footer_left']} | {model['footer_right']}")
        for item in self.menu.itemArray():
            if not item.isHidden() and not item.isSeparatorItem() and item.view() is None:
                lines.append(f"  - {item.title()}")
        for item in self.stations.itemArray():
            if not item.isSeparatorItem():
                mark = "✓" if item.state() else ("·" if item.isEnabled() else "x")
                lines.append(f"      {mark} {item.title()}")
        for key in ("every", "capacity"):
            lines.append(f"      settings: {self.items[key].title()}")
        lines.append("      intervals: " + ", ".join(("✓" if item.state() else "") + item.title() for item in self.interval_items))
        lines.append("      alerts on: " + ", ".join(key for key, item in self.alert_items.items() if item.state()))
        return "\n".join(lines)


def toast_picture(path, dark):
    from AppKit import NSAppearance, NSBezierPath, NSBitmapImageFileTypePNG, NSBitmapImageRep

    from dashboard import paint_toast

    samples = [
        ("Power is out", "The Bluetti is running on battery. Battery 87%. About 9 h 29 min left at this load."),
        ("Power is back", "The outage lasted 1 h 32 min. Battery 64%."),
        ("Bluetooth is off", "Turn Bluetooth back on so Bluetti Monitor can watch the station."),
        ("Test notification", "This is how an outage alert will look."),
    ]
    heights = [toast_height(title, body) for title, body in samples]
    size = (TOAST_WIDTH + 24, sum(heights) + 12 * (len(samples) + 1))
    look = NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")

    def paint():
        NSColor.colorWithCalibratedWhite_alpha_(0.08 if dark else 0.8, 1.0).set()
        NSBezierPath.fillRect_(((0, 0), size))
        top = 12
        for (title, body), height in zip(samples, heights):
            NSColor.colorWithCalibratedWhite_alpha_(0.2 if dark else 0.96, 1.0).set()
            NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((12, top), (TOAST_WIDTH, height)), 16, 16).fill()
            shift = NSAffineTransform.transform()
            shift.translateXBy_yBy_(12, top)
            shift.concat()
            mood, symbols = TOAST_STYLES.get(title, ("warn", ["exclamationmark.triangle.fill"]))
            paint_toast(title, body, mood, symbols)
            back = NSAffineTransform.transform()
            back.translateXBy_yBy_(-12, -top)
            back.concat()
            top += height + 12

    def handler(rect):
        look.performAsCurrentDrawingAppearance_(paint)
        return True

    canvas = NSImage.imageWithSize_flipped_drawingHandler_(size, True, handler)
    output = NSBitmapImageRep.imageRepWithData_(canvas.TIFFRepresentation())
    output.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(path, True)


def picture(controller, path, dark):
    from AppKit import NSAppearance, NSBezierPath, NSBitmapImageFileTypePNG, NSBitmapImageRep

    from dashboard import compose

    model = controller.current
    bar = 30
    size = (WIDTH, compose(model, False) + bar)
    look = NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")
    button = controller.item.button()

    def paint():
        NSColor.colorWithCalibratedWhite_alpha_(0.1 if dark else 0.82, 1.0).set()
        NSBezierPath.fillRect_(((0, 0), (WIDTH, bar)))
        NSColor.colorWithCalibratedWhite_alpha_(0.17 if dark else 0.93, 1.0).set()
        NSBezierPath.fillRect_(((0, bar), (WIDTH, size[1] - bar)))
        x = 14.0
        icon = button.image()
        if icon is not None:
            if model["soc"] is not None and icon.isTemplate():
                icon = bar_icon(model["soc"], model["plugged"], NSColor.labelColor())
            icon.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                ((x, 6), (18, 18)), ((0, 0), (0, 0)), 2, 1.0, True, None
            )
            x += 18
        title = NSMutableAttributedString.alloc().initWithAttributedString_(button.attributedTitle())
        if title.length() and title.attribute_atIndex_effectiveRange_(NSForegroundColorAttributeName, 0, None)[0] is None:
            title.addAttribute_value_range_(NSForegroundColorAttributeName, NSColor.labelColor(), (0, title.length()))
        title.drawAtPoint_((x, 6))
        shift = NSAffineTransform.transform()
        shift.translateXBy_yBy_(0, bar)
        shift.concat()
        compose(model, True)

    def handler(rect):
        look.performAsCurrentDrawingAppearance_(paint)
        return True

    canvas = NSImage.imageWithSize_flipped_drawingHandler_(size, True, handler)
    output = NSBitmapImageRep.imageRepWithData_(canvas.TIFFRepresentation())
    output.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(path, True)


def selftest(controller):
    now = time.time()
    demo = {"address": "demo", "name": "AC1802401000000000", "type": "AC180", "encrypted": True}
    controller.config = dict(DEFAULTS, station=demo)
    base = {
        "status": "ok",
        "message": "",
        "read_at": now,
        "grid": True,
        "grid_since": None,
        "grid_since_exact": False,
        "failures": 0,
        "data": {
            "total_battery_percent": 87,
            "ac_input_voltage": "231.4",
            "ac_input_power": 120,
            "dc_input_power": 0,
            "ac_output_power": 95,
            "dc_output_power": 0,
            "ctrl_ac": True,
            "ctrl_dc": False,
            "ctrl_charging_mode": "STANDARD",
            "ctrl_power_lifting": True,
            "ac_input_frequency": "50",
            "ac_input_current": "0.7",
            "ctrl_eco_ac": True,
            "ctrl_eco_dc": False,
        },
    }
    hour = 3600
    watched = [(now - 20 * hour, now - 9 * hour, True), (now - 9 * hour, now - 7.5 * hour, False)]
    watched += [(now - 7.5 * hour, now - 5 * hour, True), (now - 2 * hour, now - 1.2 * hour, True)]
    samples = []
    for begin, end, state in watched:
        moment = begin
        while moment < end:
            samples.append((moment, state))
            moment += 60
    base["samples"] = samples + [(now - 1.2 * hour + 60 * step, True) for step in range(72)]
    out = dict(base, grid=False, grid_since=now - 4300, grid_since_exact=True)
    out["data"] = dict(base["data"], ac_input_voltage="0.0", ac_input_power=0, ac_input_current="0.0")
    out["samples"] = samples + [(now - 1.2 * hour + 60 * step, False) for step in range(72)]
    full = dict(base)
    full["data"] = dict(base["data"], total_battery_percent=100, ac_input_power=129, ac_output_power=130, ac_input_current="0.8")
    solar = dict(base)
    solar["data"] = dict(base["data"], dc_input_power=45, dc_output_power=12, ctrl_dc=True, total_battery_percent=42)
    cases = {
        "starting": dict(base, status="starting", data=None, grid=None, read_at=None),
        "searching": dict(base, status="searching", data=None, grid=None, read_at=None, message="None in range."),
        "grid on": base,
        "full": full,
        "solar": solar,
        "outage": out,
        "offline": dict(out, status="offline", message="Out of range.", read_at=now - 400),
        "ac off": dict(base, data=dict(base["data"], ctrl_ac=False, ac_output_power=0, ac_input_voltage="189.5")),
        "heavy": dict(base, data=dict(base["data"], total_battery_percent=100, ac_output_power=820, ac_input_power=826)),
        "bluetooth": dict(base, status="bluetooth", message="Turn Bluetooth back on so Bluetti Monitor can watch the station."),
        "picker": dict(base, nearby=[("AC1802401000000000", "demo", -60), ("EB3A2301000000111", "other", -72)]),
    }
    folder = sys.argv[sys.argv.index("--pictures") + 1] if "--pictures" in sys.argv else None
    if folder:
        toast_picture(str(Path(folder) / "banners-dark.png"), True)
        toast_picture(str(Path(folder) / "banners-light.png"), False)
    for name, snapshot in cases.items():
        controller.draw(snapshot)
        print(f"== {name}\n{controller.describe()}")
        if folder:
            stem = name.replace(" ", "-")
            picture(controller, str(Path(folder) / f"{stem}-dark.png"), True)
            picture(controller, str(Path(folder) / f"{stem}-light.png"), False)
    assert grid_state({"ac_input_voltage": "229.9"}, 100) is True
    assert grid_state({"ac_input_voltage": "0"}, 100) is False
    assert grid_state({"ac_input_power": 0}, 100) is False
    assert grid_state({}, 100) is None
    events = [
        {"time": 100.0, "event": "grid_off", "exact": True},
        {"time": 400.0, "event": "grid_on", "exact": True},
        {"time": 900.0, "event": "grid_off", "exact": False},
    ]
    paired = pair_outages(events)
    assert len(paired) == 2 and paired[1][1] is None
    assert fmt_duration(4300) == "1 h 11 min"

    global EVENTS, SAMPLES, CONFIG
    import tempfile

    real_events, real_samples, real_config = EVENTS, SAMPLES, CONFIG
    EVENTS = Path(tempfile.mkdtemp()) / "events.csv"
    SAMPLES = EVENTS.parent / "samples.csv"
    CONFIG = EVENTS.parent / "config.json"
    sent = []
    settings = dict(DEFAULTS, station={"type": "AC180"})
    assert capacity_of(settings) == 1152 and capacity_of(dict(settings, capacity_wh=1440)) == 1440
    monitor = Monitor(settings, lambda: None, lambda title, body: sent.append((title, body)))
    on = {"total_battery_percent": 90, "ac_input_voltage": "228.0", "ac_output_power": 100, "dc_output_power": 0}
    off = dict(on, ac_input_voltage="0.0")
    monitor.apply(on)
    assert sent == [] and read_events() == []
    monitor.apply(off)
    assert sent[-1][0] == "Power is out" and "left" in sent[-1][1], sent
    assert monitor.snapshot()["grid"] is False and monitor.snapshot()["grid_since_exact"]
    monitor.apply(off)
    assert len(sent) == 1
    monitor.apply(on)
    assert sent[-1][0] == "Power is back" and "outage lasted" in sent[-1][1], sent
    assert [event["event"] for event in read_events()] == ["grid_off", "grid_on"]
    restarted = Monitor(dict(DEFAULTS), lambda: None, lambda title, body: sent.append((title, body)))
    restarted.apply(off)
    assert sent[-1][0] == "Power is out" and not restarted.snapshot()["grid_since_exact"]
    resumed = Monitor(dict(DEFAULTS), lambda: None, lambda title, body: sent.append((title, body)))
    resumed.apply(off)
    assert len(sent) == 3 and resumed.snapshot()["grid_since"] is not None
    for title, body in sent:
        print(f"notification: {title} | {body}")
    assert len(load_samples(0)) == 6, load_samples(0)
    line = build_timeline([(1000.0, True), (1060.0, True), (1120.0, False), (5000.0, True)], 5030.0, 150)
    assert [grid for _, _, grid in line["segments"]] == [True, False, True] and line["alert"]
    from bleak.exc import BleakBluetoothNotAvailableError, BleakBluetoothNotAvailableReason

    alerts = []
    EVENTS = Path(tempfile.mkdtemp()) / "events.csv"
    SAMPLES = EVENTS.parent / "samples.csv"
    watcher = Monitor(dict(settings), lambda: None, lambda title, body: alerts.append(title))
    steady = {"total_battery_percent": 60, "ac_input_voltage": "230.0", "ac_output_power": 100, "ctrl_ac": True}
    dark = dict(steady, ac_input_voltage="0.0")
    watcher.apply(steady)
    watcher.apply(dict(steady, ctrl_ac=False))
    assert alerts == ["AC output switched off"], alerts
    watcher.apply(dark)
    watcher.apply(dict(dark, total_battery_percent=19))
    watcher.apply(dict(dark, total_battery_percent=18))
    watcher.apply(dict(dark, total_battery_percent=9))
    watcher.apply(dict(dark, total_battery_percent=8))
    expected = ["AC output switched off", "Power is out", "Battery is getting low", "Battery is getting low"]
    assert alerts == expected, alerts
    off = BleakBluetoothNotAvailableError("off", BleakBluetoothNotAvailableReason.POWERED_OFF)
    watcher.bluetooth_down(off)
    watcher.bluetooth_down(off)
    assert alerts[4:] == ["Bluetooth is off"] and watcher.snapshot()["status"] == "bluetooth", alerts
    watcher.apply(steady)
    assert alerts[5:] == ["Monitoring resumed", "Power is back"], alerts
    vague = BleakBluetoothNotAvailableError("?", BleakBluetoothNotAvailableReason.UNKNOWN)
    watcher.bluetooth_down(vague)
    watcher.bluetooth_down(vague)
    assert len(alerts) == 7
    watcher.bluetooth_down(vague)
    assert alerts[7:] == ["Bluetooth is unavailable"], alerts
    watcher.apply(steady)
    start = time.time()
    for delay in (0, 300, 660, 900):
        watcher.contact_lost(start + delay)
    assert alerts[8:] == ["Monitoring resumed", "Lost contact with the station"], alerts
    watcher.apply(steady)
    assert alerts[10:] == ["Monitoring resumed"], alerts
    jump = Monitor(dict(settings), lambda: None, lambda title, body: alerts.append(title))
    jump.apply(dict(dark, total_battery_percent=7))
    jump.apply(dict(dark, total_battery_percent=6))
    assert alerts[11:] == ["Power is out", "Battery is getting low"], alerts
    paired = Monitor(dict(DEFAULTS, station=dict(demo)), lambda: None, lambda title, body: alerts.append(title))
    paired.apply(steady)
    asyncio.run(paired.handle(("forget",)))
    assert paired.config["station"] is None and paired.config["auto_connect"] is False
    assert paired.snapshot()["data"] is None and json.loads(CONFIG.read_text())["station"] is None
    EVENTS = Path(tempfile.mkdtemp()) / "events.csv"
    SAMPLES = EVENTS.parent / "samples.csv"
    told = []
    loaded = Monitor(dict(settings), lambda: None, lambda title, body: told.append((title, body)))
    hot, cool = dict(steady, ac_output_power=800), dict(steady, ac_output_power=200)
    loaded.apply(hot)
    assert told == [], told
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    assert [title for title, _ in told] == ["Power is out"] and "above your 500 W limit" in told[0][1], told
    loaded.apply(dict(cool, ac_input_voltage="0.0"))
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    assert [title for title, _ in told] == ["Power is out", "High load on battery"], told
    assert "800 W" in told[1][1] and "left at this load" in told[1][1], told[1]
    loaded.apply(dict(steady, ac_output_power=450, ac_input_voltage="0.0"))
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    assert len(told) == 2, told
    assert parse_number("750 W", "w", 50, 20000) == 750
    box, field = controller.limit_box()
    assert str(field.stringValue()) == "500"
    controller.setLoadLimit_(controller.limit_items[2])
    assert controller.config["high_load_watts"] == 800 and controller.items["limit"].title() == "Load limit: 800 W"
    assert controller.alert_items["high_load"].title() == "High load on battery, over 800 W"
    EVENTS = Path(tempfile.mkdtemp()) / "events.csv"
    SAMPLES = EVENTS.parent / "samples.csv"
    quiet = Monitor(dict(settings, alerts={"ac_off": False}), lambda: None, lambda title, body: alerts.append(title))
    count = len(alerts)
    quiet.apply(steady)
    quiet.apply(dict(steady, ctrl_ac=False))
    assert len(alerts) == count, alerts[count:]
    other = Monitor(dict(settings), lambda: None, lambda title, body: None)
    other.apply({"total_battery_percent": 50, "grid_p1_voltage": "229.0", "ac_output_on": True, "ac_output_power": 10})
    assert other.snapshot()["grid"] is True and other.snapshot()["data"]["ctrl_ac"] is True
    assert parse_capacity(" 2048 Wh ") == 2048 and parse_capacity("") is None
    for bad in ("abc", "5", "1e9"):
        try:
            parse_capacity(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    controller.setInterval_(controller.interval_items[0])
    controller.toggleAlert_(controller.alert_items["bluetooth"])
    saved = json.loads(CONFIG.read_text())
    assert saved["poll_seconds"] == 15 and saved["alerts"] == {"bluetooth": False}, saved
    assert controller.items["every"].title() == "Check every 15 seconds" and controller.interval_items[0].state() == 1
    assert controller.alert_items["bluetooth"].state() == 0 and controller.alert_items["outage"].state() == 1
    box, field = controller.capacity_box()
    assert "1152" in str(box.informativeText()) and str(field.placeholderString()) == "1152"
    assert model_of("PR200V22401000000000") == ("PR200V2", "PR100V2") and model_of("AC1802401") == ("AC180", "AC180")
    assert model_of("iPhone") == (None, None) and model_of("PR200V2") == (None, None)
    assert station_label({"name": "PR200V22401000000000"}) == "PR200V2 · 2401000000000 · experimental"
    trial = build_device(EXPERIMENTAL["PR200V2"] + "0")
    assert [(r.starting_address, r.quantity) for r in plan_registers(trial, 30)] == [(102, 1), (140, 7), (1314, 1)]
    assert station_label(demo) == "AC180 · 2401000000000" and station_label({"name": "EB3A2301000000111"}) == "EB3A · 2301000000111"
    EVENTS, SAMPLES, CONFIG = real_events, real_samples, real_config
    print("selftest ok")


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    try:
        if not sys.stderr.isatty() and LOG.exists() and LOG.stat().st_size > 2_000_000:
            os.truncate(LOG, 0)
    except OSError:
        pass
    application = NSApplication.sharedApplication()
    application.setActivationPolicy_(1)
    if "--selftest" in sys.argv:
        selftest(Controller.alloc().init())
        return
    if "--guide" in sys.argv:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
        import guide

        guide.build(Controller.alloc().init(), sys.modules[__name__], sys.argv[sys.argv.index("--guide") + 1])
        return
    SUPPORT.mkdir(parents=True, exist_ok=True)
    guard = (SUPPORT / "instance.lock").open("w")
    for attempt in range(20):
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            time.sleep(0.5)
    else:
        logging.warning("another copy is already running, quitting this one")
        return
    controller = Controller.alloc().init()
    logging.getLogger("bluetti_bt_lib.bluetooth.encryption").setLevel(logging.WARNING)
    if "--debug-reader" in sys.argv:
        logging.getLogger("bluetti_bt_lib.bluetooth.device_reader").setLevel(logging.DEBUG)
        logging.getLogger("bleak").setLevel(logging.DEBUG)
    prune_samples()
    logging.info("starting %s", APP_NAME)
    application.setDelegate_(controller)
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()
