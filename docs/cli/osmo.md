# co osmo

Start and stop a DJI Osmo camera over Bluetooth, change its mode and read its state.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command, what it printed and the camera's model.

```bash
co osmo find                          # DJI cameras in reach
co osmo status                        # mode, recording or not, battery, space left
co osmo record start                  # and stop
co osmo mode "slow motion"
co osmo record start --camera OsmoAction5Pro4711    # by name: needed when several are near, and quicker
```

## Setup

```bash
pip install 'connectonion[ble]'
```

- **Camera:** awake, near, and with Settings > Wireless Connection on. Close DJI's Mimo app, which would hold the connection.
- **macOS:** the app that runs `co`, such as Terminal, needs the Bluetooth permission (System Settings > Privacy & Security > Bluetooth).
- **Linux:** needs BlueZ and its service, `bluetoothd`. **Windows:** Bluetooth switched on.

**The first time**, the camera asks on its own screen whether to allow this computer, and somebody has to tap yes. `co` prints the code that the camera shows and waits 40 seconds. After that the camera knows this computer by the number in `~/.co/osmo-remote-id`, so keep that file.

## Which cameras

| Camera | Works |
|---|---|
| Osmo Action 4, Action 5 Pro, Action 6, Osmo 360 | on DJI's list for remote control |
| Osmo Nano | DJI says not yet |
| Osmo Pocket | not on DJI's list |

## What it prints

Every command connects, does one thing, reads the state back from the camera and prints that:

```json
{"camera": "OsmoAction5Pro4711", "model": "Osmo Action 5 Pro", "time": "2026-12-26T09:34:03+00:00", "mode": "video",
 "recording": false, "recorded_seconds": 49, "resolution": "4K 16:9", "frames_per_second": 60, "battery_percent": 77, ...}
```

`time` helps to note which take was which. The camera does not tell the names of its files.

`record` and `mode` act at once, without a preview. A recording goes on after `record start` has ended, until `record stop`, a full card or an empty battery. It records sound too, so tell the people nearby.

## Modes

`video`, `slow motion`, `timelapse`, `photo`, `hyperlapse`, `supernight` and `subject tracking`. The Osmo 360 has its own: `360 video`, `360 photo`, `360 hyperlapse`, `360 selfie`, `360 boost video`, `360 vortex`, `360 supernight` and `360 single lens supernight`.

## Limits

Not included: taking photos, copying files, waking a sleeping camera, and settings such as resolution. A command takes some seconds, because it finds and greets the camera each time.

Source: DJI's [remote control sample and its protocol](https://github.com/dji-sdk/Osmo-GPS-Controller-Demo). DJI and Osmo are trademarks of DJI, which has no part in this command. Issue [#4223](https://github.com/openonion/connectonion/issues/4223).
