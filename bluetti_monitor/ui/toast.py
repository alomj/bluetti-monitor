import logging
import math

import objc
from AppKit import NSColor, NSPanel, NSScreen, NSSound, NSView, NSVisualEffectView
from PyObjCTools import AppHelper

from .drawing import REGULAR, SEMIBOLD, adapt, fill, ink, rounded, stamp, symbol, text, tone

TOAST_STYLES = {
    "Power is out": ("bad", ["bolt.slash.fill"]),
    "Power is back": ("good", ["bolt.fill"]),
    "Monitoring resumed": ("good", ["checkmark.circle.fill"]),
    "Test notification": ("blue", ["bell.fill"]),
}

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
    adapt()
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
