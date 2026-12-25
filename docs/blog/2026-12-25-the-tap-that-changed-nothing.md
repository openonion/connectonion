# The tap that changed nothing

An agent can work through a web page with `co browser`. Plenty of things only exist in a phone app, and there it had no eyes and no fingers. So we wrote `co android` and `co iphone`: read the screen as text, tap one thing, type, and look again.

```bash
co android open com.android.settings --yes
co android tap "Network & internet" --yes
```

We did not write the part that touches the phone. Callstack's open source agent-device already does that for Android and iPhone, and it has a good idea in it: after a tap, wait until the screen stops moving, then print what changed. An agent gets the result of its tap in the same answer.

We ran it on an Android 15 emulator. "Network & internet" opened its page and the changes came back as promised. Then we tapped "Search settings", and got this:

```
Tapped text="Search settings" (540, 239)
settled after 1266ms: +0 -0 (~33 unchanged)
```

Nothing changed, it said. Two seconds later we asked for the whole screen. We were on the search page, with the cursor in the field.

The screen had been still for long enough to count as settled, and the new page arrived just after. A person holding the phone would never notice. An agent reads "unchanged", decides the tap missed, and taps again. On a settings page that is harmless. On a Send button it sends the message twice.

So `co android tap` does not pass on the list of changes. It waits for the same quiet moment, then reads the whole screen again and prints that. The second look costs under a second on the emulator. It can still be early on a slow phone, and then `co android screen` is there to look once more.

The person has a way to watch, too. `co android live` opens the phone's screen in a window with scrcpy, and `co iphone live` opens Apple's Device Hub. The agent keeps tapping while you look on, and your own mouse works in the same window.

Both commands are experimental. If a tap on your phone does something this post did not prepare you for, write to aaron@openonion.ai with the command and what it printed.
