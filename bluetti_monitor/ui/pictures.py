from AppKit import (
    NSAppearance,
    NSBezierPath,
    NSBitmapImageFileTypePNG,
    NSBitmapImageRep,
    NSColor,
    NSForegroundColorAttributeName,
    NSImage,
    NSMutableAttributedString,
)
from Foundation import NSAffineTransform

from .dashboard import WIDTH, bar_icon, compose
from .toast import TOAST_STYLES, TOAST_WIDTH, paint_toast, toast_height


def toast_picture(path, dark):
    samples = [
        ("Power is out", "The Bluetti is running on battery. Battery 87%. About 9 h 29 min left at this load."),
        ("Power is back", "The outage lasted 1 h 32 min. Battery 64%."),
        ("Bluetooth is off", "Turn Bluetooth back on so Bluetti Monitor can watch the station."),
        ("Test notification", "This is how an outage alert will look."),
    ]
    heights = [toast_height(title, body) for title, body in samples]
    size = (TOAST_WIDTH + 24, sum(heights) + 12 * (len(samples) + 1))
    look = NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")

    def paint():
        NSColor.colorWithCalibratedWhite_alpha_(0.08 if dark else 0.8, 1.0).set()
        NSBezierPath.fillRect_(((0, 0), size))
        top = 12
        for (title, body), height in zip(samples, heights):
            NSColor.colorWithCalibratedWhite_alpha_(0.2 if dark else 0.96, 1.0).set()
            NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((12, top), (TOAST_WIDTH, height)), 16, 16).fill()
            shift = NSAffineTransform.transform()
            shift.translateXBy_yBy_(12, top)
            shift.concat()
            mood, symbols = TOAST_STYLES.get(title, ("warn", ["exclamationmark.triangle.fill"]))
            paint_toast(title, body, mood, symbols)
            back = NSAffineTransform.transform()
            back.translateXBy_yBy_(-12, -top)
            back.concat()
            top += height + 12

    def handler(rect):
        look.performAsCurrentDrawingAppearance_(paint)
        return True

    canvas = NSImage.imageWithSize_flipped_drawingHandler_(size, True, handler)
    output = NSBitmapImageRep.imageRepWithData_(canvas.TIFFRepresentation())
    output.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(path, True)


def picture(controller, path, dark, hover=None):
    model = controller.current
    bar = 30
    size = (WIDTH, compose(model, False) + bar)
    look = NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")
    button = controller.item.button()

    def paint():
        NSColor.colorWithCalibratedWhite_alpha_(0.1 if dark else 0.82, 1.0).set()
        NSBezierPath.fillRect_(((0, 0), (WIDTH, bar)))
        NSColor.colorWithCalibratedWhite_alpha_(0.17 if dark else 0.93, 1.0).set()
        NSBezierPath.fillRect_(((0, bar), (WIDTH, size[1] - bar)))
        x = 14.0
        icon = button.image()
        if icon is not None:
            if model["soc"] is not None and icon.isTemplate():
                icon = bar_icon(model["soc"], model["plugged"], NSColor.labelColor())
            icon.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                ((x, 6), (18, 18)), ((0, 0), (0, 0)), 2, 1.0, True, None
            )
            x += 18
        title = NSMutableAttributedString.alloc().initWithAttributedString_(button.attributedTitle())
        if title.length() and title.attribute_atIndex_effectiveRange_(NSForegroundColorAttributeName, 0, None)[0] is None:
            title.addAttribute_value_range_(NSForegroundColorAttributeName, NSColor.labelColor(), (0, title.length()))
        title.drawAtPoint_((x, 6))
        shift = NSAffineTransform.transform()
        shift.translateXBy_yBy_(0, bar)
        shift.concat()
        compose(model, True, hover=hover)

    def handler(rect):
        look.performAsCurrentDrawingAppearance_(paint)
        return True

    canvas = NSImage.imageWithSize_flipped_drawingHandler_(size, True, handler)
    output = NSBitmapImageRep.imageRepWithData_(canvas.TIFFRepresentation())
    output.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(path, True)
