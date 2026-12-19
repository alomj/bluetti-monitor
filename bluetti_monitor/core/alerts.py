import logging

from .launch import Launch
from .readings import load_of, seconds_left
from .station import capacity_of
from .text import fmt_duration, number


class Alerts:
    def __init__(self, config, notify, launch):
        self.config = config
        self.notify = notify
        self.bluetooth_strikes = 0
        self.bluetooth_alerted = False
        self.lost_since = launch.lost_since
        self.lost_alerted = launch.lost_alerted
        self.resume_due = launch.lost_alerted
        self.low_alerted = set()
        self.load_alerted = False

    def carry(self):
        return Launch(recovered=True, lost_since=self.lost_since, lost_alerted=self.lost_alerted)

    def send(self, kind, title, body):
        if (self.config.get("alerts") or {}).get(kind, True):
            self.notify(title, body)
            return True
        logging.info("alert muted (%s): %s", kind, title)
        return False

    def bluetooth_down(self, error):
        reason = getattr(getattr(error, "reason", None), "name", "")
        self.bluetooth_strikes += 1
        if reason == "POWERED_OFF":
            return "Bluetooth is off", "Turn Bluetooth back on so Bluetti Monitor can watch the station."
        if reason.startswith("DENIED"):
            return "Bluetooth access is blocked", "Allow Bluetti Monitor in System Settings → Privacy & Security → Bluetooth."
        if reason == "NO_BLUETOOTH":
            return "No Bluetooth on this Mac", "Bluetti Monitor needs Bluetooth to read the station."
        if self.bluetooth_strikes >= 3:
            return "Bluetooth is unavailable", "Bluetti Monitor can't reach the station until Bluetooth works again."
        return None

    def bluetooth_alert(self, notice):
        if notice and not self.bluetooth_alerted:
            self.bluetooth_alerted = True
            if self.send("bluetooth", *notice):
                self.resume_due = True

    def contact_lost(self, now):
        if self.lost_since is None:
            self.lost_since = now
        limit = self.config.get("unreachable_alert_minutes") or 0
        if limit and not self.lost_alerted and now - self.lost_since >= limit * 60:
            self.lost_alerted = True
            body = f"No reading for {fmt_duration(now - self.lost_since)}. Outages won't be noticed until it is back in range."
            if self.send("lost_contact", "Lost contact with the station", body):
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

    def grid_changed(self, grid, now, exact, data, last):
        soc = data.get("total_battery_percent")
        battery = "" if soc is None else f" Battery {soc}%."
        if grid:
            body = "Grid power is back."
            if last and last["event"] == "grid_off":
                about = "" if exact and last["exact"] else "about "
                body = f"The outage lasted {about}{fmt_duration(now - last['time'])}."
            self.send("outage", "Power is back", body + battery)
            return
        left = seconds_left(data, capacity_of(self.config))
        if left:
            battery += f" About {fmt_duration(left)} left at this load."
        limit = self.config.get("high_load_watts") or 0
        heavy = limit and load_of(data) >= limit and (self.config.get("alerts") or {}).get("high_load", True)
        if heavy:
            battery += f" The load is {load_of(data):.0f} W, above your {limit} W limit."
        if self.send("outage", "Power is out", "The Bluetti is running on battery." + battery) and heavy:
            self.load_alerted = True

    def watch_levels(self, previous, data, grid):
        before, after = (previous or {}).get("ctrl_ac"), data.get("ctrl_ac")
        if before is True and after is False:
            self.send("ac_off", "AC output switched off", "Devices plugged into the Bluetti have no power now.")
        limit = self.config.get("high_load_watts") or 0
        load = load_of(data)
        if grid is False and limit and load >= limit:
            if not self.load_alerted:
                self.load_alerted = True
                body = f"Devices are drawing {load:.0f} W from the battery, above your {limit} W limit."
                left = seconds_left(data, capacity_of(self.config))
                if left:
                    body += f" About {fmt_duration(left)} left at this load."
                self.send("high_load", "High load on battery", body)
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
            self.send("low_battery", "Battery is getting low", body)
