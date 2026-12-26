# co anova

Set an Anova oven or sous vide cooker from a recipe, read it, and stop it.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co anova devices
co anova status
co anova set --temp 57C --time 2h                              # a cooker: shows the plan
co anova set --temp 57C --time 2h --yes                        # turns on the heat
co anova set "My oven" --mode roast --temp 200C --time 45m --yes
co anova stop                                                  # at once, no --yes
```

## This turns on heat

- **The timer only rings.** Anova says so for its [cookers](https://community.anovaculinary.com/t/what-happens-when-timer-ends/17958) and its [ovens](https://community.anovaculinary.com/t/turn-off-at-end-of-timer/29211). The heat stays on until somebody stops it.
- **It goes on without this computer.** A cook that has started does not notice when the agent ends, the computer sleeps or the network fails.
- **To stop it:** `co anova stop`, the Anova app, or the button on the appliance. Without internet only the button works.
- **Before `--yes`:** find out whether someone is home, whether there is water around the cooker, and whether the oven holds anything that should not be there.
- **After the food is out:** `co anova stop`, then `co anova status`.

A temperature comes from the recipe or an official food safety source. The agent should name that source to its user.

## Setup

1. In the Anova Oven app, open More > Developer > Personal Access Tokens and make a token. Owners of a cooker use this app too.
2. `co env set ANOVA_TOKEN <token> --secret`

Anova's [terms](https://developer.anovaculinary.com/terms) allow this for your own appliances and not for commercial use. It covers the Wi-Fi cookers (A3 to A8, Pro) and both Precision Ovens. The Mini and Nano that only have Bluetooth are not covered.

## What each command prints

- `devices`: name, ID and kind of each appliance. With several, put the name or ID after `status`, `set` or `stop`.
- `status`: what the appliance reports, in `told`, as Anova sends it, with the time it arrived.
- `set`: without `--yes` the plan and what the appliance is doing now. A cook that is running may be replaced. With `--yes`, Anova's answer, the first report after it, and the earliest time it can ring. An oven starts its timer when it is hot.
- `stop`: Anova's answer and the first report after it.

`--temp` needs its unit, so 57F is never taken for 57C. The limits are 95C for a cooker, 100C for an oven with `--mode sous-vide` (full steam) and 250C with `--mode roast` (dry, heat from below and behind). Everything starts at 25C.

## Limits

- One step for each `set`. For a hot finish, run `set` again when the first step is done.
- No probe, no own humidity, no choice of heating elements.
- When the network breaks after a command was sent, `co` cannot know whether it arrived. It says so and names `co anova status`.

Sources: [Wi-Fi devices](https://developer.anovaculinary.com/docs/devices/wifi/overview), [oven commands](https://developer.anovaculinary.com/docs/devices/wifi/oven-commands), [cooker commands](https://developer.anovaculinary.com/docs/devices/wifi/sous-vide-commands), [Anova's example program](https://github.com/anova-culinary/developer-project-wifi). Issue [#4356](https://github.com/openonion/connectonion/issues/4356).
