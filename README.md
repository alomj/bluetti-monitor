# Bluetti Monitor

A macOS menu bar app that watches a Bluetti power station over Bluetooth and tells you when grid power goes off and comes back. It is made for people who run a Bluetti as a UPS.

It is unofficial and not affiliated with BLUETTI. It only reads from the station and never changes its settings.

| On grid | During an outage | Light mode |
|---|---|---|
| ![On grid](docs/on-grid.png) | ![Outage](docs/outage.png) | ![Light mode](docs/light.png) |

## What it shows

- **Menu bar:** a small battery ring, the charge and the current load. During an outage the item turns red and shows the estimated time left.
- **Card:** grid voltage and frequency, battery state, a grid → battery → devices power flow, and the charging and ECO settings.
- **Timeline:** the last 24 hours, green where power was on, red where it was out, grey where the app was not watching.
- **Recent outages:** start, end and length of each outage it saw.

## Alerts

| Alert | When |
|---|---|
| Power is out / Power is back | Grid voltage drops below or rises above the threshold |
| Battery is getting low | Charge passes 20% and 10% during an outage |
| AC output switched off | The station's AC output turns off, for example through ECO mode |
| Bluetooth is off / blocked | Bluetooth is turned off or the app loses permission |
| Lost contact with the station | No reading for 10 minutes |
| Monitoring resumed | Contact returns after one of the two alerts above |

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

`build.sh` creates a virtual environment, installs the dependencies and builds `Bluetti Monitor.app` in the project folder. The app runs the code from this folder, so keep the folder where it is, and run `build.sh` again if you move it.

To start it at login, use "Start at login" in the menu.

## Choosing a station

On first start the app connects to the nearest Bluetti it can see. The "Station" menu lets you change that:

- **Scan for stations** lists every Bluetti in range. Open the menu again after a few seconds to see the result.
- Click a station in the list to switch to it.
- **Forget this station** disconnects and stops the automatic search until you pick one.

## Settings

Settings live in `~/Library/Application Support/Bluetti Monitor/config.json`. Restart the app after editing.

| Key | Default | Meaning |
|---|---|---|
| `poll_seconds` | `60` | Pause between readings |
| `grid_voltage_threshold` | `100` | Input voltage below this counts as an outage |
| `voltage_range` | `[195, 250]` | Outside this range the voltage is shown as unstable |
| `low_battery_alerts` | `[20, 10]` | Charge levels that trigger an alert during an outage |
| `unreachable_alert_minutes` | `10` | Minutes without a reading before the lost-contact alert, `0` to disable |
| `capacity_wh` | by model | Battery capacity used for the time-left estimate |
| `bar_detail` | `true` | Show the load next to the charge in the menu bar |

## Limits

- It works only while the Mac is awake and within Bluetooth range of the station. An outage that starts while the Mac is asleep is noticed on wake and marked with `~` as an approximate time.
- An outage shows up within about a minute at the default poll interval. Opening the menu triggers a fresh reading.
- The time-left figure is an estimate from the charge, the rated capacity and the current load. Rated capacity is known for the AC180 and AC180P. For other models set `capacity_wh`.
- Use "Pause monitoring" before connecting with the Bluetti phone app.

## How it works

- `launcher.c` is a tiny executable that runs `app.py` inside the app bundle, so that macOS treats Bluetooth access as belonging to this app.
- `app.py` holds the menu bar item, the alerts and the Bluetooth polling.
- `dashboard.py` draws the card and the menu bar ring.
- Readings are kept for 8 days in `samples.csv` and outages in `events.csv`, both next to `config.json`. The log is `~/Library/Logs/Bluetti Monitor.log`.
- After a failed reading the app drops its connection, and after four failed readings in a row it restarts itself once. This covers a station that stays invisible after the Mac wakes from sleep.

## Tests

```sh
"Bluetti Monitor.app/Contents/MacOS/BluettiMonitor" --selftest --pictures /some/folder
```

This checks the outage and alert logic without touching Bluetooth and writes preview images of every state. The output goes to the log file unless it runs from a terminal.

## Licence

MIT. See [LICENSE](LICENSE).
