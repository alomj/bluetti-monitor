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
    NSImage,
    NSImageSymbolConfiguration,
    NSKernAttributeName,
    NSMutableParagraphStyle,
    NSParagraphStyleAttributeName,
)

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

DARK = True


def detect_dark():
    look = NSAppearance.currentDrawingAppearance()
    match = look.bestMatchFromAppearancesWithNames_(["NSAppearanceNameAqua", "NSAppearanceNameDarkAqua"])
    return match == "NSAppearanceNameDarkAqua"


def adapt():
    global DARK
    DARK = detect_dark()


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
