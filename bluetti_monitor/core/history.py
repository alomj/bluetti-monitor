import csv
import time
from datetime import datetime

from . import paths
from .text import fmt_duration


def read_events():
    if not paths.EVENTS.exists():
        return []
    rows = []
    with paths.EVENTS.open(newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                rows.append(
                    {
                        "time": float(row["time"]),
                        "event": row["event"],
                        "exact": row["exact"] == "1",
                    }
                )
            except (KeyError, ValueError, TypeError):
                continue
    return rows


def append_event(moment, event, soc, exact):
    paths.SUPPORT.mkdir(parents=True, exist_ok=True)
    fresh = not paths.EVENTS.exists()
    with paths.EVENTS.open("a", newline="") as handle:
        writer = csv.writer(handle)
        if fresh:
            writer.writerow(["time", "iso", "event", "soc", "exact"])
        writer.writerow(
            [
                f"{moment:.0f}",
                datetime.fromtimestamp(moment).isoformat(timespec="seconds"),
                event,
                "" if soc is None else soc,
                "1" if exact else "0",
            ]
        )


def pair_outages(events):
    outages = []
    start = None
    for event in events:
        if event["event"] == "grid_off":
            if start is None:
                start = event
        elif event["event"] == "grid_on" and start is not None:
            outages.append((start, event))
            start = None
    if start is not None:
        outages.append((start, None))
    return outages


def load_samples(since):
    if not paths.SAMPLES.exists():
        return []
    rows = []
    with paths.SAMPLES.open(newline="") as handle:
        for row in csv.reader(handle):
            try:
                moment = float(row[0])
                if moment >= since:
                    rows.append((moment, row[1] == "1"))
            except (IndexError, ValueError):
                continue
    return rows


def append_sample(moment, grid, soc):
    paths.SUPPORT.mkdir(parents=True, exist_ok=True)
    with paths.SAMPLES.open("a", newline="") as handle:
        csv.writer(handle).writerow([f"{moment:.0f}", "1" if grid else "0", "" if soc is None else soc])


def prune_samples(keep=8 * 86400):
    if not paths.SAMPLES.exists():
        return
    cutoff = time.time() - keep
    rows = [row for row in csv.reader(paths.SAMPLES.open(newline="")) if row]
    kept = []
    for row in rows:
        try:
            if float(row[0]) >= cutoff:
                kept.append(row)
        except ValueError:
            continue
    if len(kept) != len(rows):
        with paths.SAMPLES.open("w", newline="") as handle:
            csv.writer(handle).writerows(kept)


def clock(moment):
    return datetime.fromtimestamp(moment).strftime("%H:%M")


def span_note(begin, end, start, now):
    early = begin - start < 2
    ongoing = now - end < 2
    if early and ongoing:
        return "the whole 24 hours"
    if early:
        return f"until {clock(end)}"
    if ongoing:
        return f"since {clock(begin)} · {fmt_duration(end - begin)}"
    return f"{clock(begin)} – {clock(end)} · {fmt_duration(end - begin)}"


def describe_spans(segments, start, now, span):
    titles = {True: "Power on", False: "Power out", None: "No readings"}
    pieces = []
    edge = start
    for begin, end, grid in segments:
        if begin - edge >= 60:
            pieces.append((edge, begin, None))
        pieces.append((begin, end, grid))
        edge = end
    if now - edge >= 60:
        pieces.append((edge, now, None))
    return [
        ((begin - start) / span, (end - start) / span, state, titles[state], span_note(begin, end, start, now))
        for begin, end, state in pieces
    ]


def build_timeline(samples, now, gap_limit, span=86400, bridge=900):
    start = now - span
    segments = []
    for index, (moment, grid) in enumerate(samples):
        following, same = (samples[index + 1][0], samples[index + 1][1] == grid) if index + 1 < len(samples) else (now, False)
        gap = following - moment
        end = following if gap <= gap_limit or (same and gap <= bridge) else moment + gap_limit
        if end <= start:
            continue
        begin = max(moment, start)
        if segments and segments[-1][2] == grid and begin - segments[-1][1] < 2:
            segments[-1][1] = end
        else:
            segments.append([begin, end, grid])
    outages = [segment for segment in segments if not segment[2]]
    count = sum(1 for index, segment in enumerate(segments) if not segment[2] and (index == 0 or segments[index - 1][2]))
    if outages:
        total = sum(end - begin for begin, end, _ in outages)
        summary = f"1 outage · {fmt_duration(total)}" if count == 1 else f"{count} outages · {fmt_duration(total)} total"
    elif segments:
        summary = "No outages seen"
    else:
        summary = "No data yet"
    ticks = []
    first = datetime.fromtimestamp(start)
    hour = first.replace(minute=0, second=0, microsecond=0).timestamp()
    while hour <= now:
        stamp = datetime.fromtimestamp(hour)
        share = (hour - start) / span
        if stamp.hour % 6 == 0 and 0.04 <= share <= 0.9:
            ticks.append((share, stamp.strftime("%H:%M")))
        hour += 3600
    return {
        "segments": [((begin - start) / span, (end - start) / span, grid) for begin, end, grid in segments],
        "spans": describe_spans(segments, start, now, span),
        "summary": summary,
        "alert": bool(outages),
        "ticks": ticks + [(1.0, "now")],
    }
