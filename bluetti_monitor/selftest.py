import ast
import asyncio
import json
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from bleak.exc import BleakBluetoothNotAvailableError, BleakBluetoothNotAvailableReason
from bluetti_bt_lib import build_device

from .core import monitor as worker
from .core import paths
from .core.config import DEFAULTS
from .core.history import build_timeline, load_samples, pair_outages, read_events
from .core.launch import Launch
from .core.monitor import Monitor
from .core.readings import grid_state, plan_registers
from .core.recovery import STALL_LIMIT
from .core.state import Snapshot
from .core.station import EXPERIMENTAL, capacity_of, model_of, station_label
from .core.text import fmt_duration, parse_capacity, parse_number
from .ui.dashboard import pick_span
from .ui.pictures import picture, toast_picture
from .ui.settings import SettingsPanel

DEMO = {"address": "demo", "name": "AC1802401000000000", "type": "AC180", "encrypted": True}
SETTINGS = dict(DEFAULTS, station={"type": "AC180"})
STEADY = {"total_battery_percent": 60, "ac_input_voltage": "230.0", "ac_output_power": 100, "ctrl_ac": True}
DARK = dict(STEADY, ac_input_voltage="0.0")


def fresh_history():
    paths.EVENTS = Path(tempfile.mkdtemp()) / "events.csv"
    paths.SAMPLES = paths.EVENTS.parent / "samples.csv"


@contextmanager
def sandbox():
    real = paths.EVENTS, paths.SAMPLES, paths.CONFIG
    fresh_history()
    paths.CONFIG = paths.EVENTS.parent / "config.json"
    try:
        yield
    finally:
        paths.EVENTS, paths.SAMPLES, paths.CONFIG = real


def silent(title, body):
    pass


def idle():
    pass


class Hung:
    client = None

    def __init__(self, stubborn):
        self.stubborn = stubborn
        self.cancelled = False

    async def read(self, plan):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            self.cancelled = True
            if not self.stubborn:
                raise
        await asyncio.sleep(3600)


async def drive(monitor, seconds, then=None, probe=None):
    task = asyncio.ensure_future(monitor.run())
    await asyncio.sleep(seconds)
    if then is not None:
        then()
        await asyncio.sleep(seconds)
    seen = probe() if probe is not None else None
    task.cancel()
    await asyncio.wait({task})
    return seen


def check_cards(controller):
    now = time.time()
    base = Snapshot(
        status="ok",
        read_at=now,
        grid=True,
        data={
            "total_battery_percent": 87,
            "ac_input_voltage": "231.4",
            "ac_input_power": 120,
            "dc_input_power": 0,
            "ac_output_power": 95,
            "dc_output_power": 0,
            "ctrl_ac": True,
            "ctrl_dc": False,
            "ctrl_charging_mode": "STANDARD",
            "ctrl_power_lifting": True,
            "ac_input_frequency": "50",
            "ac_input_current": "0.7",
            "ctrl_eco_ac": True,
            "ctrl_eco_dc": False,
        },
    )
    hour = 3600
    watched = [(now - 20 * hour, now - 9 * hour, True), (now - 9 * hour, now - 7.5 * hour, False)]
    watched += [(now - 7.5 * hour, now - 5 * hour, True), (now - 2 * hour, now - 1.2 * hour, True)]
    samples = []
    for begin, end, state in watched:
        moment = begin
        while moment < end:
            samples.append((moment, state))
            moment += 60
    base = replace(base, samples=tuple(samples + [(now - 1.2 * hour + 60 * step, True) for step in range(72)]))
    out = replace(
        base,
        grid=False,
        grid_since=now - 1.2 * hour,
        grid_since_exact=True,
        data=dict(base.data, ac_input_voltage="0.0", ac_input_power=0, ac_input_current="0.0"),
        samples=tuple(samples + [(now - 1.2 * hour + 60 * step, False) for step in range(72)]),
    )
    full = replace(base, data=dict(base.data, total_battery_percent=100, ac_input_power=129, ac_output_power=130, ac_input_current="0.8"))
    solar = replace(base, data=dict(base.data, dc_input_power=45, dc_output_power=12, ctrl_dc=True, total_battery_percent=42))
    cases = {
        "starting": replace(base, status="starting", data=None, grid=None, read_at=None),
        "searching": replace(base, status="searching", data=None, grid=None, read_at=None, message="None in range."),
        "grid on": base,
        "full": full,
        "solar": solar,
        "outage": out,
        "offline": replace(out, status="offline", message="Out of range.", read_at=now - 400),
        "ac off": replace(base, data=dict(base.data, ctrl_ac=False, ac_output_power=0, ac_input_voltage="189.5")),
        "heavy": replace(base, data=dict(base.data, total_battery_percent=100, ac_output_power=820, ac_input_power=826)),
        "bluetooth": replace(base, status="bluetooth", message="Turn Bluetooth back on so Bluetti Monitor can watch the station."),
        "picker": replace(base, nearby=(("AC1802401000000000", "demo", -60), ("EB3A2301000000111", "other", -72))),
    }
    folder = sys.argv[sys.argv.index("--pictures") + 1] if "--pictures" in sys.argv else None
    if folder:
        toast_picture(str(Path(folder) / "banners-dark.png"), True)
        toast_picture(str(Path(folder) / "banners-light.png"), False)
    for name, snapshot in cases.items():
        controller.draw(snapshot)
        print(f"== {name}\n{controller.describe()}")
        if name == "outage":
            check_hover(controller)
        if folder:
            stem = name.replace(" ", "-")
            picture(controller, str(Path(folder) / f"{stem}-dark.png"), True)
            picture(controller, str(Path(folder) / f"{stem}-light.png"), False)
            if name == "outage":
                picture(controller, str(Path(folder) / "hover-dark.png"), True, hover=364)
                picture(controller, str(Path(folder) / "hover-light.png"), False, hover=364)


def check_hover(controller):
    board = controller.dashboard
    left, top, width = board.marks["timeline"]
    spans = controller.current["timeline"]["spans"]
    board.point(SimpleNamespace(x=left + width - 6, y=top + 4))
    chosen = pick_span(spans, (board.hover - left) / width, width)
    assert chosen[3] == "Power out" and chosen[4].startswith("since ") and chosen[4].endswith("1 h 12 min"), chosen
    board.point(SimpleNamespace(x=left + width * 0.85, y=top + 4))
    chosen = pick_span(spans, (board.hover - left) / width, width)
    assert chosen[3] == "No readings" and " – " in chosen[4], chosen
    board.paint()
    board.point(SimpleNamespace(x=left + width - 6, y=top + 60))
    assert board.hover is None
    board.point(SimpleNamespace(x=left + width - 6, y=top + 4))
    board.point(None)
    assert board.hover is None
    thin = [(0.0, 0.5, True, "Power on", ""), (0.5, 0.5005, False, "Power out", ""), (0.5005, 1.0, True, "Power on", "")]
    assert pick_span(thin, 0.5 + 2 / 352, 352)[2] is False and pick_span(thin, 0.2, 352)[2] is True
    print("hover: " + ", ".join(f"{title} {note}" for _, _, _, title, note in spans))


def check_text():
    assert fmt_duration(4300) == "1 h 11 min"
    assert parse_number("750 W", "w", 50, 20000) == 750
    assert parse_capacity(" 2048 Wh ") == 2048 and parse_capacity("") is None
    for bad in ("abc", "5", "1e9"):
        try:
            parse_capacity(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def check_readings():
    assert grid_state({"ac_input_voltage": "229.9"}, 100) is True
    assert grid_state({"ac_input_voltage": "0"}, 100) is False
    assert grid_state({"ac_input_power": 0}, 100) is False
    assert grid_state({}, 100) is None
    assert capacity_of(SETTINGS) == 1152 and capacity_of(dict(SETTINGS, capacity_wh=1440)) == 1440


def check_history():
    events = [
        {"time": 100.0, "event": "grid_off", "exact": True},
        {"time": 400.0, "event": "grid_on", "exact": True},
        {"time": 900.0, "event": "grid_off", "exact": False},
    ]
    paired = pair_outages(events)
    assert len(paired) == 2 and paired[1][1] is None
    line = build_timeline([(1000.0, True), (1060.0, True), (1120.0, False), (5000.0, True)], 5030.0, 150)
    assert [grid for _, _, grid in line["segments"]] == [True, False, True] and line["alert"]
    missed = [(0.0, True), (120.0, False), (240.0, False), (700.0, False), (820.0, False), (1280.0, False), (1400.0, False)]
    line = build_timeline(missed, 1460.0, 270)
    assert [grid for _, _, grid in line["segments"]] == [True, False] and line["summary"].startswith("1 outage · 22 min"), line
    asleep = [(0.0, False), (120.0, False), (9000.0, False), (9120.0, True), (9240.0, False)]
    line = build_timeline(asleep, 9300.0, 270)
    assert [grid for _, _, grid in line["segments"]] == [False, False, True, False] and line["summary"].startswith("2 outages") and line["summary"].endswith(" total"), line
    assert [state for _, _, state, _, _ in line["spans"]] == [None, False, None, False, True, False], line["spans"]
    assert line["spans"][2][3] == "No readings" and line["spans"][-1][3] == "Power out", line["spans"]
    day = build_timeline([(1000.0, True), (1060.0, False), (1120.0, False), (1180.0, True), (1240.0, False)], 1300.0, 150, span=600)
    notes = [note for _, _, _, _, note in day["spans"]]
    assert notes[0].startswith("until ") and notes[-1].startswith("since ") and notes[-1].endswith(" · 1 min"), notes
    assert " – " in notes[2] and notes[2].endswith(" · 2 min"), notes
    whole = build_timeline([(0.0, False), (100.0, False), (200.0, False)], 250.0, 150, span=200)
    assert [note for _, _, _, _, note in whole["spans"]] == ["the whole 24 hours"], whole["spans"]


def check_outage():
    fresh_history()
    sent = []

    def record(title, body):
        sent.append((title, body))

    monitor = Monitor(dict(SETTINGS), idle, record)
    on = {"total_battery_percent": 90, "ac_input_voltage": "228.0", "ac_output_power": 100, "dc_output_power": 0}
    off = dict(on, ac_input_voltage="0.0")
    monitor.apply(on)
    assert sent == [] and read_events() == []
    monitor.apply(off)
    assert sent[-1][0] == "Power is out" and "left" in sent[-1][1], sent
    assert monitor.snapshot().grid is False and monitor.snapshot().grid_since_exact
    monitor.apply(off)
    assert len(sent) == 1
    monitor.apply(on)
    assert sent[-1][0] == "Power is back" and "outage lasted" in sent[-1][1], sent
    assert [event["event"] for event in read_events()] == ["grid_off", "grid_on"]
    restarted = Monitor(dict(DEFAULTS), idle, record)
    restarted.apply(off)
    assert sent[-1][0] == "Power is out" and not restarted.snapshot().grid_since_exact
    resumed = Monitor(dict(DEFAULTS), idle, record)
    resumed.apply(off)
    assert len(sent) == 3 and resumed.snapshot().grid_since is not None
    for title, body in sent:
        print(f"notification: {title} | {body}")
    assert len(load_samples(0)) == 6, load_samples(0)


def check_alerts():
    fresh_history()
    alerts = []

    def record(title, body):
        alerts.append(title)

    watcher = Monitor(dict(SETTINGS), idle, record)
    watcher.apply(STEADY)
    watcher.apply(dict(STEADY, ctrl_ac=False))
    assert alerts == ["AC output switched off"], alerts
    watcher.apply(DARK)
    watcher.apply(dict(DARK, total_battery_percent=19))
    watcher.apply(dict(DARK, total_battery_percent=18))
    watcher.apply(dict(DARK, total_battery_percent=9))
    watcher.apply(dict(DARK, total_battery_percent=8))
    expected = ["AC output switched off", "Power is out", "Battery is getting low", "Battery is getting low"]
    assert alerts == expected, alerts
    off = BleakBluetoothNotAvailableError("off", BleakBluetoothNotAvailableReason.POWERED_OFF)
    watcher.bluetooth_down(off)
    watcher.bluetooth_down(off)
    assert alerts[4:] == ["Bluetooth is off"] and watcher.snapshot().status == "bluetooth", alerts
    watcher.apply(STEADY)
    assert alerts[5:] == ["Monitoring resumed", "Power is back"], alerts
    vague = BleakBluetoothNotAvailableError("?", BleakBluetoothNotAvailableReason.UNKNOWN)
    watcher.bluetooth_down(vague)
    watcher.bluetooth_down(vague)
    assert len(alerts) == 7
    watcher.bluetooth_down(vague)
    assert alerts[7:] == ["Bluetooth is unavailable"], alerts
    watcher.apply(STEADY)
    start = time.time()
    for delay in (0, 300, 660, 900):
        watcher.alerts.contact_lost(start + delay)
    assert alerts[8:] == ["Monitoring resumed", "Lost contact with the station"], alerts
    watcher.apply(STEADY)
    assert alerts[10:] == ["Monitoring resumed"], alerts
    jump = Monitor(dict(SETTINGS), idle, record)
    jump.apply(dict(DARK, total_battery_percent=7))
    jump.apply(dict(DARK, total_battery_percent=6))
    assert alerts[11:] == ["Power is out", "Battery is getting low"], alerts
    paired = Monitor(dict(DEFAULTS, station=dict(DEMO)), idle, record)
    paired.apply(STEADY)
    asyncio.run(paired.handle(("forget",)))
    assert paired.config["station"] is None and paired.config["auto_connect"] is False
    assert paired.snapshot().data is None and json.loads(paths.CONFIG.read_text())["station"] is None


def check_muted_and_aliases():
    fresh_history()
    heard = []
    quiet = Monitor(dict(SETTINGS, alerts={"ac_off": False}), idle, lambda title, body: heard.append(title))
    quiet.apply(STEADY)
    quiet.apply(dict(STEADY, ctrl_ac=False))
    assert heard == [], heard
    other = Monitor(dict(SETTINGS), idle, silent)
    other.apply({"total_battery_percent": 50, "grid_p1_voltage": "229.0", "ac_output_on": True, "ac_output_power": 10})
    assert other.snapshot().grid is True and other.snapshot().data["ctrl_ac"] is True


def check_high_load():
    fresh_history()
    told = []
    loaded = Monitor(dict(SETTINGS), idle, lambda title, body: told.append((title, body)))
    hot, cool = dict(STEADY, ac_output_power=800), dict(STEADY, ac_output_power=200)
    loaded.apply(hot)
    assert told == [], told
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    assert [title for title, _ in told] == ["Power is out"] and "above your 500 W limit" in told[0][1], told
    loaded.apply(dict(cool, ac_input_voltage="0.0"))
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    assert [title for title, _ in told] == ["Power is out", "High load on battery"], told
    assert "800 W" in told[1][1] and "left at this load" in told[1][1], told[1]
    loaded.apply(dict(STEADY, ac_output_power=450, ac_input_voltage="0.0"))
    loaded.apply(dict(hot, ac_input_voltage="0.0"))
    assert len(told) == 2, told


def check_recovery():
    fresh_history()
    restarts = []

    def hung_monitor(stubborn=True):
        monitor = Monitor(dict(DEFAULTS, station=dict(DEMO)), idle, silent, restarts.append)
        monitor.undecided = lambda: False
        monitor.reader, monitor.plans, monitor.wanted = Hung(stubborn), [[]], set()
        return monitor

    limits = worker.READ_LIMIT, worker.SETTLE
    worker.READ_LIMIT, worker.SETTLE = 0.2, 0.1
    try:
        jammed = hung_monitor()
        reader = jammed.reader
        asyncio.run(drive(jammed, 0.6))
        assert reader.cancelled and jammed.reader is None, "a hung read must be abandoned"
        assert len(restarts) == 1 and restarts[0][:2] == ["--recovered", "--lost-since"], restarts
        assert jammed.recovery.relaunch("again") is False and len(restarts) == 1
        worker.READ_LIMIT = 30
        held = hung_monitor()
        asyncio.run(drive(held, 0.3, lambda: held.ask("forget")))
        assert held.config["station"] is None and held.snapshot().status == "unpaired", held.snapshot().status
        assert len(restarts) == 1, "forgetting a station must not restart the app"
        patient = hung_monitor(stubborn=False)
        reader = patient.reader
        untouched = asyncio.run(drive(patient, 0.3, lambda: patient.ask("scan"), lambda: not reader.cancelled))
        assert untouched and patient.reader is reader, "a scan request must wait for the read"
    finally:
        worker.READ_LIMIT, worker.SETTLE = limits
    patient.commands.clear()
    patient.ask("scan")
    patient.ask("scan")
    assert len(patient.commands) == 1
    weary = hung_monitor()
    weary.recovery.relaunch_after = time.monotonic() + 1000
    assert weary.recovery.give_up_after() == 4 and weary.recovery.relaunch("still silent") is False
    weary.recovery.busy = ("read", time.monotonic() - STALL_LIMIT - 1)
    assert weary.recovery.stalled()[0] == "read" and weary.recovery.unstick(*weary.recovery.stalled()) is False
    weary.recovery.busy = ("read", time.monotonic() - STALL_LIMIT * 7)
    assert weary.recovery.unstick(*weary.recovery.stalled()) is True and len(restarts) == 2
    weary.recovery.relaunch_after = time.monotonic() + 1000
    weary.recovery.woke()
    assert weary.recovery.give_up_after() == 2 and weary.recovery.relaunch("silent after wake") is True and len(restarts) == 3
    weary.apply(STEADY)
    assert weary.recovery.relaunch_after == 0.0
    waiting = hung_monitor()
    waiting.undecided = lambda: True
    waiting.stuck("scan")
    assert len(restarts) == 3 and waiting.snapshot().status == "searching"
    passed = Launch(recovered=True, lost_since=1000.0, lost_alerted=True)
    assert Launch.parse(["app", *passed.arguments()]) == passed and Launch.parse(["app"]) == Launch()
    assert Launch.parse(["app", "--test-scan", "--lost-since"]).drills == ("scan",)
    heir = Monitor(dict(SETTINGS), idle, silent, launch=passed)
    assert heir.alerts.lost_since == 1000.0 and heir.alerts.lost_alerted and heir.alerts.resume_due
    assert heir.recovery.relaunch_after > time.monotonic() and heir.alerts.carry() == passed
    try:
        heir.update(statuz="ok")
        raise AssertionError("an unknown state field must be refused")
    except TypeError:
        pass


def check_settings(controller):
    panel = SettingsPanel(controller)
    panel.build()
    panel.sync()
    assert str(panel.interval.titleOfSelectedItem()) == "1 minute" and str(panel.limit.field.stringValue()) == "500"
    assert str(panel.capacity.field.stringValue()) == "1152" and all(item.state() == 1 for item in panel.switches.values())
    assert not panel.capacity.field.isEditable() and str(panel.capacity.button.toolTip()) == "Edit"
    panel.set_interval(15)
    panel.set_alert("bluetooth", False)
    panel.set_detail(False)
    panel.capacity.press()
    assert panel.capacity.field.isEditable() and str(panel.capacity.button.toolTip()) == "Save"
    assert str(panel.capacity.field.stringValue()) == "" and str(panel.capacity.field.placeholderString()) == "1152"
    panel.capacity.field.setStringValue_("abc")
    panel.capacity.press()
    assert panel.capacity.editing and controller.config["capacity_wh"] is None
    panel.capacity.field.setStringValue_("2048")
    panel.capacity.press()
    assert not panel.capacity.editing and str(panel.capacity.field.stringValue()) == "2048"
    panel.limit.press()
    panel.limit.field.setStringValue_("800 W")
    panel.limit.commit()
    assert not panel.limit.editing and str(panel.limit.field.stringValue()) == "800"
    saved = json.loads(paths.CONFIG.read_text())
    assert saved["poll_seconds"] == 15 and saved["alerts"] == {"bluetooth": False}, saved
    assert saved["high_load_watts"] == 800 and saved["capacity_wh"] == 2048 and saved["bar_detail"] is False, saved
    assert panel.set_limit("abc") is False and panel.set_capacity("") is True
    assert controller.config["high_load_watts"] == 800 and controller.config["capacity_wh"] is None
    panel.sync()
    assert str(panel.interval.titleOfSelectedItem()) == "15 seconds" and panel.switches["bluetooth"].state() == 0
    assert str(panel.limit.field.stringValue()) == "800" and str(panel.capacity.field.stringValue()) == "1152"
    panel.choose(1)
    assert panel.panes[0].isHidden() and not panel.panes[1].isHidden()


def check_stations():
    assert model_of("PR200V22401000000000") == ("PR200V2", "PR100V2") and model_of("AC1802401") == ("AC180", "AC180")
    assert model_of("iPhone") == (None, None) and model_of("PR200V2") == (None, None)
    assert station_label({"name": "PR200V22401000000000"}) == "PR200V2 · 2401000000000 · experimental"
    trial = build_device(EXPERIMENTAL["PR200V2"] + "0")
    assert [(r.starting_address, r.quantity) for r in plan_registers(trial, 30)] == [(102, 1), (140, 7), (1314, 1)]
    assert station_label(DEMO) == "AC180 · 2401000000000" and station_label({"name": "EB3A2301000000111"}) == "EB3A · 2301000000111"


def check_layers():
    for source in sorted((Path(__file__).parent / "core").glob("*.py")):
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = ["." * node.level + (node.module or "")]
            else:
                continue
            for name in names:
                assert not name.startswith(("AppKit", "..ui", "bluetti_monitor.ui")), f"{source.name} imports {name}"


def selftest(controller):
    with sandbox():
        controller.config = dict(DEFAULTS, station=dict(DEMO))
        check_cards(controller)
        check_text()
        check_readings()
        check_history()
        check_outage()
        check_alerts()
        check_recovery()
        check_high_load()
        check_muted_and_aliases()
        check_settings(controller)
        controller.config = dict(DEFAULTS, station=dict(DEMO))
        check_stations()
    check_layers()
    print("selftest ok")
