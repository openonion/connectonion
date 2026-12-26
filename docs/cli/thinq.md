# co thinq

LG appliances: hear that the washing is done, read a machine, set the air conditioner, start a wash.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co thinq devices                               # names, types, models, IDs
co thinq status washer                         # what it does and the minutes left, then all that LG reports
co thinq listen washer --once                  # ends when LG sends a message, such as the end of the wash
co thinq set living-room-ac --temperature 24   # preview
co thinq start washer --yes                    # and stop
```

`set`, `start` and `stop` print a preview until you add `--yes`. Then they send one command and read the appliance again.

## Setup, once

```bash
pip install 'connectonion[thinq]'              # LG's own client, about 24 MB
co env set THINQ_TOKEN <token> --secret
co env set THINQ_COUNTRY AU                    # the country of your LG account
```

The token is a personal access token from [connect-pat.lgthinq.com](https://connect-pat.lgthinq.com). Sign in with the account of the LG ThinQ app, press ADD NEW TOKEN, and choose what it may do. A token that may only read cannot start anything.

LG asks for one client ID for each computer, and says that making many can get your calls blocked. `co` makes one the first time and keeps it as `THINQ_CLIENT_ID`.

## Names

Use the name from `co thinq devices`: "Living Room AC" becomes `living-room-ac`. When two appliances share a name, use the ID.

## Waiting for the washing

`listen` prints one JSON line for each message that LG pushes:

```json
{"device": "Washer", "event": "WASHING_IS_COMPLETE", "at": "2026-12-26T18:04:32+08:00"}
```

LG decides which messages an appliance sends. A washing machine has `WASHING_IS_COMPLETE` and `ERROR_DURING_WASHING`. `--once` ends after the first message, so an agent can run it in the background and be woken by its end. Without it, `listen` runs until you stop it. After a break in the network it connects again by itself. Messages from while nobody listened may be lost, so read `status` first.

## Starting a machine

Most machines start from afar only after somebody switched remote control on at the machine. `co thinq start` looks first and sends nothing when it is off.

An oven or a cooktop makes heat. The preview says so; whether to ask somebody first is for the agent to judge.

## Limits

- `set` changes the target temperature of an appliance that has exactly one, such as an air conditioner. Fridges have one for each compartment, and `co thinq` only reads those.
- Fan speed, modes and timers are only read.
- A fridge tells its temperatures, its door and its filter. LG's service has no list of the food and no camera.
- With Home Assistant already running, [`co hass`](experimental-integrations.md#hass) reaches the same appliances.

Sources: [personal access token](https://thinq.developer.lge.com/en/cloud/docs/thinq-connect/PAT-en/), [LG's Python package](https://pypi.org/project/thinqconnect), [washing machines](https://thinq.developer.lge.com/en/cloud/docs/thinq-connect/device-profile/washer), [air conditioners](https://thinq.developer.lge.com/en/cloud/docs/thinq-connect/device-profile/air-conditioner), [messages](https://thinq.developer.lge.com/en/cloud/docs/thinq-connect/api-reference/notification-api-2). Issue [#4339](https://github.com/openonion/connectonion/issues/4339).
