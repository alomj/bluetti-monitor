from pathlib import Path

APP_NAME = "Bluetti Monitor"
AGENT_LABEL = "local.bluetti-monitor"
SUPPORT = Path.home() / "Library" / "Application Support" / APP_NAME
CONFIG = SUPPORT / "config.json"
EVENTS = SUPPORT / "events.csv"
SAMPLES = SUPPORT / "samples.csv"
LOG = Path.home() / "Library" / "Logs" / f"{APP_NAME}.log"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"
