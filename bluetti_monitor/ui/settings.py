import logging

import objc
from AppKit import (
    NSApplication,
    NSBeep,
    NSBezierPath,
    NSButton,
    NSColor,
    NSFont,
    NSImage,
    NSImageSymbolConfiguration,
    NSImageView,
    NSPopUpButton,
    NSSegmentedControl,
    NSSwitch,
    NSTextAlignmentRight,
    NSTextField,
    NSView,
    NSVisualEffectView,
    NSWindow,
)
from Foundation import NSObject

from ..core import paths
from ..core.config import ALERTS, INTERVALS, save_config
from ..core.station import CAPACITY_WH, station_label
from ..core.text import parse_capacity, parse_number
from .drawing import adapt, fill, ink, rounded, stamp, symbol, tone

WIDTH = 520
PAD = 20
INSET = 14
BADGE = 30
TALL = 52
SHORT = 40
TOP = 104

ROWS = {
    "interval": (["timer"], "blue"),
    "detail": (["gauge.with.dots.needle.33percent", "gauge"], "teal"),
    "login": (["power"], "green"),
    "station": (["antenna.radiowaves.left.and.right"], "purple"),
    "capacity": (["battery.100percent"], "green"),
    "log": (["doc.text"], "idle"),
    "delivery": (["bell.badge", "bell"], "blue"),
    "test": (["paperplane.fill", "paperplane"], "teal"),
    "system": (["gearshape"], "idle"),
}

NOTES = {
    "outage": ("Power outage and return", "When grid power goes off and when it comes back.", ["bolt.slash.fill"], "bad"),
    "low_battery": ("Low battery", "At 20% and 10% during an outage.", ["battery.25percent"], "warn"),
    "high_load": ("High load on battery", "When your devices draw more than the load limit.", ["flame.fill", "bolt.fill"], "warn"),
    "ac_off": ("AC output switched off", "For example when ECO mode turns the output off.", ["poweroutlet.type.f.fill", "bolt.fill"], "yellow"),
    "lost_contact": ("Lost contact with the station", "After 10 minutes without a reading.", ["wifi.slash"], "purple"),
    "bluetooth": ("Bluetooth problems", "When Bluetooth is off or blocked for this app.", ["dot.radiowaves.left.and.right"], "blue"),
}


class Pane(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(Pane, self).initWithFrame_(frame)
        if self is None:
            return None
        self.groups = []
        self.rules = []
        self.badges = []
        return self

    def isFlipped(self):
        return True

    @objc.python_method
    def paint(self):
        adapt()
        for x, y, width, height in self.groups:
            fill(rounded(x, y, width, height, 12), ink(0.055))
        for x, y, width in self.rules:
            fill(NSBezierPath.bezierPathWithRect_(((x, y), (width, 1))), ink(0.08))
        for x, y, symbols, tint in self.badges:
            fill(rounded(x, y - BADGE / 2, BADGE, BADGE, 8), tone(tint, 0.2))
            stamp(symbol(symbols, 13, tone(tint)), x + BADGE / 2, y)

    def drawRect_(self, rect):
        try:
            self.effectiveAppearance().performAsCurrentDrawingAppearance_(self.paint)
        except Exception:
            logging.exception("settings paint failed")


class Target(NSObject):
    def init(self):
        self = objc.super(Target, self).init()
        if self is None:
            return None
        self.handlers = {}
        return self

    def fire_(self, sender):
        try:
            self.handlers[int(sender.tag())](sender)
        except Exception:
            logging.exception("settings action failed")


def label(string, size=13.0, weight=0.0, color=None):
    made = NSTextField.labelWithString_(string)
    made.setFont_(NSFont.systemFontOfSize_weight_(size, weight))
    if color is not None:
        made.setTextColor_(color)
    made.sizeToFit()
    return made


class Form:
    def __init__(self):
        self.view = Pane.alloc().initWithFrame_(((0, 0), (WIDTH, 10)))
        self.y = 0.0
        self.top = None
        self.fresh = True

    def header(self, title):
        self.y += 18
        made = label(title.upper(), 10.5, 0.3, NSColor.secondaryLabelColor())
        made.setFrameOrigin_((PAD + 6, self.y))
        self.view.addSubview_(made)
        self.y += 22

    def begin(self):
        self.top = self.y
        self.fresh = True

    def row(self, title, note=None, controls=(), badge=None, indent=0):
        height = TALL if note else SHORT
        left = PAD + INSET + indent
        shift = BADGE + 12 if badge else 0
        if not self.fresh:
            self.view.rules.append((left + shift, self.y, WIDTH - PAD - INSET - left - shift))
        self.fresh = False
        if badge:
            self.view.badges.append((left, self.y + height / 2, badge[0], badge[1]))
            left += shift
        right = WIDTH - PAD - INSET
        for control in reversed(controls):
            size = control.frame().size
            control.setFrameOrigin_((right - size.width, self.y + (height - size.height) / 2))
            self.view.addSubview_(control)
            right -= size.width + 8
        heading = label(title, 13.0, 0.23)
        heading.setFrameOrigin_((left, self.y + (9 if note else (height - heading.frame().size.height) / 2)))
        self.view.addSubview_(heading)
        detail = None
        if note is not None:
            detail = label(note, 11.0, 0.0, NSColor.secondaryLabelColor())
            detail.setLineBreakMode_(4)
            detail.setFrame_(((left, self.y + 28), (right - left - 6, 15)))
            self.view.addSubview_(detail)
        self.y += height
        return detail

    def end(self):
        self.view.groups.append((PAD, self.top, WIDTH - 2 * PAD, self.y - self.top))

    def finish(self):
        self.y += PAD
        self.view.setFrameSize_((WIDTH, self.y))
        return self.view


def glyph(name):
    image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    return image.imageWithSymbolConfiguration_(NSImageSymbolConfiguration.configurationWithPointSize_weight_(14.0, 0.23))


class NumberBox:
    def __init__(self, panel, unit, read, write):
        self.panel = panel
        self.read = read
        self.write = write
        self.editing = False
        self.field = NSTextField.alloc().initWithFrame_(((0, 0), (72, 22)))
        self.field.setAlignment_(NSTextAlignmentRight)
        panel.bind(self.field, lambda sender: self.commit())
        self.unit = label(unit)
        self.button = NSButton.buttonWithImage_target_action_(glyph("pencil"), None, None)
        self.button.setBordered_(False)
        self.button.setFrameSize_((26, 24))
        panel.bind(self.button, lambda sender: self.press())
        self.controls = [self.field, self.unit, self.button]
        self.home = None
        self.show()

    def settle(self, editing):
        if self.home is None:
            if self.field.superview() is None:
                return
            origin = self.field.frame().origin
            self.home = (origin.x, origin.y)
        x, y = self.home
        self.field.setFrame_(((x, y), (72, 22)) if editing else ((x, y + 3), (72, 17)))

    def show(self):
        self.editing = False
        shown, _, _ = self.read()
        self.field.setEditable_(False)
        self.field.setSelectable_(False)
        self.field.setBezeled_(False)
        self.field.setDrawsBackground_(False)
        self.field.setTextColor_(NSColor.secondaryLabelColor())
        self.field.setStringValue_(shown)
        self.settle(False)
        self.button.setImage_(glyph("pencil"))
        self.button.setContentTintColor_(NSColor.secondaryLabelColor())
        self.button.setToolTip_("Edit")

    def edit(self):
        self.editing = True
        _, current, hint = self.read()
        self.field.setBezeled_(True)
        self.field.setBezelStyle_(1)
        self.field.setDrawsBackground_(True)
        self.field.setEditable_(True)
        self.field.setTextColor_(NSColor.labelColor())
        self.field.setStringValue_(current)
        self.field.setPlaceholderString_(hint)
        self.settle(True)
        self.button.setImage_(glyph("checkmark.circle.fill"))
        self.button.setContentTintColor_(NSColor.controlAccentColor())
        self.button.setToolTip_("Save")
        window = self.panel.window
        if window is not None:
            window.makeFirstResponder_(self.field)

    def press(self):
        if self.editing:
            self.commit()
        else:
            self.edit()

    def commit(self):
        if not self.editing:
            return
        if not self.write(str(self.field.stringValue())):
            NSBeep()
            return
        window = self.panel.window
        if window is not None:
            window.makeFirstResponder_(None)
        self.show()


class SettingsPanel:
    def __init__(self, controller):
        self.controller = controller
        self.window = None
        self.target = Target.alloc().init()
        self.panes = []
        self.switches = {}

    @property
    def config(self):
        return self.controller.config

    def bind(self, control, handler):
        tag = len(self.target.handlers) + 1
        self.target.handlers[tag] = handler
        control.setTag_(tag)
        control.setTarget_(self.target)
        control.setAction_("fire:")
        return control

    def toggle(self, handler):
        made = NSSwitch.alloc().initWithFrame_(((0, 0), (40, 24)))
        made.sizeToFit()
        return self.bind(made, lambda sender: handler(bool(sender.state())))

    def capacity_values(self):
        chosen = self.config.get("capacity_wh")
        rated = CAPACITY_WH.get((self.config.get("station") or {}).get("type"))
        shown = str(chosen) if chosen else (str(rated) if rated else "Not set")
        return shown, str(chosen) if chosen else "", str(rated) if rated else ""

    def limit_values(self):
        limit = str(self.config.get("high_load_watts") or "")
        return limit, limit, "500"

    def push(self, title, handler):
        made = NSButton.buttonWithTitle_target_action_(title, None, None)
        made.sizeToFit()
        return self.bind(made, lambda sender: handler())

    def build(self):
        general = Form()
        general.header("Monitoring")
        general.begin()
        self.interval = NSPopUpButton.alloc().initWithFrame_pullsDown_(((0, 0), (150, 26)), False)
        self.interval.addItemsWithTitles_([title for _, title in INTERVALS])
        self.interval.sizeToFit()
        self.bind(self.interval, lambda sender: self.set_interval(INTERVALS[int(sender.indexOfSelectedItem())][0]))
        general.row("Check every", "How often the station is read.", [self.interval], ROWS["interval"])
        self.detail = self.toggle(self.set_detail)
        general.row("Show load in menu bar", "The watts next to the charge, or the time left in an outage.", [self.detail], ROWS["detail"])
        self.login = self.toggle(self.set_login)
        general.row("Start at login", "Open Bluetti Monitor every time you log in.", [self.login], ROWS["login"])
        general.end()
        general.header("Station")
        general.begin()
        self.station = label("", 13.0, 0.0, NSColor.secondaryLabelColor())
        self.station.setAlignment_(NSTextAlignmentRight)
        self.station.setFrameSize_((200, 17))
        general.row("Connected to", "Change it from the Station menu.", [self.station], ROWS["station"])
        self.capacity = NumberBox(self, "Wh", self.capacity_values, self.set_capacity)
        general.row("Battery capacity", "Save it empty to use the rated value.", self.capacity.controls, ROWS["capacity"])
        general.end()
        general.header("Help")
        general.begin()
        general.row("Log", "A record of readings, alerts and problems.", [self.push("Open Log", self.open_log)], ROWS["log"])
        general.end()

        alerts = Form()
        alerts.header("Delivery")
        alerts.begin()
        self.delivery = alerts.row("How alerts appear", " ", (), ROWS["delivery"])
        alerts.row("Test alert", "Shows one alert so you can see and hear it.", [self.push("Send", self.send_test)], ROWS["test"])
        alerts.row("macOS notifications", "Allow or change them for this app.", [self.push("Open Settings…", self.open_notifications)], ROWS["system"])
        alerts.end()
        alerts.header("Alert me about")
        alerts.begin()
        for key, _ in ALERTS:
            title, note, symbols, tint = NOTES[key]
            self.switches[key] = self.toggle(lambda state, key=key: self.set_alert(key, state))
            alerts.row(title, note, [self.switches[key]], (symbols, tint))
            if key == "high_load":
                self.limit = NumberBox(self, "W", self.limit_values, self.set_limit)
                alerts.row("Load limit", None, self.limit.controls, None, indent=BADGE + 12)
        alerts.end()
        self.panes = [general.finish(), alerts.finish()]

        height = TOP + self.panes[0].frame().size.height
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (WIDTH, height)), 1 | 2 | (1 << 15), 2, False
        )
        self.window.setTitle_("Bluetti Monitor Settings")
        self.window.setTitleVisibility_(1)
        self.window.setTitlebarAppearsTransparent_(True)
        self.window.setMovableByWindowBackground_(True)
        self.window.setReleasedWhenClosed_(False)
        for button in (1, 2):
            control = self.window.standardWindowButton_(button)
            if control is not None:
                control.setHidden_(True)
        backdrop = NSVisualEffectView.alloc().initWithFrame_(((0, 0), (WIDTH, height)))
        backdrop.setMaterial_(7)
        backdrop.setBlendingMode_(0)
        backdrop.setState_(1)
        self.root = Pane.alloc().initWithFrame_(((0, 0), (WIDTH, height)))
        self.root.setAutoresizingMask_(2 | 16)
        backdrop.addSubview_(self.root)

        picture = NSImageView.alloc().initWithFrame_(((PAD + 2, 36), (48, 48)))
        picture.setImage_(NSApplication.sharedApplication().applicationIconImage())
        picture.setImageScaling_(3)
        self.root.addSubview_(picture)
        name = label("Bluetti Monitor", 17.0, 0.3)
        name.setFrameOrigin_((PAD + 62, 40))
        self.root.addSubview_(name)
        self.status = label(" ", 12.0, 0.0, NSColor.secondaryLabelColor())
        self.status.setLineBreakMode_(4)
        self.status.setFrame_(((PAD + 62, 63), (230, 16)))
        self.root.addSubview_(self.status)

        self.tabs = NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
            ["General", "Alerts"], 0, None, None
        )
        for index, glyph in enumerate(("gearshape", "bell")):
            self.tabs.setImage_forSegment_(NSImage.imageWithSystemSymbolName_accessibilityDescription_(glyph, None), index)
            self.tabs.setWidth_forSegment_(96, index)
        self.tabs.setSelectedSegment_(0)
        self.tabs.sizeToFit()
        self.bind(self.tabs, lambda sender: self.choose(int(sender.selectedSegment())))
        size = self.tabs.frame().size
        self.tabs.setFrameOrigin_((WIDTH - PAD - size.width, 48))
        self.root.addSubview_(self.tabs)
        for index, pane in enumerate(self.panes):
            pane.setFrameOrigin_((0, TOP))
            pane.setHidden_(index != 0)
            self.root.addSubview_(pane)
        self.window.setContentView_(backdrop)
        self.window.center()

    def choose(self, index):
        for position, pane in enumerate(self.panes):
            pane.setHidden_(position != index)
        self.tabs.setSelectedSegment_(index)
        height = TOP + self.panes[index].frame().size.height
        old = self.window.frame()
        new = self.window.frameRectForContentRect_(((0, 0), (WIDTH, height)))
        origin = (old.origin.x, old.origin.y + old.size.height - new.size.height)
        self.window.setFrame_display_animate_((origin, (new.size.width, new.size.height)), True, self.window.isVisible())

    def sync(self):
        config = self.config
        seconds = [value for value, _ in INTERVALS]
        if config["poll_seconds"] in seconds:
            self.interval.selectItemAtIndex_(seconds.index(config["poll_seconds"]))
        self.detail.setState_(1 if config.get("bar_detail", True) else 0)
        self.login.setState_(1 if paths.AGENT.exists() else 0)
        self.capacity.show()
        self.limit.show()
        chosen = config.get("alerts") or {}
        for key, control in self.switches.items():
            control.setState_(1 if chosen.get(key, True) else 0)
        self.touch()

    def touch(self):
        if self.window is None:
            return
        notifier = self.controller.notifier
        if notifier is not None and notifier.native:
            self.delivery.setStringValue_("As macOS notifications.")
        else:
            self.delivery.setStringValue_("As the app's own banner, because macOS notifications are off.")
        self.station.setStringValue_(station_label(self.config.get("station")) or "No station yet")
        model = self.controller.current or {}
        line = model.get("headline") or "Starting…"
        if model.get("soc") is not None:
            line += f" · battery {model['soc']}%"
        self.status.setStringValue_(line)

    def show(self):
        if self.window is None:
            self.build()
        self.sync()
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)

    def store(self):
        save_config(self.config)
        self.controller.render()

    def set_interval(self, seconds):
        self.config["poll_seconds"] = int(seconds)
        self.store()
        if self.controller.monitor is not None:
            self.controller.monitor.poke()

    def set_detail(self, state):
        self.config["bar_detail"] = bool(state)
        self.store()

    def set_login(self, state):
        self.controller.set_login(bool(state))
        self.controller.render()

    def set_alert(self, key, state):
        alerts = dict(self.config.get("alerts") or {})
        alerts[key] = bool(state)
        self.config["alerts"] = alerts
        self.store()

    def set_limit(self, text):
        try:
            value = parse_number(text, "w", 50, 20000)
        except ValueError:
            value = None
        if value is None:
            return False
        self.config["high_load_watts"] = value
        self.store()
        return True

    def set_capacity(self, text):
        try:
            value = parse_capacity(text)
        except ValueError:
            return False
        self.config["capacity_wh"] = value
        self.store()
        return True

    def open_log(self):
        self.controller.openLog_(None)

    def open_notifications(self):
        self.controller.openNotificationSettings_(None)

    def send_test(self):
        self.controller.testNotification_(None)

    def capture(self, index, dark=True):
        from AppKit import NSAppearance, NSBitmapImageRep

        if self.window is None:
            self.build()
        self.sync()
        self.choose(index)
        look = NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")
        self.window.setAppearance_(look)
        root = self.root
        root.layoutSubtreeIfNeeded()
        size = root.bounds().size
        bitmap = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, int(size.width * 2), int(size.height * 2), 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0
        )
        bitmap.setSize_(size)
        root.cacheDisplayInRect_toBitmapImageRep_(root.bounds(), bitmap)
        return bitmap
