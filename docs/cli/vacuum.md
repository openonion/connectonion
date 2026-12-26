# co vacuum

Start a robot vacuum when it suits the home, and stop it when it does not.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co vacuum list                         # your robots, and how each is reached
co vacuum status                       # cleaning, paused, returning, docked or idle
co vacuum start --yes                  # the whole home; after a pause it goes on
co vacuum pause
co vacuum stop
co vacuum dock --yes                   # back to the charger
co vacuum start "Kitchen robot" --yes  # with several robots, say which
```

`start` and `dock` print a preview until you add `--yes`. `pause` and `stop` act at once.

## Setup

**An Ecovacs (科沃斯) robot, without anything else at home:**

1. Sign in at <https://open.ecovacs.com> and create an access key (AK) under Service overview. An account from mainland China uses <https://open.ecovacs.cn>.
2. `co env set ECOVACS_AK <key> --secret`
3. Mainland China only: `co env set ECOVACS_PORTAL_URL https://open.ecovacs.cn`

Ecovacs does not state who gets a key in which country.

**A robot of any other make:** if it is in Home Assistant, set `HASS_URL` and `HASS_TOKEN` as for `co hass`. Roborock and iRobot robots are reached this way. Both ways can be set up together.

## Clean while nobody is home

An agent that can read the calendar picks the hour:

1. Read the calendar (`co outlook`, Google Calendar) and find a gap in which everyone is out. A meeting at home is no gap.
2. `co vacuum status`: go on only when it says `docked` or `idle`.
3. `co vacuum start --yes`
4. Before people are back, `co vacuum status` again, and `co vacuum dock --yes` if it still cleans.

The robot works by itself once it has started. It does not stop when this computer sleeps or the agent ends.

## What each command prints

- `list`: `robot` is the name to use, `through` is `ecovacs` or `hass`.
- `status`: the state in one word, and in `told` everything the robot reported.
- The others: the state the robot reported afterwards. `"changed": true` means the robot itself confirmed it. `false` means it already was so. `null` means that the order was accepted and the robot had not reported it after 12 seconds.

## Limits

- The whole home, no rooms. Ecovacs documents rooms for some models; this command does not use them yet.
- Ecovacs looks for a part of the name. When one robot's name is inside another's, `co` stops and asks for a different name, because the wrong one could drive off.
- `stop` ends the run. After `pause`, `start` goes on where it was.
- Without a connection nothing can be stopped from here. The button on the robot works.

Sources: [Ecovacs's reference for agents](https://github.com/ecovacs-ai/ecovacs-skills-deebot-control/blob/main/references/api.md), [Ecovacs's MCP server](https://github.com/ecovacs-ai/ecovacs-mcp), [Home Assistant's vacuum entity](https://developers.home-assistant.io/docs/core/entity/vacuum/). Issue [#4355](https://github.com/openonion/connectonion/issues/4355).
