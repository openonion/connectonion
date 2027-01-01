# co ble

Find Bluetooth sensors nearby and read them: battery, temperature, humidity, air, heart rate.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co ble scan --seconds 10                         # sensors in reach, and what each offers
co ble read "Chest strap"                        # its values now, by name or address
co ble watch C4:00:00:00:00:01 --seconds 300     # one JSON line for each new reading
```

It only reads. Nothing is written to a device, and nothing is saved.

## Setup

```bash
pip install 'connectonion[ble]'
```

- **macOS:** the app that runs `co`, such as Terminal, needs the Bluetooth permission (System Settings > Privacy & Security > Bluetooth). A Mac shows an ID of its own in place of a device's address.
- **Linux:** needs BlueZ and its service, `bluetoothd`.
- **Windows:** Bluetooth switched on.

## What works

| Device | Works | Why |
|---|---|---|
| Has the standard battery, heart rate or environment service | Yes | the Bluetooth standard defines the format |
| Broadcasts in the open [BTHome](https://bthome.io) format, version 2 | Yes, without connecting | `scan` already shows the readings |
| Broadcasts BTHome with a key | Not yet | the readings are encrypted; `scan` says so |
| Most watches, fitness bands and scales | Often not | private formats that only their own app reads; `read` says so |

From the standard services it reads battery, heart rate, temperature, humidity, pressure, UV index and CO2. A value that the sensor itself marks as unknown is left out.

## Other people's devices

A scan also hears the phones, headphones and watches of everybody around. `scan` lists the devices that it can read and only counts the rest as `others_in_reach`. `--all` lists those too, with their names. Any sensor in the list may be a neighbour's, so read the ones that are yours.

## What each command does

- `scan` listens and connects to nothing. A sleepy sensor may speak once a minute, so give `--seconds 60` when one is missing. Some devices say what they offer only once connected; find them with `--all` and try `read`.
- `read` connects for a moment. A heart rate strap that is not worn usually sends nothing, and `read` says so after 15 seconds.
- `watch` stays connected until the time is up or you press Ctrl-C. Most devices take one connection, so their own app cannot reach them meanwhile. A sensor that broadcasts is only listened to.

A strap that can feel the skin and does not is marked with `"skin contact": false`.

Sources: [bleak](https://bleak.readthedocs.io), [BTHome format](https://bthome.io/format/), [heart rate service](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HRS_v1.0/out/en/index-en.html). Issue: [#4315](https://github.com/openonion/connectonion/issues/4315).
