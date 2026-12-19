# Installing and setting up Bluetti Monitor

This guide takes you from nothing to a working menu bar monitor. It takes about ten minutes.

## 1. What you need

- A Mac with macOS 13 or newer and Bluetooth turned on.
- A Bluetti power station that is switched on and within a few metres of the Mac. See [which models work](../README.md#other-bluetti-models).
- [Homebrew](https://brew.sh), which is used to install Python.

Install the two tools the build needs. Skip a line if you already have that tool.

```sh
xcode-select --install
brew install python
```

## 2. Download and build

```sh
git clone https://github.com/alomj/bluetti-monitor.git
cd bluetti-monitor
./build.sh
```

The build takes about a minute and ends with `built Bluetti Monitor.app`. The app runs the code from this folder, so put the folder somewhere it can stay before you build.

## 3. First start

1. Close the Bluetti app on your phone. The station accepts one Bluetooth connection at a time, and the phone would block the Mac.
2. Open the app:

   ```sh
   open "Bluetti Monitor.app"
   ```

3. macOS asks whether "Bluetti Monitor" may use Bluetooth. Choose **Allow**. Without it the app cannot read the station.
4. macOS may also ask about notifications. Choose **Allow** if you want normal macOS notifications. If you skip this, the app shows its own banner for alerts, so you still get them.
5. A bolt appears in the menu bar. Click it. For the first few seconds it says it is searching.

   <img src="guide/searching.png" width="540" alt="The menu while the app is searching for a station">

6. Within about 20 seconds the app connects to the nearest Bluetti and the card fills in. The menu bar now shows a small battery ring, the charge and the current load.

   <img src="guide/connected.png" width="540" alt="The menu once a station is connected">

What the card shows, from top to bottom: whether grid power is on, the battery charge, grid voltage and battery state, the power flowing from the grid through the battery to your devices, the last 24 hours with outages in red, and the station's charging and ECO settings. Hover over the 24-hour bar to see when each outage began and ended.

## 4. Choose a station

You only need this if you own more than one Bluetti, or the app picked the wrong one.

<img src="guide/station.png" width="640" alt="The Station menu with two stations listed">

1. Click the menu bar item and open **Station**.
2. Choose **Scan for stations**. The scan takes about 8 seconds.
3. Open **Station** again. Every Bluetti in range is listed, with a checkmark on the one in use.
4. Click another station to switch to it.

**Reconnect** restarts the app with a clean Bluetooth session. Use it if the station stays unreachable although it is on and nearby.

**Forget this station** disconnects from the current one within a few seconds. The app then waits until you pick a station from this menu.

## 5. Settings

Choose **Settings…** in the menu. A window opens with two tabs. Every change applies at once, with no Save button.

### General

<img src="guide/settings-general.png" width="520" alt="The General tab of the Settings window">

- **Check every** sets how often the station is read. One minute is the default. A shorter interval notices an outage sooner. A longer one uses less power on the Mac. Opening the menu always triggers a fresh reading.
- **Show load in menu bar** shows the watts next to the charge. Turn it off if you want only the ring and the charge.
- **Start at login** opens the app every time you log in.
- **Battery capacity** is used for the time-left estimate. For most models the rated capacity is built in and shown here, so you can leave it alone. To change it, click the pencil, type a value in watt-hours and click the checkmark or press Return. Do this only if the rated value is wrong for you, for example with an expansion battery, an aged battery, an AC180P that reports itself as an AC180, or a model the app has no figure for. Save it empty to go back to the rated value.
- **Open Log** opens the app's log, which helps when something is not working.

### Alerts

<img src="guide/settings-alerts.png" width="520" alt="The Alerts tab of the Settings window">

The top group is about how alerts reach you:

- **How alerts appear** tells you whether alerts arrive as macOS notifications or as the app's own banner.
- **Test alert → Send** shows one alert so you can see and hear it.
- **macOS notifications → Open Settings…** opens System Settings, where you can allow notifications for Bluetti Monitor.

The second group has a switch for each kind of alert. All are on at the start.

**Load limit** belongs to the high-load alert. If your devices draw more than this many watts while the station is on battery, you get an alert with the time left. Click the pencil, type a value and click the checkmark or press Return. While grid power is on there is no alert, but the card shows how long the battery would last at the current load, in amber when the load is over the limit.

If macOS notifications are turned off for the app, an alert appears as the app's own banner in the top-right corner of the screen, with a sound:

<img src="guide/banner.png" width="560" alt="The app's own alert banner">

## 6. Check that it works

1. Open **Settings…**, go to **Alerts** and press **Send** next to Test alert. Confirm you see and hear the alert.
2. Optional: unplug the station from the wall for a minute. Within the check interval you should get "Power is out", the ring in the menu bar turns red, and the load next to it is replaced by the estimated time left. Plug it back in and you should get "Power is back". The outage then appears in red on the timeline and under **Recent outages**.

## Updating

Quit the app from its menu, then:

```sh
git pull
./build.sh
open "Bluetti Monitor.app"
```

macOS may ask for Bluetooth access again after a rebuild.

## Uninstalling

1. Open **Settings…** and turn off **Start at login**, then choose **Quit Bluetti Monitor**.
2. Delete the `bluetti-monitor` folder.
3. Delete the app's data and log if you do not want to keep them:

   ```sh
   rm -r ~/Library/Application\ Support/Bluetti\ Monitor
   rm ~/Library/Logs/Bluetti\ Monitor.log
   ```

## Troubleshooting

| Problem | What to do |
|---|---|
| `build.sh` says `python…-config was not found` | Run `brew install python`, then `PYTHON=/opt/homebrew/bin/python3 ./build.sh`. |
| No bolt in the menu bar | The menu bar may be full, which hides items behind the notch on MacBooks. Quit another menu bar app, then open Bluetti Monitor again. |
| It keeps saying "Searching for the station…" | Close the Bluetti phone app, make sure the station is on and nearby, then use **Station → Scan for stations**. If the station never appears, its model is probably not supported. |
| "Bluetooth is off" | Turn Bluetooth on in Control Centre. |
| "Bluetooth access is blocked" | Open System Settings → Privacy & Security → Bluetooth and turn on Bluetti Monitor. |
| "Station not reachable" after the Mac wakes up | The app retries and restarts itself within about two minutes. To do it at once, choose **Station → Reconnect**. |
| No alert appears | Send a test alert from **Settings… → Alerts**. Check that the alert's switch is on, and that a Focus mode is not hiding macOS notifications. |
| The time left looks wrong | Set the real capacity under **Settings… → General → Battery capacity**. |

The log is at `~/Library/Logs/Bluetti Monitor.log`. **Settings… → General → Open Log** opens it.

---

The pictures in this guide are drawn by the app's own preview code with a made-up station, using `tools/guide.py`. They show the real menus and the real Settings window, but they are not captures of a live screen. In the window pictures the switches look grey because the window is drawn off screen; on your Mac a switch that is on is coloured.
