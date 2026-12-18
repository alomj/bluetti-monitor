import logging
import math

import objc
from AppKit import (
    NSAppearance,
    NSAttributedString,
    NSBezierPath,
    NSColor,
    NSCompositingOperationSourceOver,
    NSFont,
    NSFontAttributeName,
    NSFontDescriptorSystemDesignRounded,
    NSForegroundColorAttributeName,
    NSGraphicsContext,
    NSImage,
    NSImageSymbolConfiguration,
    NSKernAttributeName,
    NSMutableAttributedString,
    NSMutableParagraphStyle,
    NSParagraphStyleAttributeName,
    NSShadow,
    NSTextAlignmentLeft,
    NSTextAlignmentRight,
    NSView,
)

WIDTH = 392
PAD = 18
RING = 108
STROKE = 9
FLOW = 104
GAP = 10
STRIP = 48
TIMELINE = 50

REGULAR, MEDIUM, SEMIBOLD, BOLD = 0.0, 0.23, 0.3, 0.4

PALETTE = {
    "good": ((52, 211, 153), (5, 150, 105)),
    "bad": ((248, 113, 113), (220, 38, 38)),
    "warn": ((251, 191, 36), (217, 119, 6)),
    "idle": ((156, 163, 175), (107, 114, 128)),
    "blue": ((96, 165, 250), (37, 99, 235)),
    "yellow": ((250, 204, 21), (202, 138, 4)),
    "green": ((52, 211, 153), (5, 150, 105)),
    "purple": ((192, 132, 252), (147, 51, 234)),
    "teal": ((45, 212, 191), (13, 148, 136)),
}

RINGS = {
    "good": ((45, 212, 191), (74, 222, 128)),
    "warn": ((251, 191, 36), (251, 146, 60)),
    "bad": ((251, 113, 133), (239, 68, 68)),
}

DARK = True


def detect_dark():
    look = NSAppearance.currentDrawingAppearance()
    match = look.bestMatchFromAppearancesWithNames_(["NSAppearanceNameAqua", "NSAppearanceNameDarkAqua"])
    return match == "NSAppearanceNameDarkAqua"


def rgb(triple, alpha=1.0):
    red, green, blue = triple
    return NSColor.colorWithSRGBRed_green_blue_alpha_(red / 255, green / 255, blue / 255, alpha)


def tone(name, alpha=1.0):
    return rgb(PALETTE[name][0 if DARK else 1], alpha)


def ink(alpha=1.0):
    return NSColor.labelColor().colorWithAlphaComponent_(alpha)


def font(size, weight=REGULAR, rounded=False):
    base = NSFont.monospacedDigitSystemFontOfSize_weight_(size, weight)
    if rounded:
        descriptor = base.fontDescriptor().fontDescriptorWithDesign_(NSFontDescriptorSystemDesignRounded)
        if descriptor is not None:
            made = NSFont.fontWithDescriptor_size_(descriptor, size)
            if made is not None:
                return made
    return base


def text(string, size, weight=REGULAR, color=None, rounded=False, kern=None, align=None):
    attributes = {
        NSFontAttributeName: font(size, weight, rounded),
        NSForegroundColorAttributeName: color if color is not None else ink(),
    }
    if kern:
        attributes[NSKernAttributeName] = kern
    if align is not None:
        paragraph = NSMutableParagraphStyle.alloc().init()
        paragraph.setLineBreakMode_(4)
        paragraph.setAlignment_(align)
        attributes[NSParagraphStyleAttributeName] = paragraph
    return NSAttributedString.alloc().initWithString_attributes_(string, attributes)


def rounded(x, y, width, height, radius):
    return NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((x, y), (width, height)), radius, radius)


def disc(center_x, center_y, radius):
    return NSBezierPath.bezierPathWithOvalInRect_(
        ((center_x - radius, center_y - radius), (radius * 2, radius * 2))
    )


def fill(path, color):
    color.setFill()
    path.fill()


def symbol(names, point, color, weight=SEMIBOLD):
    for name in names:
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
        if image is None:
            continue
        setup = NSImageSymbolConfiguration.configurationWithPointSize_weight_(point, weight)
        setup = setup.configurationByApplyingConfiguration_(
            NSImageSymbolConfiguration.configurationWithHierarchicalColor_(color)
        )
        made = image.imageWithSymbolConfiguration_(setup)
        return made if made is not None else image
    return None


def stamp(image, center_x, center_y, alpha=1.0):
    if image is None:
        return
    size = image.size()
    rect = ((center_x - size.width / 2, center_y - size.height / 2), (size.width, size.height))
    image.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
        rect, ((0, 0), (0, 0)), NSCompositingOperationSourceOver, alpha, True, None
    )


def soc_tone(soc):
    if soc >= 50:
        return "good"
    if soc >= 20:
        return "warn"
    return "bad"


def arc(center, radius, start, end, width, color, cap=0):
    path = NSBezierPath.bezierPath()
    path.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(center, radius, start, end, False)
    path.setLineWidth_(width)
    path.setLineCapStyle_(cap)
    color.setStroke()
    path.stroke()


def point_on(center, radius, degrees):
    angle = math.radians(degrees)
    return center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)


def blend(first, second, share):
    return tuple(first[index] + (second[index] - first[index]) * share for index in range(3))


def gauge(size, stroke, fraction, colors):
    first, second = colors
    center = (size / 2, size / 2)
    radius = size / 2 - stroke / 2 - 4
    sweep = 360 * max(0.0, min(1.0, fraction))

    full = sweep >= 359.5

    def handler(rect):
        if sweep <= 0:
            return True
        steps = max(2, int(sweep / 3))
        for index in range(steps):
            begin = 270 + sweep * index / steps
            finish = 270 + sweep * (index + 1) / steps + 0.6
            share = (index + 0.5) / steps
            if full:
                share = 1 - abs(2 * share - 1)
            arc(center, radius, begin, finish, stroke, rgb(blend(first, second, share)))
        if not full:
            fill(disc(*point_on(center, radius, 270), stroke / 2), rgb(first))
            fill(disc(*point_on(center, radius, 270 + sweep), stroke / 2), rgb(second))
        return True

    return NSImage.imageWithSize_flipped_drawingHandler_((size, size), True, handler)


def draw_ring(model, x, y, fade):
    soc = max(0, min(100, model["soc"]))
    colors = RINGS[soc_tone(soc)]
    center = (x + RING / 2, y + RING / 2)
    radius = RING / 2 - STROKE / 2 - 4
    arc(center, radius, 0, 360, STROKE, ink(0.08 * fade))
    NSGraphicsContext.saveGraphicsState()
    glow = NSShadow.alloc().init()
    glow.setShadowColor_(rgb(blend(colors[0], colors[1], 0.5), 0.28 * fade))
    glow.setShadowBlurRadius_(7)
    glow.setShadowOffset_((0, 0))
    glow.set()
    stamp(gauge(RING, STROKE, soc / 100, colors), center[0], center[1], fade)
    NSGraphicsContext.restoreGraphicsState()
    figure = NSMutableAttributedString.alloc().init()
    digits = 24 if soc >= 100 else 28
    figure.appendAttributedString_(text(str(soc), digits, BOLD, ink(fade), rounded=True))
    figure.appendAttributedString_(text("%", 12 if soc >= 100 else 13, SEMIBOLD, ink(0.5 * fade), rounded=True))
    size = figure.size()
    lift = 8 if model.get("plugged") else 0
    figure.drawAtPoint_((center[0] - size.width / 2 + 1, center[1] - size.height / 2 - lift))
    if model.get("plugged"):
        stamp(symbol(["bolt.fill"], 11, rgb(colors[1], fade)), center[0], center[1] + 20, 1.0)


def draw_hero(model, x, y, fade):
    block = RING / 2
    for index, (caption, value, suffix, accent) in enumerate(model["hero"][:2]):
        top = y + index * block + 7
        text(caption, 10, SEMIBOLD, ink(0.45 * fade), kern=0.9).drawAtPoint_((x, top))
        color = tone(accent, fade) if accent in ("bad", "warn") else ink(fade)
        line = NSMutableAttributedString.alloc().init()
        line.appendAttributedString_(text(value, 21, SEMIBOLD, color, rounded=True))
        if suffix:
            line.appendAttributedString_(text("  " + suffix, 12.5, MEDIUM, ink(0.45 * fade), rounded=True))
        line.drawAtPoint_((x, top + 14))
    if model.get("backup") and len(model["hero"]) > 1:
        shade = tone("warn", fade) if model.get("strained") else ink(0.5 * fade)
        text(model["backup"], 11, REGULAR, shade).drawAtPoint_((x, y + block + 49))


def connector(start, end, y, color):
    if end - start < 14:
        return
    line = NSBezierPath.bezierPath()
    line.moveToPoint_((start, y))
    line.lineToPoint_((end - 4, y))
    line.setLineWidth_(1.8)
    line.setLineCapStyle_(1)
    line.setLineDash_count_phase_([0.5, 5.5], 2, 0.0)
    color.setStroke()
    line.stroke()
    head = NSBezierPath.bezierPath()
    head.moveToPoint_((end - 5, y - 4))
    head.lineToPoint_((end, y))
    head.lineToPoint_((end - 5, y + 4))
    head.setLineWidth_(1.8)
    head.setLineCapStyle_(1)
    head.setLineJoinStyle_(1)
    head.stroke()


def draw_flow(flow, x, y, width, fade):
    fill(rounded(x, y, width, FLOW, 14), ink(0.055))
    line = y + 32
    places = (("source", x + 34, 0.0), ("battery", x + width / 2, 0.5), ("load", x + width - 34, 1.0))
    for key, center, lean in places:
        node = flow[key]
        shade = fade * (0.45 if node["dim"] else 1.0)
        fill(rounded(center - 18, line - 18, 36, 36, 11), tone(node["tint"], 0.18 * shade))
        stamp(symbol(node["symbols"], 14, tone(node["tint"], shade)), center, line)
        color = tone("bad", shade) if node.get("alert") else ink(shade)
        value = text(node["value"], 16, SEMIBOLD, color, rounded=True)
        label = text(node["label"], 11, REGULAR, ink(0.5 * shade))
        for piece, top in ((value, y + 56), (label, y + 78)):
            span = piece.size().width
            piece.drawAtPoint_((center - 18 + (36 - span) * lean, top))
    idle = ink(0.16 * fade)
    source, load = flow["source"], flow["load"]
    connector(x + 34 + 28, x + width / 2 - 28, line, tone(source["tint"], 0.9 * fade) if source["active"] else idle)
    connector(x + width / 2 + 28, x + width - 34 - 28, line, tone(load["tint"], 0.9 * fade) if load["active"] else idle)


def draw_extras(extras, x, y, fade):
    for extra in extras:
        label = text(extra["text"], 11, MEDIUM, ink(0.8 * fade))
        width = label.size().width + 36
        fill(rounded(x, y, width, 24, 12), ink(0.055))
        stamp(symbol(extra["symbols"], 10.5, tone(extra["tint"], fade)), x + 15, y + 12)
        label.drawAtPoint_((x + 26, y + 5))
        x += width + 8


def draw_timeline(timeline, x, y, width):
    text("LAST 24 HOURS", 9.5, SEMIBOLD, ink(0.42), kern=0.6).drawAtPoint_((x + 2, y))
    color = tone("bad") if timeline["alert"] else ink(0.5)
    text(timeline["summary"], 11, REGULAR, color, align=NSTextAlignmentRight).drawInRect_(((x + width / 2, y - 1), (width / 2 - 2, 14)))
    top = y + 19
    track = rounded(x, top, width, 10, 5)
    fill(track, ink(0.07))
    NSGraphicsContext.saveGraphicsState()
    track.addClip()
    for begin, end, grid in timeline["segments"]:
        left = x + width * begin
        span = max(2.0 if not grid else 1.0, width * (end - begin))
        fill(NSBezierPath.bezierPathWithRect_(((left, top), (span, 10))), tone("good", 0.8) if grid else tone("bad"))
    NSGraphicsContext.restoreGraphicsState()
    for share, label in timeline["ticks"]:
        mark = text(label, 9.5, REGULAR, ink(0.35))
        span = mark.size().width
        left = min(max(x, x + width * share - span / 2), x + width - span)
        if share < 1:
            fill(NSBezierPath.bezierPathWithRect_(((x + width * share, top + 11), (1, 3))), ink(0.2))
        mark.drawAtPoint_((left, top + 15))


def draw_strip(settings, x, y, width, fade):
    fill(rounded(x, y, width, STRIP, 13), ink(0.055))
    cell = width / len(settings)
    for index, (caption, value, state) in enumerate(settings):
        left = x + index * cell
        if index:
            fill(NSBezierPath.bezierPathWithRect_(((left, y + 11), (1, STRIP - 22))), ink(0.08))
        text(caption, 9.5, SEMIBOLD, ink(0.42 * fade), kern=0.6).drawAtPoint_((left + 13, y + 9))
        if state is None:
            text(value, 12.5, SEMIBOLD, ink(0.9 * fade), align=NSTextAlignmentLeft).drawInRect_(((left + 13, y + 24), (cell - 18, 16)))
        elif state:
            fill(disc(left + 16.5, y + 32, 3.5), tone("teal", fade))
            text(value, 12.5, SEMIBOLD, tone("teal", fade)).drawAtPoint_((left + 25, y + 24))
        else:
            ring = disc(left + 16.5, y + 32, 3)
            ring.setLineWidth_(1.2)
            ink(0.3 * fade).setStroke()
            ring.stroke()
            text(value, 12.5, SEMIBOLD, ink(0.4 * fade)).drawAtPoint_((left + 25, y + 24))


def compose(model, draw):
    global DARK
    if draw:
        DARK = detect_dark()
    inner = WIDTH - 2 * PAD
    fade = 0.45 if model.get("dim") else 1.0
    y = 16

    label = text(model["headline"], 12.5, SEMIBOLD, tone(model["tone"]))
    label_size = label.size()
    pill = label_size.width + 36
    if draw:
        fill(rounded(PAD, y, pill, 26, 13), tone(model["tone"], 0.15))
        fill(disc(PAD + 16, y + 13, 4), tone(model["tone"]))
        label.drawAtPoint_((PAD + 26, y + (26 - label_size.height) / 2))
        room = inner - pill - 10
        if model["since"] and room > 40:
            text(model["since"], 11.5, REGULAR, ink(0.5), align=NSTextAlignmentRight).drawInRect_(
                ((PAD + pill + 10, y + 6), (room, 15))
            )
    y += 26

    if model["message"]:
        note = text(model["message"], 11.5, REGULAR, ink(0.55))
        height = math.ceil(note.boundingRectWithSize_options_((inner, 60), 1).size.height)
        if draw:
            note.drawWithRect_options_(((PAD + 2, y + 8), (inner, height)), 1)
        y += 8 + height

    if model["soc"] is not None:
        y += 18
        if draw:
            draw_ring(model, PAD + 2, y, fade)
            draw_hero(model, PAD + RING + 26, y, fade)
        y += RING + (8 if model.get("backup") else 0)

    if model["flow"]:
        y += 18
        if draw:
            draw_flow(model["flow"], PAD, y, inner, fade)
        y += FLOW
        if model["extras"]:
            y += 8
            if draw:
                draw_extras(model["extras"], PAD, y, fade)
            y += 24

    if model["timeline"]:
        y += 16
        if draw:
            draw_timeline(model["timeline"], PAD + 2, y, inner - 4)
        y += TIMELINE

    if model["settings"]:
        y += GAP
        if draw:
            draw_strip(model["settings"], PAD, y, inner, fade)
        y += STRIP

    if model["footer_left"] or model["footer_right"]:
        y += 14
        if draw:
            text(model["footer_left"], 10.5, REGULAR, ink(0.32), align=NSTextAlignmentLeft).drawInRect_(((PAD + 2, y), (inner / 2, 14)))
            color = tone("warn") if model.get("footer_warn") else ink(0.32)
            text(model["footer_right"], 10.5, REGULAR, color, align=NSTextAlignmentRight).drawInRect_(
                ((PAD + inner / 2, y), (inner / 2 - 2, 14))
            )
        y += 14
    return y + 10


def bar_icon(soc, plugged, color=None):
    size = 18.0
    paint = color if color is not None else NSColor.blackColor()
    center = (size / 2, size / 2)

    def handler(rect):
        arc(center, 7.0, 0, 360, 2.2, paint.colorWithAlphaComponent_(0.28))
        share = max(0, min(100, soc)) / 100
        if share > 0:
            arc(center, 7.0, 270, 270 + 360 * share, 2.2, paint, cap=1)
        glyph = symbol(["bolt.fill"] if plugged else ["minus"], 7.5, paint, BOLD)
        stamp(glyph, center[0], center[1])
        return True

    image = NSImage.imageWithSize_flipped_drawingHandler_((size, size), True, handler)
    image.setTemplate_(color is None)
    return image


TOAST_WIDTH = 368


def toast_parts(title, body):
    head = text(title, 13.5, SEMIBOLD)
    note = text(body, 12, REGULAR, ink(0.72))
    room = TOAST_WIDTH - 62 - 16
    tall = math.ceil(note.boundingRectWithSize_options_((room, 200), 1).size.height)
    return head, note, room, tall, max(36, 22 + tall) + 28


def toast_height(title, body):
    return toast_parts(title, body)[4]


def paint_toast(title, body, mood, symbols):
    global DARK
    DARK = detect_dark()
    head, note, room, tall, height = toast_parts(title, body)
    fill(rounded(14, 14, 36, 36, 10), tone(mood, 0.2))
    stamp(symbol(symbols, 15, tone(mood)), 32, 32)
    head.drawAtPoint_((62, 12))
    note.drawWithRect_options_(((62, 34), (room, tall)), 1)


class ToastView(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(ToastView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.content = None
        self.on_click = None
        return self

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def mouseDown_(self, event):
        if self.on_click is not None:
            self.on_click()

    @objc.python_method
    def paint(self):
        try:
            paint_toast(*self.content)
        except Exception:
            logging.exception("toast paint failed")

    def drawRect_(self, rect):
        if self.content is None:
            return
        self.effectiveAppearance().performAsCurrentDrawingAppearance_(self.paint)


class Dashboard(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(Dashboard, self).initWithFrame_(frame)
        if self is None:
            return None
        self.model = None
        return self

    def isFlipped(self):
        return True

    @objc.python_method
    def show(self, model):
        self.model = model
        self.setFrameSize_((WIDTH, compose(model, False)))
        self.setNeedsDisplay_(True)

    @objc.python_method
    def paint(self):
        try:
            compose(self.model, True)
        except Exception:
            logging.exception("dashboard paint failed")

    def drawRect_(self, rect):
        if self.model is None:
            return
        self.effectiveAppearance().performAsCurrentDrawingAppearance_(self.paint)
