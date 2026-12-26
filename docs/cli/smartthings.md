# co smartthings

What a Samsung washer, dryer, dishwasher, oven, air conditioner or fridge is doing, a `wait` that ends when the wash does, and a target temperature. Built on SmartThings' own command line.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co smartthings devices                             # names, ids, kinds, online or not
co smartthings status washer                       # the step, the minutes left, then the fields with units
co smartthings wait washer                         # returns when the programme is over
co smartthings set bedroom-ac --temperature 24     # preview; --yes changes it
co smartthings set fridge --part freezer --temperature -20 --yes
```

## Price

Samsung sells a Developer Plan at 4.99 US dollars a month, in the United States, Korea, Belgium, France, Germany, Italy, the Netherlands, Poland and the United Kingdom. It is for apps that use the API, such as Home Assistant's integration. Its [plan page](https://developer.smartthings.com/smartthingsapi) says under "Does this affect Edge Drivers, the CLI, or WWST certification?" that most of the command line is free, and that only its commands for making and managing API Access Apps need a paid plan. `co smartthings` uses none of those. Read on 26 December 2026; Samsung may change it.

## Setup

```bash
brew install smartthingscommunity/smartthings/smartthings   # macOS
npm install -g @smartthings/cli                             # anywhere with Node 24.22.1 or later
smartthings devices                                         # opens Samsung's sign-in in a browser, once
```

Windows and Linux also have a ready program under [releases](https://github.com/SmartThingsCommunity/smartthings-cli/releases). The command line keeps the sign-in and renews it. If it is gone, the browser opens again, and after 45 seconds without a sign-in `co` says so.

## What each command does

- `status` prints the standard fields, whose meaning is in Samsung's [capability reference](https://developer.smartthings.com/docs/devices/capabilities/capabilities-reference). Samsung's own extra fields have no public reference: `status` counts them, and `--all` prints them.
- `wait` works for washers, dryers, dishwashers and ovens. It asks every 4 minutes, and every minute once 5 minutes or less are left, about 20 questions for a wash of an hour. A paused programme counts as running. Tumbling against wrinkles counts as over. It gives up after `--minutes` (360), at a refusal, or after 5 lost answers in a row. A machine that is not running ends it at once with exit code 1.
- `set` checks the range the device reports, sends the new target, and reads the device for up to 12 seconds. `"confirmed": false` means the device has not shown the new target, because it ignored the command or the connection broke. It switches nothing on or off.

## Limits

- It cannot start a wash. Food lists and the camera inside a fridge have no documented way in.
- With Home Assistant already connected to the same appliances, [`co hass`](experimental-integrations.md#hass) is enough.

Sources: [command line](https://github.com/SmartThingsCommunity/smartthings-cli), [plans](https://developer.smartthings.com/smartthingsapi), [capabilities](https://developer.smartthings.com/docs/devices/capabilities/capabilities-reference). Issue [#4340](https://github.com/openonion/connectonion/issues/4340).
