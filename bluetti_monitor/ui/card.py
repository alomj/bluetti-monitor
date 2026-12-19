import time
from datetime import datetime

from ..core.history import build_timeline
from ..core.readings import load_of, seconds_left
from ..core.station import capacity_of, station_label
from ..core.text import fmt_duration, fmt_moment, number

HEADERS = {
    "starting": "Starting…",
    "searching": "Searching for the station…",
    "offline": "Station not reachable",
    "bluetooth": "Bluetooth unavailable",
    "paused": "Monitoring paused",
    "unpaired": "No station selected",
    "error": "Something went wrong",
}


def build_card(snapshot, config):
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
        low, high = config.get("voltage_range") or (0, 1000)
        steady = voltage is None or low <= voltage <= high
        suffix = "" if frequency is None else f"{frequency:.0f} Hz"
        hero.append(("GRID", value, suffix if steady else "unstable", "good" if steady else "warn"))
    elif grid is False:
        hero.append(("GRID", "Off", "" if voltage is None else f"{voltage:.0f} V", "bad"))
    if soc is not None:
        left = seconds_left(data, capacity_of(config)) if grid is False else None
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
        lasting = seconds_left(data, capacity_of(config))
        if lasting:
            backup = f"≈ {fmt_duration(lasting)} of backup at this load"
            limit = config.get("high_load_watts") or 0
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
        poll = config["poll_seconds"]
        timeline = build_timeline(snapshot.get("samples") or [], now, poll * 2 + 30, bridge=max(900, poll * 4))

    settings = []
    if data.get("ctrl_charging_mode") is not None:
        settings.append(("CHARGING", str(data["ctrl_charging_mode"]).capitalize(), None))
    for label, key in (("POWER LIFT", "ctrl_power_lifting"), ("ECO AC", "ctrl_eco_ac"), ("ECO DC", "ctrl_eco_dc")):
        if data.get(key) is not None:
            settings.append((label, "On" if data[key] else "Off", bool(data[key])))

    updated, late = "", False
    if snapshot["read_at"]:
        age = now - snapshot["read_at"]
        late = age > config["poll_seconds"] * 2 + 30
        if late:
            updated = f"Updated {fmt_duration(age)} ago"
        else:
            updated = "Updated " + datetime.fromtimestamp(snapshot["read_at"]).strftime("%H:%M:%S")
    identity = station_label(config.get("station"))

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
