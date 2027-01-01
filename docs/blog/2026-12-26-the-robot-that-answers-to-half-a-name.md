# The robot that answers to half a name

*2026-12-26*

A robot vacuum on a timer starts in the middle of a call. An agent that knows the calendar could pick the hour when the flat is empty, so `co` got `co vacuum`: list, status, start, pause, stop, dock.

Ecovacs publishes an interface for this. You make a key, name the robot and say what it should do. The robot is found by its nickname, and the reference says how: "substring to fuzzy-match nick or name".

Take a home with two robots, one called X11 and one called X11 upstairs. An order for X11 fits both, and the page does not say which one drives off. `co vacuum` therefore reads the list first. When one name sits inside another, it sends nothing and asks for a new name in the Ecovacs app.

Stopping had its own surprise. The reference has one command to end a cleaning run, and another to end the drive back to the charger. So `co vacuum stop` looks at what the robot is doing and picks the one that fits.

We then ran the same commands against Home Assistant 2026.2.3 with its five demo robots. One of them was asked to pause while it stood still. Home Assistant accepted the order and nothing happened. That is why every command now looks at the robot again and reports what it says. If no change shows within 12 seconds, the answer says so, and `changed` stays empty.

`pause` and `stop` need no `--yes`. Starting a machine deserves a second look. Stopping one should be quick.

`co vacuum` is experimental. If your robot does something else than it reports, write to aaron@openonion.ai with the command and what you saw.
