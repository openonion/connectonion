# co farmbot

Look after a vegetable bed with [FarmBot](https://farm.bot), the open source gardening robot: see its plants, take a photo, water one plant, move and stop.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co farmbot plants                               # ID, name, place, days since planting
co farmbot status                               # where the robot is, busy, locked, water running
co farmbot photo --output bed.jpg               # a new photo, from where the robot is
co farmbot photo --last --output bed.jpg        # the newest photo there is
co farmbot water 42 --seconds 5                 # preview; the same with --yes does it
co farmbot move --x 300 --y 500 --z 0           # preview; the same with --yes does it
co farmbot stop                                 # at once, motors and water off
co farmbot unlock                               # ready again after a stop
```

## Setup

```bash
pip install 'connectonion[farmbot]'
co env set FARMBOT_EMAIL you@example.com
co env set FARMBOT_PASSWORD <password> --secret     # your login for my.farm.bot
co env set FARMBOT_URL http://192.168.1.20:3000     # only for a FarmBot server of your own
```

FarmBot gives a token for this login, which `co` keeps in its own folder until it expires.

## Watering

The robot goes up to the safe height from your FarmBot settings, across to the plant, opens the water, waits, and closes it. `co` sends all of this as one order, and the robot carries it out by itself. When the connection breaks or your computer goes to sleep, the water still stops after the time you gave. The most is 60 seconds.

- The switch for the water is the peripheral with the type water, or with "water" in its name.
- The preview names the tool on the robot. Mount the watering nozzle first: `co` does not change tools.
- `about_ml` comes from the flow rate in the nozzle's settings.

## Moving

Millimetres, as in FarmBot's web app. An axis you leave out stays as it is. The robot goes up, across, and then down, so that a tool does not drag through plants. `co` does not check what is in the way, or whether the place is inside the bed.

`water` and `move` refuse while the robot is locked, and while water is running: FarmBot carries out two orders side by side, so a move would carry the running water over the bed.

## Stop

`stop` needs no `--yes`. The robot halts where it is, turns its motors and its water off, and stays locked. After `unlock` it does not go on with what it was doing.

When the robot does not confirm, `co` says so and exits with an error. Then use the red button on the robot.

## Good to know

- Everything runs over the internet through FarmBot's server, the robot included. `co` uses its encrypted connection only.
- For a photo every morning, run `co farmbot photo` with [`co schedule`](schedule.md).

Not included: planting, weeding, changing tools, sequences, sensors.

Sources: [API](https://developer.farm.bot/docs/api-docs), [emergency stop](https://developer.farm.bot/v15/python/functions/e-stop-and-unlock), [web app](https://github.com/FarmBot/Farmbot-Web-App), [robot software](https://github.com/FarmBot/farmbot_os), [issue #4325](https://github.com/openonion/connectonion/issues/4325).
