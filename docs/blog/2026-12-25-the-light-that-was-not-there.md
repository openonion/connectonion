# The light that was not there

Home Assistant puts every light, lock and thermostat in a house behind one local API. An agent that can use it can turn off the study light. So we wrote `co hass`: list the devices, read one, and call one service on one of them.

Home Assistant ships with a pretend house for demos: six lights, four locks, an air conditioner. We installed 2026.12.3 and pointed the new command at it.

Turning off the kitchen light worked. Then we asked it to turn off a light that does not exist:

```bash
curl -X POST -H "Authorization: Bearer $HASS_TOKEN" -H "Content-Type: application/json" \
  -d '{"entity_id": "light.nope"}' http://127.0.0.1:8123/api/services/light/turn_off
```

Home Assistant answered HTTP 200 with an empty list. It sends the same answer when the light is already off. A person sees the lamp still glowing and tries again. An agent reads "200" and reports that the light is off.

`co hass call` now reads the device first and stops if the house has no such thing. When the device exists and nothing changed, it says that too, and prints the state it read back.

The same `call` that dims a lamp also unlocks the front door. That is how Home Assistant works, and we kept it, so three rules carry the weight. A call shows what it would do and waits for `--yes`. It names one device: `all`, a list or a whole room is refused, even inside the file of extra settings. And the preview says what the device is. For a lock it reads: "This is a real lock. Unlocking lets anyone in until it is locked again." The agent has what it needs to judge whether to ask you first.

`co hass` is experimental. If your house answers in a way it does not expect, we want to hear about it. [Open an issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.
