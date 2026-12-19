import logging
import math

import objc
from AppKit import (
    NSBezierPath,
    NSColor,
    NSGraphicsContext,
    NSImage,
    NSMutableAttributedString,
    NSShadow,
    NSTextAlignmentLeft,
    NSTextAlignmentRight,
    NSTrackingActiveAlways,
    NSTrackingArea,
    NSTrackingInVisibleRect,
    NSTrackingMouseEnteredAndExited,
    NSTrackingMouseMoved,
    NSView,
)

from .drawing import BOLD, MEDIUM, REGULAR, SEMIBOLD, adapt, disc, fill, ink, rgb, rounded, stamp, symbol, text, tone

WIDTH = 392
PAD = 18
RING = 108
STROKE = 9
FLOW = 104
GAP = 10
STRIP = 48
TIMELINE = 50
BAR = 19

RINGS = {
    "good": ((45, 212, 191), (74, 222, 128)),
    "warn": ((251, 191, 36), (251, 146, 60)),
    "bad": ((251, 113, 133), (239, 68, 68)),
}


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


def pick_span(spans, share, width):
    reach = 3 / width
    thin = [
        span
        for span in spans
        if span[2] is False and span[0] - reach <= share <= max(span[1], span[0] + 2 / width) + reach
    ]
    if thin:
        return min(thin, key=lambda span: abs((span[0] + span[1]) / 2 - share))
    for span in spans:
        if span[0] <= share <= span[1]:
            return span
    return None


def callout_frame(span, anchor, x, width):
    title = text(span[3], 11, SEMIBOLD, ink(0.95))
    detail = text(span[4], 11, REGULAR, ink(0.6))
    length = 24 + title.size().width + 7 + detail.size().width + 12
    return min(max(x, anchor - length / 2), x + width - length), length, title, detail


def draw_callout(span, anchor, frame, top):
    mood = {True: "good", False: "bad"}.get(span[2], "idle")
    left, length, title, detail = frame
    title_size = title.size()
    height = 24
    bottom = top - 7
    tip = min(max(anchor, left + 12), left + length - 12)
    shape = rounded(left, bottom - height, length, height, 8)
    shape.moveToPoint_((tip - 5.5, bottom - 0.5))
    shape.lineToPoint_((tip, bottom + 5))
    shape.lineToPoint_((tip + 5.5, bottom - 0.5))
    shape.closePath()
    NSGraphicsContext.saveGraphicsState()
    shade = NSShadow.alloc().init()
    shade.setShadowColor_(NSColor.blackColor().colorWithAlphaComponent_(0.32))
    shade.setShadowBlurRadius_(9)
    shade.setShadowOffset_((0, -2))
    shade.set()
    fill(shape, NSColor.controlBackgroundColor())
    NSGraphicsContext.restoreGraphicsState()
    fill(shape, NSColor.controlBackgroundColor())
    edge = rounded(left + 0.5, bottom - height + 0.5, length - 1, height - 1, 7.5)
    edge.setLineWidth_(1)
    ink(0.1).setStroke()
    edge.stroke()
    fill(disc(left + 15, bottom - height / 2, 3.5), tone(mood))
    baseline = bottom - height + (height - title_size.height) / 2
    title.drawAtPoint_((left + 24, baseline))
    detail.drawAtPoint_((left + 24 + title_size.width + 7, baseline))


def draw_timeline(timeline, x, y, width, hover=None):
    chosen, frame, anchor = None, None, None
    if hover is not None:
        chosen = pick_span(timeline.get("spans") or [], min(1.0, max(0.0, (hover - x) / width)), width)
    if chosen is not None:
        anchor = min(max(hover, x), x + width)
        frame = callout_frame(chosen, anchor, x, width)
    caption = text("LAST 24 HOURS", 9.5, SEMIBOLD, ink(0.42), kern=0.6)
    if frame is None or frame[0] > x + caption.size().width + 8:
        caption.drawAtPoint_((x + 2, y))
    color = tone("bad") if timeline["alert"] else ink(0.5)
    summary = text(timeline["summary"], 11, REGULAR, color, align=NSTextAlignmentRight)
    if frame is None or frame[0] + frame[1] < x + width - summary.size().width - 8:
        summary.drawInRect_(((x + width / 3, y - 1), (width * 2 / 3 - 2, 14)))
    top = y + BAR
    track = rounded(x, top, width, 10, 5)
    fill(track, ink(0.07))
    NSGraphicsContext.saveGraphicsState()
    track.addClip()
    if chosen is not None and chosen[2] is None:
        fill(NSBezierPath.bezierPathWithRect_(((x + width * chosen[0], top), (width * (chosen[1] - chosen[0]), 10))), ink(0.2))
    for begin, end, grid in timeline["segments"]:
        left = x + width * begin
        span = max(2.0 if not grid else 1.0, width * (end - begin))
        strength = 1.0 if chosen is None or abs(begin - chosen[0]) < 1e-9 and chosen[2] is not None else 0.4
        shade = tone("good", 0.8 * strength) if grid else tone("bad", strength)
        fill(NSBezierPath.bezierPathWithRect_(((left, top), (span, 10))), shade)
    NSGraphicsContext.restoreGraphicsState()
    for share, label in timeline["ticks"]:
        mark = text(label, 9.5, REGULAR, ink(0.35))
        span = mark.size().width
        left = min(max(x, x + width * share - span / 2), x + width - span)
        if share < 1:
            fill(NSBezierPath.bezierPathWithRect_(((x + width * share, top + 11), (1, 3))), ink(0.2))
        mark.drawAtPoint_((left, top + 15))
    if chosen is not None:
        draw_callout(chosen, anchor, frame, top)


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


def compose(model, draw, hover=None, marks=None):
    if draw:
        adapt()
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
        if marks is not None:
            marks["timeline"] = (PAD + 2, y + BAR, inner - 4)
        if draw:
            draw_timeline(model["timeline"], PAD + 2, y, inner - 4, hover)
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


class Dashboard(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(Dashboard, self).initWithFrame_(frame)
        if self is None:
            return None
        self.model = None
        self.marks = {}
        self.hover = None
        watch = NSTrackingMouseMoved | NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect
        self.addTrackingArea_(NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(self.bounds(), watch, self, None))
        return self

    def isFlipped(self):
        return True

    @objc.python_method
    def show(self, model):
        self.model = model
        self.marks = {}
        self.setFrameSize_((WIDTH, compose(model, False, marks=self.marks)))
        self.setNeedsDisplay_(True)

    @objc.python_method
    def point(self, spot):
        hover = None
        frame = self.marks.get("timeline")
        if spot is not None and frame is not None:
            left, top, width = frame
            if left - 4 <= spot.x <= left + width + 4 and top - 8 <= spot.y <= top + 26:
                hover = spot.x
        if hover != self.hover:
            self.hover = hover
            self.setNeedsDisplay_(True)

    def mouseEntered_(self, event):
        self.point(self.convertPoint_fromView_(event.locationInWindow(), None))

    def mouseMoved_(self, event):
        self.point(self.convertPoint_fromView_(event.locationInWindow(), None))

    def mouseDragged_(self, event):
        self.point(self.convertPoint_fromView_(event.locationInWindow(), None))

    def mouseExited_(self, event):
        self.point(None)

    def viewDidMoveToWindow(self):
        objc.super(Dashboard, self).viewDidMoveToWindow()
        self.point(None)

    @objc.python_method
    def paint(self):
        try:
            compose(self.model, True, hover=self.hover)
        except Exception:
            logging.exception("dashboard paint failed")

    def drawRect_(self, rect):
        if self.model is None:
            return
        self.effectiveAppearance().performAsCurrentDrawingAppearance_(self.paint)
