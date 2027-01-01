# When 40 is a sixth of the light

*2026-12-26*

Since September, Google lets a user's own agent into Google Home through an official server. So far it is open to one paid plan in the United States. `co googlehome` is ready for those users, and everybody else gets one line that says so and points to `co hass`.

The plan for the command looked friendly: `co googlehome set "Living room lamp" --on --brightness 40`. We dropped it after reading Google's reference.

Google names the traits it supports, `OnOff` and `LevelControl` among them. What a lamp can be told, and in which numbers, comes from the server for each device: a list of commands with parameters and the lowest and highest value allowed. Matter, the common standard for such devices, counts brightness from 0 to 254. On that scale 40 is about a sixth of the light. A `--brightness` option would have to guess which scale it is dealing with, and a wrong guess switches a real lamp in a real room.

So there is `co googlehome commands`, which prints what Google says about one device, and `set`, which takes one of those commands. We tried it against a stand-in built with the official MCP library for Python. A level of 400 was refused with "level must be from 0 to 254", and nothing was sent.

The same reading settled another point. The history can include captions of what the cameras saw. Captions describe people, so they stay out until somebody adds `--captions`.

`co googlehome` is experimental. If you have the subscription and your devices answer differently, write to aaron@openonion.ai with the command and what you saw.
