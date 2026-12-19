import time
from pathlib import Path

from AppKit import (
    NSAppearance,
    NSBezierPath,
    NSBitmapImageFileTypePNG,
    NSBitmapImageRep,
    NSColor,
    NSGraphicsContext,
    NSImage,
    NSShadow,
)
from Foundation import NSAffineTransform

from bluetti_monitor.core.config import DEFAULTS
from bluetti_monitor.ui import drawing
from bluetti_monitor.ui.dashboard import WIDTH, bar_icon, compose
from bluetti_monitor.ui.drawing import BOLD, MEDIUM, REGULAR, fill, ink, rounded, stamp, symbol, text
from bluetti_monitor.ui.settings import SettingsPanel
from bluetti_monitor.ui.toast import TOAST_STYLES, TOAST_WIDTH, paint_toast, toast_height

ROW = 24
EDGE = 6
RULE = 11
BAR = 30
MARGIN = 18
SCALE = 2


def rgb(red, green, blue, alpha=1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(red / 255, green / 255, blue / 255, alpha)


def demo_snapshot(now):
    hour = 3600
    watched = [(now - 20 * hour, now - 9 * hour, True), (now - 9 * hour, now - 7.5 * hour, False)]
    watched += [(now - 7.5 * hour, now - 5 * hour, True), (now - 2 * hour, now, True)]
    samples = []
    for begin, end, state in watched:
        moment = begin
        while moment < end:
            samples.append((moment, state))
            moment += 60
    return {
        "status": "ok",
        "message": "",
        "read_at": now,
        "grid": True,
        "grid_since": None,
        "grid_since_exact": False,
        "failures": 0,
        "nearby": [],
        "scanning": False,
        "samples": samples,
        "data": {
            "total_battery_percent": 87,
            "ac_input_voltage": "231.4",
            "ac_input_frequency": "50",
            "ac_input_current": "0.7",
            "ac_input_power": 120,
            "dc_input_power": 0,
            "ac_output_power": 95,
            "dc_output_power": 0,
            "ctrl_ac": True,
            "ctrl_dc": False,
            "ctrl_charging_mode": "STANDARD",
            "ctrl_power_lifting": True,
            "ctrl_eco_ac": True,
            "ctrl_eco_dc": False,
        },
    }


def rows_of(controller, menu):
    rows = []
    for item in menu.itemArray():
        if item.isHidden():
            continue
        if item.isSeparatorItem():
            rows.append({"kind": "rule"})
        elif item.view() is not None:
            rows.append({"kind": "card"})
        else:
            key = next((name for name, known in controller.items.items() if known == item), None)
            rows.append(
                {
                    "kind": "item",
                    "title": str(item.title()),
                    "checked": bool(item.state()),
                    "icon": controller.icons.get(key),
                    "more": bool(item.hasSubmenu()),
                    "enabled": bool(item.isEnabled()),
                    "menu": item.submenu(),
                }
            )
    return rows


def measure(rows, model):
    icons = any(row.get("icon") for row in rows)
    left = EDGE + 22 + (24 if icons else 0)
    width, height = 0.0, EDGE * 2
    for row in rows:
        if row["kind"] == "rule":
            height += RULE
        elif row["kind"] == "card":
            width = max(width, WIDTH)
            height += compose(model, False)
        else:
            span = text(row["title"], 13).size().width + left + 18 + (18 if row["more"] else 0)
            width = max(width, span)
            height += ROW
    return max(width, 190.0), height, left


def draw_panel(rows, x, y, model, chosen=None):
    width, height, left = measure(rows, model)
    shape = rounded(x, y, width, height, 13)
    NSGraphicsContext.saveGraphicsState()
    shadow = NSShadow.alloc().init()
    shadow.setShadowColor_(NSColor.blackColor().colorWithAlphaComponent_(0.5))
    shadow.setShadowBlurRadius_(30)
    shadow.setShadowOffset_((0, -12))
    shadow.set()
    fill(shape, rgb(40, 41, 45) if drawing.DARK else rgb(244, 244, 246))
    NSGraphicsContext.restoreGraphicsState()
    shape.setLineWidth_(1)
    ink(0.14).setStroke()
    shape.stroke()
    spots = {}
    top = y + EDGE
    for row in rows:
        if row["kind"] == "rule":
            fill(NSBezierPath.bezierPathWithRect_(((x + 14, top + 5), (width - 28, 1))), ink(0.12))
            top += RULE
            continue
        if row["kind"] == "card":
            shift = NSAffineTransform.transform()
            shift.translateXBy_yBy_(x, top)
            shift.concat()
            tall = compose(model, True)
            back = NSAffineTransform.transform()
            back.translateXBy_yBy_(-x, -top)
            back.concat()
            top += tall
            continue
        lit = chosen is not None and row["title"].startswith(chosen)
        if lit:
            fill(rounded(x + 5, top, width - 10, ROW, 7), rgb(10, 132, 255))
        tint = NSColor.whiteColor() if lit else ink(1.0 if row["enabled"] else 0.32)
        if row["checked"]:
            stamp(symbol(["checkmark"], 10, tint, BOLD), x + EDGE + 12, top + ROW / 2)
        if row["icon"]:
            stamp(symbol([row["icon"]], 12.5, tint, MEDIUM), x + EDGE + 22 + 10, top + ROW / 2)
        text(row["title"], 13, REGULAR, tint).drawAtPoint_((x + left, top + 4))
        if row["more"]:
            faint = NSColor.whiteColor() if lit else ink(0.5)
            stamp(symbol(["chevron.right"], 9, faint, BOLD), x + width - 16, top + ROW / 2)
        spots[row["title"]] = top
        top += ROW
    return spots


def backdrop(width, height):
    fill(NSBezierPath.bezierPathWithRect_(((0, 0), (width, height))), rgb(24, 31, 43))
    fill(NSBezierPath.bezierPathWithRect_(((0, 0), (width, BAR))), NSColor.blackColor().colorWithAlphaComponent_(0.38))
    clock = text("Fri 18 Dec  12:34", 13, MEDIUM, NSColor.whiteColor())
    edge = width - 14 - clock.size().width
    clock.drawAtPoint_((edge, 7))
    for name in ("switch.2", "wifi", "battery.75percent"):
        edge -= 30
        stamp(symbol([name], 13, NSColor.whiteColor(), MEDIUM), edge + 8, BAR / 2)
    return edge


def status_item(controller, model, right, lit):
    title = controller.item.button().attributedTitle()
    label = text(str(title.string()), 13, MEDIUM, NSColor.whiteColor())
    span = 18 + label.size().width + 14
    left = right - 10 - span
    if lit:
        fill(rounded(left - 2, 4, span + 4, BAR - 8, 6), NSColor.whiteColor().colorWithAlphaComponent_(0.2))
    if model["soc"] is not None:
        icon = bar_icon(model["soc"], model["plugged"], NSColor.whiteColor())
    else:
        icon = symbol(["bolt"], 13, NSColor.whiteColor(), MEDIUM)
    stamp(icon, left + 12, BAR / 2)
    label.drawAtPoint_((left + 22, 7))
    return left + span


def picture(path, size, draw):
    width, height = size
    look = NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua")

    def paint():
        drawing.DARK = True
        draw()

    def handler(rect):
        look.performAsCurrentDrawingAppearance_(paint)
        return True

    image = NSImage.imageWithSize_flipped_drawingHandler_(size, True, handler)
    bitmap = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, int(width * SCALE), int(height * SCALE), 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0
    )
    bitmap.setSize_(size)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap))
    image.drawInRect_fromRect_operation_fraction_(((0, 0), size), ((0, 0), (0, 0)), 2, 1.0)
    NSGraphicsContext.restoreGraphicsState()
    bitmap.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(path), True)


def scene(controller, snapshot, trail, path):
    controller.draw(snapshot)
    model = controller.current
    levels = [rows_of(controller, controller.menu)]
    for label in trail:
        parent = next(row for row in levels[-1] if row["kind"] == "item" and row["title"].startswith(label))
        levels.append(rows_of(controller, parent["menu"]))
    sizes = [measure(rows, model) for rows in levels]
    width = sum(size[0] for size in sizes) + MARGIN * 2 + 6
    width = max(width, sizes[0][0] + 150)

    def layout(draw):
        right = width - MARGIN
        x, y = right - sizes[0][0], BAR + 4
        bottom = 0
        for depth, rows in enumerate(levels):
            chosen = trail[depth] if depth < len(trail) else None
            spots = draw_panel(rows, x, y, model, chosen) if draw else None
            bottom = max(bottom, y + sizes[depth][1])
            if depth + 1 < len(levels):
                if spots is None:
                    spots = {}
                    top = y + EDGE
                    for row in rows:
                        if row["kind"] == "item":
                            spots[row["title"]] = top
                            top += ROW
                        elif row["kind"] == "rule":
                            top += RULE
                        else:
                            top += compose(model, False)
                anchor = next(top for title, top in spots.items() if title.startswith(trail[depth]))
                x = x - sizes[depth + 1][0] + 4
                y = anchor - EDGE
        return bottom

    height = layout(False) + MARGIN + 8

    def draw():
        edge = backdrop(width, height)
        status_item(controller, model, edge, True)
        layout(True)

    picture(path, (width, height), draw)


def banner(path):
    title, body = "Power is out", "The Bluetti is running on battery. Battery 87%. About 9 h 29 min left at this load."
    tall = toast_height(title, body)
    width, height = TOAST_WIDTH + 190, BAR + tall + 44

    def draw():
        backdrop(width, height)
        x, y = width - TOAST_WIDTH - 16, BAR + 12
        shape = rounded(x, y, TOAST_WIDTH, tall, 16)
        NSGraphicsContext.saveGraphicsState()
        shadow = NSShadow.alloc().init()
        shadow.setShadowColor_(NSColor.blackColor().colorWithAlphaComponent_(0.5))
        shadow.setShadowBlurRadius_(26)
        shadow.setShadowOffset_((0, -10))
        shadow.set()
        fill(shape, rgb(44, 45, 50))
        NSGraphicsContext.restoreGraphicsState()
        shift = NSAffineTransform.transform()
        shift.translateXBy_yBy_(x, y)
        shift.concat()
        mood, symbols = TOAST_STYLES[title]
        paint_toast(title, body, mood, symbols)

    picture(path, (width, height), draw)


def window(panel, index, path):
    shot = panel.capture(index)
    size = shot.size()
    edge = 44
    width, height = size.width + edge * 2, size.height + edge * 2

    def draw():
        fill(NSBezierPath.bezierPathWithRect_(((0, 0), (width, height))), rgb(24, 31, 43))
        frame = rounded(edge, edge, size.width, size.height, 13)
        NSGraphicsContext.saveGraphicsState()
        shadow = NSShadow.alloc().init()
        shadow.setShadowColor_(NSColor.blackColor().colorWithAlphaComponent_(0.5))
        shadow.setShadowBlurRadius_(30)
        shadow.setShadowOffset_((0, -12))
        shadow.set()
        fill(frame, rgb(38, 40, 46))
        NSGraphicsContext.restoreGraphicsState()
        frame.setLineWidth_(1)
        ink(0.14).setStroke()
        frame.stroke()
        fill(NSBezierPath.bezierPathWithOvalInRect_(((edge + 13, edge + 12), (12, 12))), rgb(255, 95, 87))
        shot.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
            ((edge, edge), (size.width, size.height)), ((0, 0), (0, 0)), 2, 1.0, True, None
        )

    picture(path, (width, height), draw)


def build(controller, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    now = time.time()
    demo = {"address": "demo", "name": "AC1802401000000000", "type": "AC180", "encrypted": True}
    controller.config = dict(DEFAULTS, station=demo)
    ready = demo_snapshot(now)
    scene(controller, ready, [], folder / "connected.png")
    panel = SettingsPanel(controller)
    window(panel, 0, folder / "settings-general.png")
    window(panel, 1, folder / "settings-alerts.png")
    nearby = dict(ready, nearby=[("AC1802401000000000", "demo", -60), ("EB3A2301000000111", "other", -72)])
    scene(controller, nearby, ["Station"], folder / "station.png")
    controller.config = dict(DEFAULTS, station=None)
    controller.stations_stamp = None
    first = dict(ready, status="searching", data=None, grid=None, read_at=None, samples=[])
    scene(controller, first, [], folder / "searching.png")
    banner(folder / "banner.png")
    print("guide pictures written to", folder)
