import asyncio
import gc
import logging
import sys
import threading
import time
from collections import deque

from bleak import BleakScanner
from bleak.exc import BleakError
from bluetti_bt_lib import DeviceReader, DeviceReaderConfig, build_device, recognize_device

from .config import save_config
from .history import append_event, append_sample, load_samples, read_events
from .readings import ALIASES, NEEDED, grid_state, load_of, plan_registers, seconds_left
from .station import EXPERIMENTAL, capacity_of, model_of
from .text import fmt_duration, number

READ_LIMIT = 60
SCAN_LIMIT = 20
PAIR_LIMIT = 75
SETTLE = 5
STALL_LIMIT = 150
RELAUNCH_REST = 1800
WAKE_WINDOW = 600
URGENT = ("select", "forget")


class Stuck(Exception):
    pass


class Interrupted(Exception):
    pass


def argument(name):
    if name in sys.argv[:-1]:
        return sys.argv[sys.argv.index(name) + 1]
    return None


def bluetooth_undecided():
    try:
        from CoreBluetooth import CBCentralManager

        return CBCentralManager.authorization() == 0
    except Exception:
        return False


class Monitor:
    def __init__(self, config, on_change, notify, restart=None):
        self.config = config
        self.on_change = on_change
        self.notify = notify
        self.restart = restart
        self.relaunch_after = time.monotonic() + RELAUNCH_REST if "--recovered" in sys.argv else 0.0
        self.woke_at = None
        self.busy = None
        self.retry_in = None
        self.undecided = bluetooth_undecided
        self.bluetooth_strikes = 0
        self.bluetooth_alerted = False
        self.lost_since = number(argument("--lost-since"))
        self.lost_alerted = "--lost-alerted" in sys.argv
        self.low_alerted = set()
        self.load_alerted = False
        self.resume_due = self.lost_alerted
        self.paused = False
        self.reader = None
        self.readings = 0
        self.loop = None
        self.signal = None
        self.urgent = None
        self.samples = deque(load_samples(time.time() - 90000))
        self.wanted = set()
        self.plans = []
        self.plan = 0
        self.lock = threading.Lock()
        self.commands = deque()
        self.state = {
            "status": "starting",
            "message": "",
            "nearby": [],
            "scanning": False,
            "data": None,
            "read_at": None,
            "grid": None,
            "grid_since": None,
            "grid_since_exact": False,
            "failures": 0,
        }

    def snapshot(self):
        with self.lock:
            return dict(self.state, samples=list(self.samples))

    def start(self):
        threading.Thread(target=self.thread, daemon=True, name="bluetti").start()

    def pressing(self):
        return any(command[0] in URGENT for command in list(self.commands))

    def nudge(self):
        if self.pressing():
            self.urgent.set()
        self.signal.set()

    def poke(self):
        try:
            if self.loop is not None:
                self.loop.call_soon_threadsafe(self.nudge)
        except RuntimeError:
            pass

    def woke(self):
        self.woke_at = time.monotonic()
        self.relaunch_after = 0.0

    def give_up_after(self):
        fresh = self.woke_at is not None and time.monotonic() - self.woke_at < WAKE_WINDOW
        return 2 if fresh else 4

    def relaunch(self, reason):
        if self.restart is None or time.monotonic() < self.relaunch_after:
            return False
        logging.warning("%s, restarting the app for a clean Bluetooth session", reason)
        self.relaunch_after = float("inf")
        handoff = []
        if self.lost_since is not None:
            handoff += ["--lost-since", f"{self.lost_since:.0f}"]
        if self.lost_alerted:
            handoff.append("--lost-alerted")
        self.restart(handoff)
        return True

    def stalled(self):
        busy = self.busy
        if busy is None:
            return None
        spent = time.monotonic() - busy[1]
        return (busy[0], spent) if spent > STALL_LIMIT else None

    def unstick(self, what, spent):
        if spent > STALL_LIMIT * 6:
            self.relaunch_after = 0.0
        return self.relaunch(f"{what} has been running for {spent:.0f} s")

    def stuck(self, what):
        self.reader = None
        logging.warning("%s did not finish in time", what)
        if self.undecided():
            self.update(status="searching", message="Waiting for permission to use Bluetooth…")
            return
        paired = bool(self.config.get("station"))
        if paired:
            self.contact_lost(time.time())
        if self.relaunch(f"{what} got stuck"):
            return
        if paired:
            failures = self.snapshot()["failures"] + 1
            self.update(status="offline", message="Bluetooth did not respond. Try Station → Reconnect.", failures=failures)
        else:
            self.update(status="searching", message="Bluetooth did not respond. Try Station → Reconnect.")

    async def within(self, work, limit, what):
        self.urgent.clear()
        if self.pressing():
            work.close()
            raise Interrupted(what)
        task = asyncio.ensure_future(work)
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        waiter = asyncio.ensure_future(self.urgent.wait())
        self.busy = (what, time.monotonic())
        done, _ = await asyncio.wait({task, waiter}, timeout=limit, return_when=asyncio.FIRST_COMPLETED)
        waiter.cancel()
        if task in done:
            return task.result()
        task.cancel()
        await asyncio.wait({task}, timeout=SETTLE)
        self.busy = (what, time.monotonic())
        if waiter in done:
            raise Interrupted(what)
        raise Stuck(what)

    def update(self, **changes):
        with self.lock:
            self.state.update(changes)
        self.on_change()

    def thread(self):
        while True:
            try:
                asyncio.run(self.run())
            except Exception:
                logging.exception("worker stopped, restarting")
                time.sleep(5)

    async def pause_for(self, seconds):
        try:
            await asyncio.wait_for(self.signal.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        self.signal.clear()

    def ask(self, *command):
        if command not in list(self.commands):
            self.commands.append(command)
        self.poke()

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self.signal = asyncio.Event()
        self.urgent = asyncio.Event()
        while True:
            found = False
            cycle = time.time()
            self.busy = ("cycle", time.monotonic())
            try:
                while self.commands:
                    await self.handle(self.commands.popleft())
                if self.paused:
                    self.update(status="paused", message="")
                elif self.config.get("station"):
                    await self.poll()
                elif self.config.get("auto_connect", True):
                    found = await self.discover()
                else:
                    self.update(status="unpaired", message="Pick one under Station in the menu.")
            except Interrupted as stop:
                logging.info("%s set aside for a menu command", stop)
                found = True
            except Stuck as stop:
                self.stuck(str(stop))
            except BleakError as error:
                logging.warning("bluetooth: %s", error)
                self.bluetooth_down(error)
            except Exception as error:
                logging.exception("cycle failed")
                self.update(status="error", message=str(error))
            self.busy = None
            if not found and not self.commands:
                self.signal.clear()
                wanted = 3600 if self.paused else self.retry_in or self.config["poll_seconds"]
                self.retry_in = None
                began = time.time()
                await self.pause_for(wanted)
                waited = time.time() - began
                if waited > wanted * 1.3 + 5:
                    logging.warning("waited %.0f s, wanted %s s (cycle before it took %.1f s)", waited, wanted, began - cycle)

    async def handle(self, command):
        kind = command[0]
        if kind == "scan":
            await self.scan()
        elif kind == "select":
            if not await self.adopt(command[1], command[2]):
                self.notify("Couldn't connect", f"{command[1]} did not answer. Close the Bluetti phone app if it is connected.")
        elif kind == "forget":
            await self.release()
            self.config["station"] = None
            self.config["auto_connect"] = False
            save_config(self.config)
            self.update(data=None, read_at=None, grid=None, grid_since=None, failures=0)

    async def scan(self):
        self.update(scanning=True)
        try:
            found = await self.within(BleakScanner.discover(timeout=8, return_adv=True), SCAN_LIMIT, "scan")
        finally:
            self.update(scanning=False)
        candidates = []
        for address, (device, advertisement) in found.items():
            name = device.name or advertisement.local_name
            if name and model_of(name)[0]:
                candidates.append((advertisement.rssi, name, address))
        candidates.sort(reverse=True)
        logging.info("scan saw %d devices, %d Bluetti", len(found), len(candidates))
        self.update(nearby=[(name, address, rssi) for rssi, name, address in candidates])
        return candidates

    async def adopt(self, name, address):
        self.update(status="searching", message=f"Connecting to {name}…")
        kind, layout = model_of(name)
        if kind in EXPERIMENTAL:
            encrypted = await self.probe(address, layout)
        else:
            recognized = await self.within(recognize_device(address, asyncio.Future), PAIR_LIMIT, "pairing")
            encrypted = None if recognized is None else bool(recognized.encrypted)
        if encrypted is None:
            self.update(message=f"{name} did not answer. Close the Bluetti phone app if it is connected.")
            return False
        logging.info("connected to %s, read as %s, encrypted=%s", kind, layout, encrypted)
        await self.release()
        self.config["station"] = {
            "address": address,
            "name": name,
            "type": kind,
            "layout": layout,
            "encrypted": encrypted,
        }
        self.config["auto_connect"] = True
        save_config(self.config)
        self.update(data=None, read_at=None, grid=None, grid_since=None, failures=0)
        return True

    async def probe(self, address, layout):
        device = build_device(layout + "0")
        for encrypted in (True, False):
            reader = DeviceReader(
                address,
                device,
                asyncio.Future,
                DeviceReaderConfig(timeout=15 if encrypted else 8, use_encryption=encrypted),
                asyncio.Lock(),
            )
            data = await self.within(reader.read(device.get_device_type_registers()), PAIR_LIMIT / 2, "pairing")
            if data:
                logging.info("experimental station answered (encrypted=%s): %s", encrypted, data)
                return encrypted
        return None

    async def discover(self):
        if self.snapshot()["status"] != "searching":
            self.update(status="searching", message="")
        candidates = await self.scan()
        if not candidates:
            self.update(message="None in range. Close the Bluetti phone app if it is connected.")
            return False
        rssi, name, address = candidates[0]
        return await self.adopt(name, address)

    async def read(self, plan):
        try:
            return await self.within(self.reader.read(plan), READ_LIMIT, "read")
        except (Stuck, Interrupted):
            self.reader = None
            raise

    async def poll(self):
        station = self.config["station"]
        if self.reader is None:
            layout = station.get("layout")
            device = build_device(layout + "0" if layout else station["name"])
            if device is None:
                raise RuntimeError(f"Unsupported station {station['name']}")
            self.reader = DeviceReader(
                station["address"],
                device,
                asyncio.Future,
                DeviceReaderConfig(timeout=40, use_encryption=station["encrypted"]),
                asyncio.Lock(),
            )
            self.wanted = {field.name for field in device.fields if field.name in NEEDED}
            self.plans = [plan_registers(device, 30 if station["encrypted"] else 7), plan_registers(device, 1)]
            self.plan = 0
            logging.info("read plan: %s", self.plans[0])
        data = await self.read(self.plans[self.plan])
        if data and self.plan == 0 and not self.wanted <= set(data):
            logging.warning("grouped read missed %s, reading fields one by one", sorted(self.wanted - set(data)))
            self.plan = 1
            data = await self.read(self.plans[1]) or data
        if data:
            self.apply(data)
            return
        failures = self.snapshot()["failures"] + 1
        logging.warning("read failed (%d in a row)", failures)
        found = await self.within(BleakScanner.discover(timeout=6, return_adv=True), SCAN_LIMIT, "scan")
        named = {}
        for address, (device, advertisement) in found.items():
            name = device.name or advertisement.local_name
            if name:
                named[address] = (name, advertisement.rssi)
        bluetti = {address: entry for address, entry in named.items() if model_of(entry[0])[0]}
        logging.warning("scan saw %d devices, %d named, Bluetti: %s", len(found), len(named), bluetti or "none")
        moved = [address for address, entry in bluetti.items() if entry[0] == station["name"]]
        if station["address"] in bluetti:
            message = "Station is in range but did not answer."
        elif moved:
            logging.warning("station now answers at %s, updating", moved[0])
            station["address"] = moved[0]
            save_config(self.config)
            self.reader = None
            message = "Reconnecting…"
        elif not found:
            message = "Bluetooth scan found nothing at all. Try turning Bluetooth off and on."
        else:
            message = "Not broadcasting: switched off, out of range, or the Bluetti phone app is connected."
        await self.release()
        self.contact_lost(time.time())
        if failures >= self.give_up_after() and self.relaunch(f"no answer {failures} times in a row"):
            return
        self.retry_in = 15 if failures == 1 else None
        if failures >= 3:
            self.update(status="offline", message=message, failures=failures)
        else:
            self.update(failures=failures)

    def alert(self, kind, title, body):
        if (self.config.get("alerts") or {}).get(kind, True):
            self.notify(title, body)
            return True
        logging.info("alert muted (%s): %s", kind, title)
        return False

    def bluetooth_down(self, error):
        reason = getattr(getattr(error, "reason", None), "name", "")
        self.bluetooth_strikes += 1
        title = None
        if reason == "POWERED_OFF":
            title, body = "Bluetooth is off", "Turn Bluetooth back on so Bluetti Monitor can watch the station."
        elif reason.startswith("DENIED"):
            title = "Bluetooth access is blocked"
            body = "Allow Bluetti Monitor in System Settings → Privacy & Security → Bluetooth."
        elif reason == "NO_BLUETOOTH":
            title, body = "No Bluetooth on this Mac", "Bluetti Monitor needs Bluetooth to read the station."
        elif self.bluetooth_strikes >= 3:
            title, body = "Bluetooth is unavailable", "Bluetti Monitor can't reach the station until Bluetooth works again."
        self.update(status="bluetooth", message=body if title else "Waiting for Bluetooth…")
        if title and not self.bluetooth_alerted:
            self.bluetooth_alerted = True
            if self.alert("bluetooth", title, body):
                self.resume_due = True

    def contact_lost(self, now):
        if self.lost_since is None:
            self.lost_since = now
        limit = self.config.get("unreachable_alert_minutes") or 0
        if limit and not self.lost_alerted and now - self.lost_since >= limit * 60:
            self.lost_alerted = True
            body = f"No reading for {fmt_duration(now - self.lost_since)}. Outages won't be noticed until it is back in range."
            if self.alert("lost_contact", "Lost contact with the station", body):
                self.resume_due = True

    def contact_back(self, data, grid):
        alerted, self.resume_due = self.resume_due, False
        self.bluetooth_strikes = 0
        self.bluetooth_alerted = False
        self.lost_since = None
        self.lost_alerted = False
        if alerted:
            soc = data.get("total_battery_percent")
            state = "" if grid is None else (" Grid power is on." if grid else " Grid power is off.")
            self.notify("Monitoring resumed", f"Back in contact with the station. Battery {soc}%." + state)

    def watch_levels(self, previous, data, grid):
        before, after = (previous or {}).get("ctrl_ac"), data.get("ctrl_ac")
        if before is True and after is False:
            self.alert("ac_off", "AC output switched off", "Devices plugged into the Bluetti have no power now.")
        limit = self.config.get("high_load_watts") or 0
        load = load_of(data)
        if grid is False and limit and load >= limit:
            if not self.load_alerted:
                self.load_alerted = True
                body = f"Devices are drawing {load:.0f} W from the battery, above your {limit} W limit."
                left = seconds_left(data, capacity_of(self.config))
                if left:
                    body += f" About {fmt_duration(left)} left at this load."
                self.alert("high_load", "High load on battery", body)
        elif grid is not False or load < limit * 0.8:
            self.load_alerted = False
        soc = number(data.get("total_battery_percent"))
        if grid is not False or soc is None:
            self.low_alerted.clear()
            return
        crossed = {level for level in self.config.get("low_battery_alerts") or [] if soc <= level}
        if crossed - self.low_alerted:
            self.low_alerted |= crossed
            body = f"The Bluetti is at {soc:.0f}% and still on battery."
            left = seconds_left(data, capacity_of(self.config))
            if left:
                body += f" About {fmt_duration(left)} left at this load."
            self.alert("low_battery", "Battery is getting low", body)

    async def release(self):
        reader, self.reader = self.reader, None
        client = getattr(reader, "client", None)
        if client is not None:
            try:
                await asyncio.wait_for(client.disconnect(), 5)
            except Exception as error:
                logging.info("disconnect during cleanup: %r", error)
        del reader, client
        gc.collect()

    def apply(self, data):
        now = time.time()
        self.relaunch_after = 0.0
        clean = {key: getattr(value, "name", value) for key, value in data.items()}
        for target, source in ALIASES:
            if target not in clean and source in clean:
                clean[target] = clean[source]
        previous = self.snapshot()
        merged = {**(previous["data"] or {}), **clean}
        self.readings += 1
        if self.readings == 1 and "--test-relaunch" in sys.argv and self.restart is not None:
            self.restart([])
        if self.readings == 1 and "--test-scan" in sys.argv:
            self.commands.append(("scan",))
        if self.readings <= 12 or self.readings % 60 == 0:
            logging.info("reading %d: %s", self.readings, {k: str(v) for k, v in merged.items()})
        changes = {"status": "ok", "message": "", "data": merged, "read_at": now, "failures": 0}
        grid = grid_state(merged, self.config["grid_voltage_threshold"])
        self.contact_back(merged, grid)
        if grid is not None:
            append_sample(now, grid, merged.get("total_battery_percent"))
            with self.lock:
                self.samples.append((now, grid))
                while self.samples and self.samples[0][0] < now - 90000:
                    self.samples.popleft()
            changes["grid"] = grid
            if previous["grid"] is None:
                events = read_events()
                last = events[-1] if events else None
                last_on = last["event"] == "grid_on" if last else True
                if last_on == grid:
                    if last:
                        changes["grid_since"] = last["time"]
                        changes["grid_since_exact"] = last["exact"]
                else:
                    self.transition(grid, now, False, merged, changes)
            elif grid != previous["grid"]:
                limit = self.config["poll_seconds"] + 45
                exact = previous["read_at"] is not None and now - previous["read_at"] < limit
                self.transition(grid, now, exact, merged, changes)
        self.watch_levels(previous["data"], merged, grid)
        self.update(**changes)

    def transition(self, grid, now, exact, data, changes):
        soc = data.get("total_battery_percent")
        events = read_events()
        append_event(now, "grid_on" if grid else "grid_off", soc, exact)
        changes["grid_since"] = now
        changes["grid_since_exact"] = exact
        battery = "" if soc is None else f" Battery {soc}%."
        if grid:
            body = "Grid power is back."
            if events and events[-1]["event"] == "grid_off":
                about = "" if exact and events[-1]["exact"] else "about "
                body = f"The outage lasted {about}{fmt_duration(now - events[-1]['time'])}."
            logging.info("grid ON (exact=%s)", exact)
            self.alert("outage", "Power is back", body + battery)
        else:
            body = "The Bluetti is running on battery."
            left = seconds_left(data, capacity_of(self.config))
            if left:
                battery += f" About {fmt_duration(left)} left at this load."
            limit = self.config.get("high_load_watts") or 0
            heavy = limit and load_of(data) >= limit and (self.config.get("alerts") or {}).get("high_load", True)
            if heavy:
                battery += f" The load is {load_of(data):.0f} W, above your {limit} W limit."
            logging.info("grid OFF (exact=%s)", exact)
            if self.alert("outage", "Power is out", body + battery) and heavy:
                self.load_alerted = True
