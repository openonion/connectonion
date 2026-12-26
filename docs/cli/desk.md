# co desk

Notice when you leave this computer and when you are back, so that an agent stops asking an empty chair.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co desk status                                       # idle seconds, and is the screen locked
co desk watch --away 5                               # one line when you leave, one when you are back
co desk watch --on-back "co ai 'What got done?'"     # and start a command at that moment
```

## What it knows

`co desk` has no camera and no microphone. Every five seconds it asks the system two things:

- how many seconds ago the keyboard or mouse was used. Never which key, and never in which app;
- whether the screen is locked.

**What is kept: nothing.** No file, no history. A line is printed and gone. Whatever reads the output decides what to keep, so do not send it to a file unless you want a record of your day. It looks only while `watch` runs, and `watch` ends by itself after 12 hours (`--hours`).

It is for your own desk. Do not run it to watch somebody else.

## What it prints

```json
{"event": "away", "time": "2026-12-25T18:06:00", "since": "2026-12-25T18:01:00", "locked": false}
{"event": "back", "time": "2026-12-25T18:14:10", "away_minutes": 13.2}
```

- **Away:** nobody used the keyboard or mouse for `--away` minutes (5 by default), or the screen was locked, which counts at once.
- **Back:** the screen was unlocked, or keyboard or mouse were used in two looks five seconds apart. One bump against the desk does not count.

`--on-away` and `--on-back` start a command in your shell each time. `watch` does not wait for it, so work that goes on while you are gone does not delay noticing that you are back. Its output goes to stderr.

## Limits

- Someone who reads a long page, watches a video or is in a call uses neither keyboard nor mouse. With a small `--away` they count as gone. Do not close or stop anything of theirs because of it.
- It cannot tell who is back. When the screen was not locked, show nothing private.
- A program that moves the mouse can look like a person.

## Setup

| System | Needs |
|---|---|
| macOS, Windows | nothing |
| Linux with GNOME | nothing |
| Another X11 desktop | `sudo apt install xprintidle` |
| Another Wayland desktop | not yet |

The lock on Linux comes from `loginctl`. A desktop that does not report it there reads as not locked.

Not included: a camera that sees you leave sooner, and `co desk read` for a page held up to it.

Sources: [CGEventSourceSecondsSinceLastEventType](https://developer.apple.com/documentation/coregraphics/cgeventsource/secondssincelasteventtype(_:eventtype:)), [GetLastInputInfo](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getlastinputinfo), [loginctl](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html). Issue [#4397](https://github.com/openonion/connectonion/issues/4397).
