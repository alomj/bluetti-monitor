import logging
import plistlib
import subprocess
import sys
import threading
import time
from datetime import datetime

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
    NSMutableAttributedString,
    NSStatusBar,
    NSVariableStatusItemLength,
    NSWorkspace,
)
from Foundation import NSURL, NSBundle, NSObject, NSTimer
from PyObjCTools import AppHelper

from ..core import paths
from ..core.config import load_config
from ..core.history import pair_outages, read_events
from ..core.launch import Launch
from ..core.monitor import Monitor
from ..core.readings import seconds_left
from ..core.station import capacity_of, station_label
from ..core.text import fmt_duration, fmt_short, number
from .card import build_card
from .dashboard import WIDTH, Dashboard, bar_icon
from .notifier import Notifier

SYMBOLS = {
    "starting": "bolt",
    "searching": "bolt",
    "offline": "exclamationmark.triangle",
    "bluetooth": "exclamationmark.triangle",
    "paused": "pause.fill",
    "unpaired": "bolt",
    "error": "exclamationmark.triangle",
}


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
        self.settings = None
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
        self.add(self.menu, "settings", "Settings…", "openSettings:", "gearshape")
        self.menu.addItem_(NSMenuItem.separatorItem())
        self.add(self.menu, "quit", f"Quit {paths.APP_NAME}", "quit:")
        self.menu.setDelegate_(self)
        self.item.setMenu_(self.menu)

    def applicationDidFinishLaunching_(self, notification):
        self.notifier = Notifier(self.changed)
        self.monitor = Monitor(self.config, self.changed, self.notifier.send, self.restart, Launch.parse(sys.argv))
        self.render()
        self.monitor.start()
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self, "woke:", "NSWorkspaceDidWakeNotification", None
        )
        if "--open-settings" in sys.argv:
            AppHelper.callLater(2, self.openSettings_, None)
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
            self.monitor.recovery.woke()
            threading.Timer(5, self.monitor.poke).start()

    @objc.python_method
    def restart(self, arguments):
        AppHelper.callAfter(self.relaunch, arguments)

    @objc.python_method
    def relaunch(self, arguments=()):
        logging.info("relaunching %s", " ".join(arguments))
        launch = ["/usr/bin/open", "-g", str(NSBundle.mainBundle().bundlePath())]
        if arguments:
            launch += ["--args", *arguments]
        subprocess.Popen(["/bin/sh", "-c", 'sleep 1; exec "$@"', "sh", *launch], start_new_session=True)
        NSApplication.sharedApplication().terminate_(None)

    def menuWillOpen_(self, menu):
        if self.monitor is None:
            return
        if self.notifier is not None:
            self.notifier.refresh()
        if not self.config.get("station"):
            self.monitor.ask("scan")
            return
        read_at = self.monitor.snapshot().read_at
        if read_at is None or time.time() - read_at > 15:
            self.monitor.poke()

    @objc.python_method
    def changed(self):
        AppHelper.callAfter(self.render)

    def tick_(self, timer):
        self.render()
        stall = self.monitor.recovery.stalled() if self.monitor is not None else None
        if stall is not None:
            self.monitor.recovery.unstick(*stall)

    def togglePause_(self, sender):
        self.monitor.paused = not self.monitor.paused
        self.monitor.poke()
        self.render()

    @objc.python_method
    def set_login(self, enabled):
        if not enabled:
            paths.AGENT.unlink(missing_ok=True)
            return
        paths.AGENT.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "Label": paths.AGENT_LABEL,
            "ProgramArguments": ["/usr/bin/open", "-g", str(NSBundle.mainBundle().bundlePath())],
            "RunAtLoad": True,
        }
        paths.AGENT.write_bytes(plistlib.dumps(payload))

    def openSettings_(self, sender):
        if self.settings is None:
            from .settings import SettingsPanel

            self.settings = SettingsPanel(self)
        self.settings.show()

    def scanStations_(self, sender):
        self.monitor.ask("scan")

    def chooseStation_(self, sender):
        chosen = sender.representedObject()
        self.monitor.ask("select", str(chosen["name"]), str(chosen["address"]))

    def forgetStation_(self, sender):
        self.monitor.ask("forget")

    def reconnectStation_(self, sender):
        logging.info("reconnect asked from the menu")
        self.relaunch()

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
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(paths.LOG)))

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
    def draw(self, snapshot):
        data = snapshot.data or {}
        status = snapshot.status
        soc = data.get("total_battery_percent")
        outage = status == "ok" and snapshot.grid is False

        grid = snapshot.grid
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
            image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(SYMBOLS.get(status, "bolt"), paths.APP_NAME)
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
        self.current = build_card(snapshot, self.config)
        self.dashboard.show(self.current)
        self.draw_history()
        self.draw_stations(snapshot)
        self.items["pause"].setState_(1 if self.monitor is not None and self.monitor.paused else 0)
        if self.settings is not None:
            self.settings.touch()

    @objc.python_method
    def draw_stations(self, snapshot):
        current = self.config.get("station")
        nearby = [tuple(entry[:2]) for entry in snapshot.nearby]
        scanning = snapshot.scanning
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
        entry("Reconnect", "reconnectStation:")
        entry("Forget this station", "forgetStation:", enabled=bool(current))

    @objc.python_method
    def draw_history(self):
        stamp = paths.EVENTS.stat().st_mtime if paths.EVENTS.exists() else 0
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
        return "\n".join(lines)
