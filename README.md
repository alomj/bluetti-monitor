<img src="docs/icon.png" width="96" align="right" alt="Bluetti Monitor icon">

# Bluetti Monitor

A macOS menu bar app that watches a Bluetti power station over Bluetooth and tells you when grid power goes off and comes back. It is made for people who run a Bluetti as a UPS.

It is unofficial and not affiliated with BLUETTI. It only reads from the station and never changes its settings.

| On grid | During an outage | Light mode |
|---|---|---|
| ![On grid](docs/on-grid.png) | ![Outage](docs/outage.png) | ![Light mode](docs/light.png) |

## What it shows

- **Menu bar:** a small battery ring, the charge and the current load. During an outage the ring turns red and the load is replaced by the estimated time left.
- **Card:** grid voltage and frequency, battery state, how long the battery would last at the current load, a grid → battery → devices power flow, and the charging and ECO settings.
- **Timeline:** the last 24 hours, green where power was on, red where it was out, grey where the app was not watching. The figure above it is the total time without power in that window, not a timer for the current outage, which is shown at the top of the card. Hover over the bar to see when a stretch began and ended and how long it lasted.
- **Recent outages:** start, end and length of each outage it saw.

## Alerts

| Alert | When |
|---|---|
| Power is out / Power is back | Grid voltage drops below or rises above the threshold |
| Battery is getting low | Charge passes 20% and 10% during an outage |
| High load on battery | Your devices draw more than the load limit while the station is on battery. The limit is 500 W unless you change it |
| AC output switched off | The station's AC output turns off, for example through ECO mode |
| Bluetooth is off / blocked | Bluetooth is turned off or the app loses permission |
| Lost contact with the station | No reading for 10 minutes |
| Monitoring resumed | Contact returns after one of the two alerts above |

Alerts arrive as macOS notifications. If notifications are turned off for the app in System Settings, it shows its own banner in the top-right corner of the screen instead, with a sound. The Alerts tab in Settings says which of the two is in use.

## Requirements

- macOS 13 or newer
- Python 3.11 or newer installed with Homebrew (`brew install python`)
- Xcode command line tools (`xcode-select --install`)
- A Bluetti station supported by [bluetti-bt-lib](https://github.com/Patrick762/bluetti-bt-lib). It has been tested on an AC180 only.

## Install

```sh
git clone https://github.com/alomj/bluetti-monitor.git
cd bluetti-monitor
./build.sh
open "Bluetti Monitor.app"
```

macOS asks once for Bluetooth access. Close the Bluetti phone app first, because the station accepts one Bluetooth connection at a time.

For a step-by-step walkthrough with pictures, including first start, choosing a station, settings, updating and troubleshooting, see the [installation guide](docs/INSTALL.md).

`build.sh` creates a virtual environment, installs the dependencies and builds `Bluetti Monitor.app` in the project folder. The app runs the code from this folder, so keep the folder where it is, and run `build.sh` again if you move it.

To start it at login, turn on "Start at login" in Settings.

## Choosing a station

On first start the app connects to the nearest Bluetti it can see. The "Station" menu lets you change that:

- **Scan for stations** lists every Bluetti in range. Open the menu again after a few seconds to see the result.
- Click a station in the list to switch to it.
- **Reconnect** restarts the app, which gives it a clean Bluetooth session. Use it if the station stays unreachable although it is on and nearby.
- **Forget this station** disconnects and stops the automatic search until you pick one. It takes effect within a few seconds, even in the middle of a reading.

## Settings

Choose **Settings…** in the menu. Everything an everyday user needs is in that window, and changes apply at once.

| Setting | What it does |
|---|---|
| Check every | How often the station is read: 15 or 30 seconds, 1, 2 or 5 minutes |
| Show load in menu bar | Show or hide the watts next to the charge |
| Start at login | Open the app when you log in |
| Battery capacity | The capacity in watt-hours used for the time-left estimate |
| Alerts | A switch for each kind of alert, the load limit for the high-load alert, and a test alert |

A few advanced values live only in `~/Library/Application Support/Bluetti Monitor/config.json` and need a restart:

| Key | Default | Meaning |
|---|---|---|
| `grid_voltage_threshold` | `100` | Input voltage below this counts as an outage |
| `voltage_range` | `[195, 250]` | Outside this range the voltage is shown as unstable |
| `low_battery_alerts` | `[20, 10]` | Charge levels that trigger the low-battery alert |
| `unreachable_alert_minutes` | `10` | Minutes without a reading before the lost-contact alert |

## Other Bluetti models

The app can only talk to models that bluetti-bt-lib knows, and it has been tested on an AC180 only. Based on the values each model reports, this is what to expect:

| Models | What to expect |
|---|---|
| AC60, AC60P, AC70, AC70P, AC180, AC180P, AC180T, AC300, AC500, AP300, EB3A, EL10, EL30V2, EL100V2, EP500, EP500P, Handsfree 1, PR30V2, PR100V2 | They report input voltage and all four power values, so everything should work as on the AC180. |
| AC2A, AC2P, AC50B, AC200L, AC200M, AC200PL | They report input power but not input voltage. Grid state is guessed from the watts coming in, which can look like an outage when the battery is full and nothing is plugged in. |
| EP600, EP760, EP2000 | Battery and grid state only. The power flow stays empty because these report power per phase. |
| EP800 | Not usable: it reports nothing the app can read grid state from. |
| PR200V2 (Premium 200 V2) | Experimental and untested. The library does not know this model, so the app reads it with the Premium 100 V2 layout. Values may be missing or wrong. Set the battery capacity under Settings. |
| Any other model | Not found by the scan. |

Two more differences between models:

- AC70P, AC180T, AP300, Handsfree 1, PR30V2 and PR100V2 do not report whether AC output is on, so the "AC output switched off" alert never fires for them.
- Some AC180P units identify themselves as a plain AC180 over Bluetooth, so the app assumes 1152 Wh. If you have an AC180P, set the capacity to 1440 under Settings… → General → Battery capacity.
- Rated capacity is built in for the AC2A, AC50B, AC60, AC60P, AC70, AC70P, AC180, AC180P, AC200L, AC200M, AC200PL, EB3A, EL30V2, EL100V2, EP500 and EP500P. For any other model, set it under Settings… → General → Battery capacity.

## Limits

- It works only while the Mac is awake and within Bluetooth range of the station. An outage that starts while the Mac is asleep is noticed on wake and marked with `~` as an approximate time.
- An outage shows up within about a minute at the default check interval. Opening the menu triggers a fresh reading.
- The time-left figure is an estimate from the charge, the rated capacity and the current load.
- Use "Pause monitoring" before connecting with the Bluetti phone app.

## How it works

- `launcher.c` is a tiny executable that runs `app.py` inside the app bundle, so that macOS treats Bluetooth access as belonging to this app. `app.py` only starts the `bluetti_monitor` package.
- The package has two layers. `core` knows nothing about the screen, and `ui` is the only part that uses AppKit. The self-test fails if a `core` file imports AppKit or anything from `ui`.
- The monitor publishes its state as an immutable `Snapshot`. Every change replaces the whole snapshot, so the menu never sees a half-updated one and a misspelt field fails at once.

```
bluetti_monitor/
├── main.py           start-up, single instance, command line flags
├── selftest.py       the checks behind --selftest
├── core/
│   ├── paths.py      where settings, history and the log live
│   ├── config.py     defaults, loading and saving settings
│   ├── text.py       durations, times and typed numbers
│   ├── history.py    outage log, readings and the 24-hour timeline
│   ├── station.py    models, rated capacities, experimental models
│   ├── readings.py   what a reading means: grid state, load, time left
│   ├── state.py      the snapshot the monitor publishes to the menu
│   ├── launch.py     what one run hands to the next when the app restarts itself
│   ├── alerts.py     when to notify, and what was already said
│   ├── recovery.py   restart budget and the watchdog's stall check
│   └── monitor.py    the Bluetooth thread: scanning, pairing and reading
└── ui/
    ├── controller.py menu bar item, menus and their actions
    ├── card.py       turns a reading into what the card says
    ├── dashboard.py  draws the card and the menu bar ring
    ├── drawing.py    colours and drawing helpers shared by all views
    ├── settings.py   the Settings window
    ├── toast.py      the app's own banner
    ├── notifier.py   macOS notification or banner
    └── pictures.py   off-screen pictures for the self-test
```

- `tools/make_icon.py` draws the app icon into `assets/AppIcon.icns`. Run it with `.venv/bin/python tools/make_icon.py` after changing the design.
- `tools/guide.py` draws the pictures for the installation guide from the app's real menus. Run it with `"Bluetti Monitor.app/Contents/MacOS/BluettiMonitor" --guide docs/guide` after changing the menus.
- Readings are kept for 8 days in `samples.csv` and outages in `events.csv`, both next to `config.json`. The log is `~/Library/Logs/Bluetti Monitor.log`.
- After a failed reading the app drops its connection and tries again 15 seconds later. If the station stays silent it restarts itself: after two failed readings in the ten minutes after the Mac wakes, otherwise after four. It restarts again only after the next wake, the next successful reading or 30 minutes.
- Every Bluetooth step has a time limit. A step that never returns, which can happen when the Mac sleeps in the middle of a reading, is abandoned and the app restarts. A watchdog on the main thread does the same if the reading thread stops responding for 150 seconds.

## Tests

```sh
"Bluetti Monitor.app/Contents/MacOS/BluettiMonitor" --selftest --pictures /some/folder
```

This checks the outage and alert logic without touching Bluetooth and writes preview images of every state. The output goes to the log file unless it runs from a terminal.

## Licence

MIT. See [LICENSE](LICENSE).
