# co plug

Switch a smart plug on or off, and see what it uses. It talks to the plug over your own network, with no cloud in between.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co plug name heater 192.168.1.41 --heats   # once: what is behind the plug at this address
co plug list                               # every named plug, the biggest user first
co plug off heater --yes
co plug on heater                          # a preview; --yes switches it
co plug usage heater                       # power now, and the energy it has counted
co plug forget heater
```

## Which plugs

- **Shelly**, second generation and later (Plus, Pro, Gen3, Gen4).
- **Any plug that runs Tasmota**, the open firmware.

Both publish how other programs may talk to them at home. TP-Link publishes nothing of that kind for Tapo and Kasa. For those, for 米家, for first-generation Shelly plugs and for strips with several outlets, add the device to Home Assistant and use [`co hass`](experimental-integrations.md#hass).

## Setup

1. Find the plug's address on your router's page, or in the plug's own app. Ask the router to always give it the same one.
2. `co plug name <name> <address>`. The command finds out by itself which kind it is.
3. If the plug has a password: `co env set PLUG_PASSWORD <password> --secret`. One password serves all plugs. The user name is `admin` for both kinds.

Only addresses inside a home network are accepted, because plugs speak plain `http`. Tasmota takes its password as part of the web address, so on that network it is readable. Shelly never sends it in the open.

## What is behind the plug

A plug doesn't know whether it powers a lamp or a heater. Say so once with `--heats`, and the preview of `on` says that it turns on heat. The previews are for the agent to judge: go on with `--yes`, or ask its user first. `co` never asks a person itself.

`off` cuts the power at once. A computer behind the plug gets no time to shut down, and a fridge warms up. The preview shows how many watts it draws now. Every command switches one plug, and there is no "everything off".

## What it checks

- After switching, the plug is read again. The answer is what the plug says, never only "sent".
- A plug that does not answer is an error for `on` and `off`, and has a `problem` line in `list`.
- A router can give a plug's old address to another plug. `co plug name` saves the plug's hardware address, and every later command stops when a different one answers.

## Energy

`kwh_total` counts from the last time the plug's counter was reset. Tasmota also gives `kwh_today` and `kwh_yesterday`. Neither keeps a longer history, so for a week, read `usage` twice and subtract. A plug without a meter can still be switched.

## Not included

Tuya and Smart Life plugs (through Tuya's cloud), timers, colours and dimmers.

Sources: [Shelly's Switch](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Switch), [Shelly's status](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Shelly) and [authentication](https://shelly-api-docs.shelly.cloud/gen2/General/Authentication), [Tasmota's commands](https://tasmota.github.io/docs/Commands/) and [status answers](https://tasmota.github.io/docs/JSON-Status-Responses/). Issue [#4387](https://github.com/openonion/connectonion/issues/4387).
