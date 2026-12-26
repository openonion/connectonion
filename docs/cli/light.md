# co light

A lamp on your desk shows what your agent is doing: blue while it works, red while it waits for your answer, green when it is done.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co light follow light.desk                                         # until you stop it; then the lamp goes back
co light follow light.desk --waiting yellow:100 --working blue:20  # your own colors and brightness
co light set light.desk red                                        # one color, once
co light set light.desk "#ff8800:40"                               # any color, at 40% brightness
co light off light.desk
```

These commands change the lamp at once, without `--yes`.

## Setup

1. Connect Home Assistant, as for [`co hass`](experimental-integrations.md#hass): save `HASS_URL` and `HASS_TOKEN`.
2. Find the lamp: `co hass states --domain light`. It must show colors.
3. Start your agent, for example with `co ai`, and then `co light follow` on the same computer.

Any color lamp in Home Assistant works, such as Philips Hue, IKEA or Xiaomi lamps that you have added there.

## What follow shows

| Lamp | The agent |
|---|---|
| red | has asked you something and waits, in any session |
| blue | works, and nothing waits for you |
| green | is done; the session is still open |
| as it was before | has no open session, or is not running |

`follow` keeps running, so start it in the background. It looks every 2 seconds and prints one line for each change. Stop it with Ctrl-C or `kill`, and the lamp goes back to its color, its white or off. After `kill -9` or a power cut it cannot do that.

It runs beside the agent. When Home Assistant or the lamp does not answer, the agent's work goes on, `follow` says once what is wrong, and it tries again.

Colors are `red`, `green`, `blue`, `yellow`, `orange`, `purple`, `pink`, `cyan`, `white` or `#rrggbb`. Add `:1` to `:100` for the brightness in percent. Red and green look alike to some people; give waiting and done a different brightness, such as `--waiting yellow:100 --done blue:10`. Nothing flashes.

## Where the answer comes from

The agent itself: [`GET /sessions?live=1`](../network/host.md#get-sessions) says which sessions run and which wait. It holds no word of any conversation, and it is signed with this computer's key, so only the agent's owner gets the full answer. For an agent on another port, give `--agent http://localhost:8001`.

Turns in the browser app, on the phone and over a direct connection show on the lamp. Scheduled runs and plain `POST /input` requests do not.

Sources: [light](https://www.home-assistant.io/integrations/light/), [scene](https://www.home-assistant.io/integrations/scene/). Issue [#4298](https://github.com/openonion/connectonion/issues/4298).
