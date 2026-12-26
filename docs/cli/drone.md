# co drone

Fly a Crazyflie, the small indoor drone by Bitcraze, through one short plan that always ends in a landing.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co drone status                                   # battery, height, state
co drone fly "up 50, forward 50, land"            # checks the drone and prints the path; stays on the ground
co drone fly "up 50, forward 50, land" --yes      # flies it
co drone land                                     # down now, gently
co drone stop                                     # motors off now: the drone FALLS
```

## Setup

```bash
pip install 'connectonion[drone]'
co env set DRONE_URI radio://0/80/2M/E7E7E7E7E7   # only when your drone has another address than this one
```

You need a Crazyflie, its USB radio (Crazyradio) and something that tells the drone where it is: a Flow deck, or a Lighthouse or Loco positioning system. On Linux the radio needs [a USB rule](https://www.bitcraze.io/documentation/repository/crazyflie-lib-python/master/installation/usb_permissions/). cfclient, Bitcraze's own program, shows the drone's address and updates its firmware.

## A plan

Moves with commas between them. `up`, `down`, `forward`, `back`, `left` and `right` take centimetres, `hover` takes seconds. The first is `up`. `land` is last, and is added when you leave it out. `forward` is where the drone's nose points when it takes off.

| Limit | |
|---|---|
| height | 20 to 100 cm between moves |
| distance from the start | 150 cm |
| time in the air | 60 seconds |
| moves | 20 |
| speed | 25 cm per second on average |

The drone sees nothing in its way. Clear the path of people, pets, faces and cables before `--yes`.

## Before it takes off

`fly` refuses when the battery is under 3.7 volts or on the charger, when the drone reports that it is locked, crashed or tipped over, and when it cannot hold its idea of where it is still for two seconds. The preview makes the same checks, so a preview needs the drone too.

## How a flight ends

| What happens | What the drone does |
|---|---|
| the plan is done | lands, motors off |
| `co drone land`, Ctrl-C, or the command is killed politely | goes straight down from where it is, motors off |
| it does not climb, leaves its path by over 30 cm up or 50 cm sideways, or its battery runs low | the same |
| `co drone stop` | motors off at once, from any height. Then switch it off and on |
| the connection breaks, or the computer dies | it has the whole plan in its memory, so it flies on to the end and lands. Its propellers keep turning slowly on the floor until `co drone land` or `co drone stop` |

`land` and `stop` work from any terminal. When a `fly` command is running it holds the radio, so they pass the order to it.

Do not close another program's connection to a drone that is in the air: Bitcraze's Python library sends "no thrust" as it disconnects, and the drone drops. `co drone status` leaves that out.

Not included: turning, several drones at once, the camera, and the Tello.

Sources: [Bitcraze's Python library](https://www.bitcraze.io/documentation/repository/crazyflie-lib-python/master/), [emergency stop](https://www.bitcraze.io/documentation/repository/crazyflie-lib-python/master/api/cflib/crazyflie/supervisor/), [issue #4221](https://github.com/openonion/connectonion/issues/4221).
