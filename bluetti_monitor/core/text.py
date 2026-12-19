from datetime import datetime


def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "under 1 min"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min"


def fmt_short(seconds):
    minutes = max(0, int(seconds)) // 60
    if minutes < 60:
        return f"{minutes}m"
    return f"{minutes // 60}h {minutes % 60:02d}m"


def fmt_moment(moment, exact=True):
    stamp = datetime.fromtimestamp(moment)
    prefix = "" if exact else "~"
    if stamp.date() == datetime.now().date():
        return prefix + stamp.strftime("%H:%M")
    return prefix + stamp.strftime("%b %-d, %H:%M")


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_number(text, unit, low, high):
    text = text.strip().lower().replace(unit, "").replace(",", ".").strip()
    if not text:
        return None
    value = int(float(text))
    if not low <= value <= high:
        raise ValueError(text)
    return value


def parse_capacity(text):
    return parse_number(text, "wh", 50, 100000)
