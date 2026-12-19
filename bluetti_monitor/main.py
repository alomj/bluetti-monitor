import fcntl
import logging
import os
import sys
import time
from pathlib import Path

from AppKit import NSApplication
from PyObjCTools import AppHelper

from .core import paths
from .core.history import prune_samples
from .core.monitor import bluetooth_undecided
from .ui.controller import Controller


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    try:
        if not sys.stderr.isatty() and paths.LOG.exists() and paths.LOG.stat().st_size > 2_000_000:
            os.truncate(paths.LOG, 0)
    except OSError:
        pass
    application = NSApplication.sharedApplication()
    application.setActivationPolicy_(1)
    if "--selftest" in sys.argv:
        from .selftest import selftest

        selftest(Controller.alloc().init())
        return
    if "--guide" in sys.argv:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        import guide

        guide.build(Controller.alloc().init(), sys.argv[sys.argv.index("--guide") + 1])
        return
    paths.SUPPORT.mkdir(parents=True, exist_ok=True)
    guard = (paths.SUPPORT / "instance.lock").open("w")
    for attempt in range(20):
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            time.sleep(0.5)
    else:
        logging.warning("another copy is already running, quitting this one")
        return
    controller = Controller.alloc().init()
    logging.getLogger("bluetti_bt_lib.bluetooth.encryption").setLevel(logging.WARNING)
    if "--debug-reader" in sys.argv:
        logging.getLogger("bluetti_bt_lib.bluetooth.device_reader").setLevel(logging.DEBUG)
        logging.getLogger("bleak").setLevel(logging.DEBUG)
    prune_samples()
    logging.info("starting %s", paths.APP_NAME)
    logging.info("bluetooth permission undecided=%s", bluetooth_undecided())
    application.setDelegate_(controller)
    AppHelper.runEventLoop()
