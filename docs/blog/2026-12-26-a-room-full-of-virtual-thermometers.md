# A room full of virtual thermometers

*2026-12-26*

Thermometers, heart rate straps and air sensors talk over Bluetooth, and each brand wants its own app. Many of them speak open formats, so one command can read them: `co ble`.

The computer we wrote it on has no Bluetooth radio, and its kernel has no Bluetooth either. So we started a small Linux machine inside it, with the real Bluetooth system of Linux, and gave that a radio made of software. Google's Bumble can play such a radio and the devices around it. We placed nine: a chest strap, a strap in a drawer, a thermometer on a balcony, one in a cellar, three room sensors, a fitness band and a phone.

```bash
co ble scan
co ble read Balcony
```

The balcony answered -3.65 °C, 81.23 % humidity and 55 % battery, which is what we had given it. The unhappy cases shaped the command more.

The strap in the drawer has a battery level and never sends a pulse. Waiting for the pulse must not cost the battery level, so after 15 seconds the command prints the 40 % and asks whether the strap is worn.

With the Bluetooth service missing, the first error message suggested moving the device closer. No distance would have helped. It now names the service to start.

Then there was the phone. In a flat, a scan hears the phones and headphones of the neighbours, by name. `co ble scan` lists what it can read and counts the rest: `"others_in_reach": 2`. An agent asked about a thermometer has no need to know who is home next door.

`co ble` only reads. It is experimental, so if a sensor shows another number than its own app, write to aaron@openonion.ai with both.
