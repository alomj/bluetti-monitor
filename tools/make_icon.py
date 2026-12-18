import subprocess
import sys
import tempfile
from pathlib import Path

from AppKit import (
    NSBezierPath,
    NSBitmapImageFileTypePNG,
    NSBitmapImageRep,
    NSColor,
    NSGradient,
    NSGraphicsContext,
    NSShadow,
)
from Foundation import NSAffineTransform

BASE = 1024
TILE_TOP = "#2CBBA8"
TILE_BOTTOM = "#0E6B63"
SHADOW = "#042F2B"
BODY_TOP = "#FFFFFF"
BODY_BOTTOM = "#E1E8F0"
HANDLE = "#F8FAFC"
SCREEN = "#0F172A"
ACCENT = "#2DD4BF"
BOLT = [(0.62, 0.00), (0.10, 0.58), (0.44, 0.58), (0.34, 1.00), (0.90, 0.38), (0.55, 0.38)]


def rgb(code, alpha=1.0):
    code = code.lstrip("#")
    red, green, blue = (int(code[index:index + 2], 16) / 255 for index in (0, 2, 4))
    return NSColor.colorWithSRGBRed_green_blue_alpha_(red, green, blue, alpha)


def white(alpha):
    return NSColor.whiteColor().colorWithAlphaComponent_(alpha)


def box(x, y, width, height, radius):
    return NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((x, y), (width, height)), radius, radius)


def shade(color, blur, drop):
    shadow = NSShadow.alloc().init()
    shadow.setShadowColor_(color)
    shadow.setShadowBlurRadius_(blur)
    shadow.setShadowOffset_((0, -drop))
    shadow.set()


def gradient(first, second):
    return NSGradient.alloc().initWithStartingColor_endingColor_(first, second)


def bolt(center_x, center_y, height, lean=0.62):
    width = height * lean
    left, top = center_x - width / 2, center_y + height / 2
    path = NSBezierPath.bezierPath()
    for index, (x, y) in enumerate(BOLT):
        point = (left + x * width, top - y * height)
        if index:
            path.lineToPoint_(point)
        else:
            path.moveToPoint_(point)
    path.closePath()
    path.setLineJoinStyle_(1)
    return path


def tile():
    plate = box(100, 100, 824, 824, 185)
    NSGraphicsContext.saveGraphicsState()
    shade(NSColor.blackColor().colorWithAlphaComponent_(0.35), 24, 12)
    rgb(TILE_BOTTOM).setFill()
    plate.fill()
    NSGraphicsContext.restoreGraphicsState()
    gradient(rgb(TILE_TOP), rgb(TILE_BOTTOM)).drawInBezierPath_angle_(plate, -60)
    NSGraphicsContext.saveGraphicsState()
    plate.addClip()
    gradient(white(0.0), white(0.14)).drawInRect_angle_(((100, 560), (824, 364)), 90)
    edge = box(103, 103, 818, 818, 182)
    edge.setLineWidth_(6)
    white(0.10).setStroke()
    edge.stroke()
    NSGraphicsContext.restoreGraphicsState()


def station():
    handle = box(318, 628, 388, 150, 62)
    handle.setLineWidth_(46)
    NSGraphicsContext.saveGraphicsState()
    shade(rgb(SHADOW, 0.35), 30, 16)
    rgb(HANDLE).setStroke()
    handle.stroke()
    NSGraphicsContext.restoreGraphicsState()
    body = box(196, 252, 632, 430, 80)
    NSGraphicsContext.saveGraphicsState()
    shade(rgb(SHADOW, 0.5), 46, 26)
    rgb(BODY_BOTTOM).setFill()
    body.fill()
    NSGraphicsContext.restoreGraphicsState()
    gradient(rgb(BODY_TOP), rgb(BODY_BOTTOM)).drawInBezierPath_angle_(body, -90)
    rgb(SCREEN).setFill()
    box(244, 306, 536, 322, 54).fill()
    mark = bolt(338, 467, 214)
    mark.setLineWidth_(12)
    rgb(ACCENT).set()
    mark.fill()
    mark.stroke()
    for index in range(3):
        rgb(ACCENT, 1.0 if index < 2 else 0.28).setFill()
        box(446 + index * 104, 380, 80, 174, 24).fill()


def render(size):
    bitmap = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0
    )
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap))
    scale = NSAffineTransform.transform()
    scale.scaleBy_(size / BASE)
    scale.concat()
    tile()
    station()
    NSGraphicsContext.restoreGraphicsState()
    return bitmap.representationUsingType_properties_(NSBitmapImageFileTypePNG, {})


def main():
    root = Path(__file__).resolve().parent.parent
    icons = Path(tempfile.mkdtemp()) / "AppIcon.iconset"
    icons.mkdir()
    for points in (16, 32, 128, 256, 512):
        render(points).writeToFile_atomically_(str(icons / f"icon_{points}x{points}.png"), True)
        render(points * 2).writeToFile_atomically_(str(icons / f"icon_{points}x{points}@2x.png"), True)
    (root / "assets").mkdir(exist_ok=True)
    subprocess.run(["iconutil", "-c", "icns", str(icons), "-o", str(root / "assets" / "AppIcon.icns")], check=True)
    render(256).writeToFile_atomically_(str(root / "docs" / "icon.png"), True)
    if len(sys.argv) > 1:
        render(1024).writeToFile_atomically_(sys.argv[1], True)


if __name__ == "__main__":
    main()
