import json
import logging

from . import paths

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

INTERVALS = [(15, "15 seconds"), (30, "30 seconds"), (60, "1 minute"), (120, "2 minutes"), (300, "5 minutes")]

ALERTS = [
    ("outage", "Power outage and return"),
    ("low_battery", "Low battery during an outage"),
    ("high_load", "High load on battery"),
    ("ac_off", "AC output switched off"),
    ("lost_contact", "Lost contact with the station"),
    ("bluetooth", "Bluetooth problems"),
]


def load_config():
    config = dict(DEFAULTS)
    if paths.CONFIG.exists():
        try:
            config.update(json.loads(paths.CONFIG.read_text()))
        except (OSError, ValueError):
            logging.exception("config unreadable, using defaults")
    return config


def save_config(config):
    paths.SUPPORT.mkdir(parents=True, exist_ok=True)
    paths.CONFIG.write_text(json.dumps(config, indent=2))
